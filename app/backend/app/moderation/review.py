"""The administrators' review of reports: a queue, the evidence of one report, and a bounded decision about it.

This opens nothing else. An administrator sees what the reporter could see then, frozen, and whether the source is still
the same; never a later version, the source itself, a library, a project or an account. Whether somebody is an active
administrator is read again in the transaction of every answer and every file, so that taking the role away, or turning
the account off, ends this at once. Files are answered after that check, never stored by the browser.

A decision names the report version and the source version that were looked at. It may dismiss the report; hide the
reported post, comment or profile (social_holds); or end the reported share. Hiding or ending needs the source to be
exactly what was reported: a changed source can only be dismissed, and reported anew. Doing the same decision again
answers the same; another decision of a decided report is refused. Lifting a hold is a decision of its own, with a reason;
it shows the source only as its author has it now, and never brings back an ended share."""
import json

from fastapi import Body, Depends, Query
from fastapi.responses import Response

from app.auth.service import get_current_user
from app.core import assets
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.moderation import reports, retention
from app.projects import revisions
from app.projects.revisions import now
from app.projects.service import _fields, _integer, _text
from app.sharing.access import ACTIVE, LIVE
from app.social import media, shown

ACTIONS = {"dismiss": "dismissed", "hide": "hidden", "end_grant": "grant_ended"}
ALLOWED = {"post": ("dismiss", "hide"), "comment": ("dismiss", "hide"), "profile": ("dismiss", "hide"), "share": ("dismiss", "end_grant")}
NOTE = 1000
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache", "X-Content-Type-Options": "nosniff"}


def admin(current_user: dict = Depends(get_current_user)) -> dict:
    """First, before anything that was sent is read: somebody who signed in as an administrator. admin_now decides."""
    if not current_user.get("is_admin"):
        fail(403, "admin_required", "Only administrators can do this")
    return current_user


def admin_now(conn, user: dict) -> None:
    """Read again, in this transaction: an administrator whose account is on, admitted and has no temporary password."""
    if not conn.execute(f"SELECT 1 FROM users u WHERE u.id=? AND u.is_admin=1 AND {ACTIVE}", (user["id"],)).fetchone():
        fail(403, "admin_required", "Only administrators can do this")


def _report(conn, report_id: str):
    row = conn.execute(f"SELECT r.* FROM reports r WHERE r.id=:id AND {retention.KEPT}", {"id": report_id, "now": now()}).fetchone()
    if not row:
        fail(404, "report_not_found", "This report cannot be found, or its content was purged")
    return row


def source_now(conn, report) -> str:
    """same, changed, hidden, withdrawn, off, ended or gone: compared by version, state and, for a share, the digest of what it
    shows; never by answering anything of the source."""
    kind, subject = report["kind"], report["subject_id"]
    if kind == "share":
        row = conn.execute("SELECT state FROM shares WHERE id=?", (subject,)).fetchone()
        if not row:
            return "gone"
        if row["state"] != "active":
            return "ended"
        live = conn.execute(f"SELECT s.* FROM shares s WHERE s.id=? AND {LIVE}", (subject,)).fetchone()
        if not live:
            return "off"
        return "same" if report["subject_digest"] and reports.digest(conn, live) == report["subject_digest"] else "changed"
    if kind == "profile":
        row = conn.execute("SELECT user_id, version, state FROM social_profiles WHERE public_id=?", (subject,)).fetchone()
        held = row and conn.execute("SELECT 1 FROM social_holds WHERE kind='profile' AND subject_id=? AND lifted_at IS NULL", (row["user_id"],)).fetchone()
        return "gone" if not row else "hidden" if held else "changed" if row["version"] != report["subject_version"] else "off" if row["state"] != "on" else "same"
    table = "social_posts" if kind == "post" else "social_comments"
    row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (subject,)).fetchone()
    if not row:
        return "gone"
    if conn.execute("SELECT 1 FROM social_holds WHERE kind=? AND subject_id=? AND lifted_at IS NULL", (kind, subject)).fetchone():
        return "hidden"
    if row["version"] != report["subject_version"]:
        return "changed"
    return "withdrawn" if kind == "post" and row["state"] != "published" else "same"


def _listed(conn, row) -> dict:
    return {"id": row["id"], "kind": row["kind"], "state": row["state"], "outcome": row["outcome"], "created_at": row["created_at"],
            "decided_at": row["decided_at"], "purge_after": row["purge_after"], "purged": row["purged_at"] is not None, "version": row["version"],
            **({"source_now": source_now(conn, row)} if row["state"] == "open" else {})}


def _detail(conn, row) -> dict:
    files = conn.execute("SELECT position, role, size, media_type, filename FROM report_media WHERE report_id=? ORDER BY position", (row["id"],)).fetchall()
    return {**_listed(conn, row), "source_now": source_now(conn, row), "subject_version": row["subject_version"], "reason": row["reason"],
            "evidence": json.loads(row["evidence_json"]), "files": [dict(item) for item in files], "note": row["note"],
            "actions": list(ALLOWED[row["kind"]])}


# ── Routes ───────────────────────────────────────────────────────────────────

def queue(state: str = Query("open"), current_user: dict = Depends(admin)):
    """Open reports oldest first, or decided ones newest first. Who reported is not said."""
    if state not in ("open", "closed"):
        fail(400, "invalid_request", "state is open or closed")
    retention.expire()
    with database() as conn:
        admin_now(conn, current_user)
        order = "created_at, id" if state == "open" else "decided_at DESC, id"
        rows = conn.execute(f"SELECT * FROM reports WHERE state=? ORDER BY {order} LIMIT 200", (state,)).fetchall()
        return {"reports": [_listed(conn, row) for row in rows], "days": retention.DAYS}


def detail(report_id: str, current_user: dict = Depends(admin)):
    retention.expire()
    with database() as conn:
        admin_now(conn, current_user)
        return _detail(conn, _report(conn, report_id))


def file(report_id: str, position: str, current_user: dict = Depends(admin)):
    """One picture or file of the evidence, after the same checks. Not kept by the browser; no address of the store."""
    retention.expire()
    with database() as conn:
        admin_now(conn, current_user)   # before anything about the address is answered
        _report(conn, report_id)
        row = position.isdigit() and len(position) <= 2 and conn.execute("SELECT * FROM report_media WHERE report_id=? AND position=?",
                                                                         (report_id, int(position))).fetchone()
        if not row:
            fail(404, "report_not_found", "This file of the report cannot be found")
        data = revisions.read_asset({"sha256": row["sha256"], "size": row["size"]})
    name = row["filename"].replace('"', "")
    headers = {**NO_STORE, **({"Content-Disposition": f'inline; filename="{name}"'} if name else {})}
    return Response(data, media_type=row["media_type"], headers=headers)


def decide(report_id: str, body: dict = Body(...), current_user: dict = Depends(admin)):
    """Body: report_version, subject_version, action (dismiss, hide or end_grant) and reason."""
    _fields(body, {"report_version", "subject_version", "action", "reason"})
    report_version = _integer(body.get("report_version"), "report_version", 1, 2**53)
    subject_version = _integer(body.get("subject_version"), "subject_version", 0, 2**53)
    action = body.get("action")
    if action not in ACTIONS:
        fail(400, "invalid_request", "action is dismiss, hide or end_grant")
    note = _text(body.get("reason"), "reason", NOTE, required=True).strip()
    with database(write=True) as conn:
        admin_now(conn, current_user)
        report = _report(conn, report_id)
        if report["state"] == "closed":
            if report["outcome"] == ACTIONS[action] and report["note"] == note:
                return _detail(conn, report)   # this decision was made already; its answer got lost
            fail(409, "report_decided", "This report was decided already", current=_detail(conn, report))
        if action not in ALLOWED[report["kind"]]:
            fail(400, "invalid_request", f"A {report['kind']} report can be: " + ", ".join(ALLOWED[report["kind"]]))
        if report["version"] != report_version:
            fail(409, "stale", "This report was changed in the meantime", current=_detail(conn, report))
        if action != "dismiss":
            if subject_version != report["subject_version"] or source_now(conn, report) != "same":
                fail(409, "report_source_changed", "What was reported has changed since. Only dismissing is possible now", current=_detail(conn, report))
            if action == "hide":
                _hide(conn, current_user, report)
            else:
                moment = now()
                conn.execute("UPDATE shares SET state='ended', ended_by='source', ended_at=? WHERE id=? AND state='active'", (moment, report["subject_id"]))
                conn.execute("INSERT OR IGNORE INTO share_endings (share_id, cause, at) VALUES (?, 'moderated', ?)", (report["subject_id"], moment))
        moment = now()
        conn.execute("UPDATE reports SET state='closed', outcome=?, note=?, decided_by=?, decided_at=?, purge_after=?, version=version+1 WHERE id=?",
                     (ACTIONS[action], note, current_user["id"], moment, retention.after_days(), report_id))
        _log_user_action(conn, current_user, "report_decided", metadata={"report": report_id, "outcome": ACTIONS[action]})
        return _detail(conn, _report(conn, report_id))


def _hide(conn, admin: dict, report) -> None:
    if report["kind"] == "profile":
        subject = conn.execute("SELECT user_id FROM social_profiles WHERE public_id=?", (report["subject_id"],)).fetchone()["user_id"]
    else:
        subject = report["subject_id"]
    if not conn.execute("SELECT 1 FROM social_holds WHERE kind=? AND subject_id=? AND lifted_at IS NULL", (report["kind"], subject)).fetchone():
        conn.execute("INSERT INTO social_holds (id, kind, subject_id, subject_user_id, report_id, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                     (shown.new_id(), report["kind"], subject, report["subject_user_id"], report["id"], admin["id"], now()))


def holds(current_user: dict = Depends(admin)):
    """What is hidden now, by which report, if that is still kept. Not the content: that is in the report while it is kept."""
    with database() as conn:
        admin_now(conn, current_user)
        rows = conn.execute("SELECT h.id, h.kind, h.created_at, h.report_id FROM social_holds h WHERE h.lifted_at IS NULL ORDER BY h.created_at DESC LIMIT 500").fetchall()
        return {"holds": [dict(row) for row in rows]}


def lift(hold_id: str, body: dict = Body(...), current_user: dict = Depends(admin)):
    """Body: reason. The post, comment or profile is shown again only as its author has it now. Lifting it again answers the same."""
    _fields(body, {"reason"})
    reason = _text(body.get("reason"), "reason", NOTE, required=True).strip()
    retention.expire()
    with database(write=True) as conn:
        admin_now(conn, current_user)
        row = conn.execute("SELECT * FROM social_holds WHERE id=?", (hold_id,)).fetchone()
        if not row:
            fail(404, "hold_not_found", "Nothing is hidden under this id")
        if row["lifted_at"] is None:
            # The note and who lifted it are kept as long as the report is; after that only that and when it was lifted.
            kept = row["report_id"] and conn.execute(f"SELECT 1 FROM reports r WHERE r.id=:id AND {retention.KEPT}", {"id": row["report_id"], "now": now()}).fetchone()
            conn.execute("UPDATE social_holds SET lifted_at=?, lifted_by=?, lift_reason=? WHERE id=?",
                         (now(), current_user["id"] if kept else None, reason if kept else None, hold_id))
            _log_user_action(conn, current_user, "hold_lifted", metadata={"hold": hold_id, "kind": row["kind"]})
    return holds(current_user)


def purge(report_id: str, current_user: dict = Depends(admin)):
    """Forget a decided report now, before its 90 days. What was decided, and what is hidden, stays."""
    with assets.LIBRARY:
        with database(write=True) as conn:
            admin_now(conn, current_user)
            row = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
            if not row:
                fail(404, "report_not_found", "This report cannot be found")
            if row["state"] == "open":
                fail(409, "report_open", "Decide this report before purging it")
            hashes = retention.purge(conn, [report_id])
            if hashes or row["purged_at"] is None:
                _log_user_action(conn, current_user, "report_purged", metadata={"report": report_id})
        media.discard(hashes)
    with database() as conn:
        return _listed(conn, conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone())
