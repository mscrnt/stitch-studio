"""Reporting a post, a comment, a profile or a share that one can see now.

The server writes down what the person could see, from the same rules that showed it to them, in the same transaction:
nothing that the person sends is taken as evidence. A report of something that cannot be seen, does not exist or is
one's own is answered the same way, and nothing is kept. The report keeps its own references to the pictures and files
that were seen, so that an administrator can look at them after the author withdrew or deleted the thing, but never more
than was seen then: not a later version, not the original files of a pattern, not a project, an account or other comments.

A report hides nothing and changes nothing for anybody. Its reporter sees their own reason, date and how it was decided;
nobody else sees that it exists, except administrators in the review (app/moderation/review.py)."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

from fastapi import Body, Depends

from app.auth.service import get_current_user
from app.core import assets
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.inventory import pictures as item_pictures
from app.moderation import retention
from app.projects import revisions
from app.projects.revisions import now
from app.projects.service import _EVENT_ID, _fields, _identifier, _text
from app.sharing import access
from app.social import media, policy, shown

KINDS = ("post", "comment", "profile", "share")
REASON, EVIDENCE = 2000, 65536   # characters
MOST_FILES, MOST_BYTES = 12, 50 * 1024 * 1024   # 50 MB, as the app counts the size of a PDF
PER_HOUR, MOST_OPEN = 10, 20
# A pattern's files that a report keeps, in this order. The thumbnail is drawn from them, and so are the pages where the PDF is kept:
# those are left out. Every other file is needed: when one of them cannot be kept, there is no report.
FILE_ORDER = ("text", "pdf", "image", "page")


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _unknown():
    fail(404, "report_subject_not_found", "There is nothing here that you can report")


def _missing():
    fail(410, "report_file_missing", "A file of this cannot be kept. Nothing was sent")


def digest(conn, share) -> str:
    """What the recipient of a live share is shown of it now, as one hash: the item's chosen fields and its picture as it is,
    or the pinned pattern version with its terms. Not who shared it. A changed digest says only that it changed."""
    seen = access.shown(conn, share)
    content = {key: value for key, value in seen.items() if key not in ("id", "from")}
    if share["kind"] == "item" and "picture" in json.loads(share["fields_json"]):
        # Stock pictures are named by their hash, so the name says which picture it is.
        content["picture_file"] = conn.execute("SELECT picture FROM inventory_items WHERE id=?", (share["item_id"],)).fetchone()["picture"] or ""
    return _hash(content)


# ── What the reporter sees now ───────────────────────────────────────────────
# Each answers (evidence, files, whose it is, its version, for a share the digest of what it shows). Files are (role, sha256, size, media type, file name, bytes to store or None).

def _post(conn, seen: dict, post_id: str):
    row = conn.execute(f"{shown.POST_ROWS} WHERE p.id=:post AND p.author_id <> :viewer AND {policy.post_seen()}", {**seen, "post": post_id}).fetchone()
    if not row:
        _unknown()
    pictures = conn.execute("SELECT sha256, size, alt, width, height FROM social_media WHERE post_id=? ORDER BY position", (post_id,)).fetchall()
    evidence = {"author": row["a_name"] or row["a_user"], "author_username": row["a_user"], "body": row["body"], "audience": row["audience"], "created_at": row["created_at"], "edited_at": row["edited_at"],
                "pictures": [{"alt": item["alt"], "width": item["width"], "height": item["height"]} for item in pictures]}
    from app.social import patterns
    attached, bundles = patterns.evidence(conn, post_id)
    if attached:
        evidence['patterns'] = attached
    return evidence, [("picture", item["sha256"], item["size"], "image/jpeg", "", None) for item in pictures]+bundles, row["author_id"], row["version"], None


def _comment(conn, seen: dict, comment_id: str):
    row = conn.execute(f"SELECT c.*, sp.display_name, u.username FROM social_comments c JOIN social_profiles sp ON sp.user_id=c.author_id JOIN users u ON u.id=c.author_id "
                       f"WHERE c.id=:comment AND c.author_id <> :viewer AND {policy.comment_seen()}", {**seen, "comment": comment_id}).fetchone()
    if not row:
        _unknown()
    parent = conn.execute(f"{shown.POST_ROWS} WHERE p.id=:post AND {policy.post_seen()}", {**seen, "post": row["post_id"]}).fetchone()
    # Only the comment, and the words of the post it answers: not the rest of the thread, not the post's pictures.
    evidence = {"author": row["display_name"] or row["username"], "author_username": row["username"], "body": row["body"], "created_at": row["created_at"],
                "updated_at": row["updated_at"], "post": {"author": parent["a_name"] or parent["a_user"], "body": parent["body"]}}
    return evidence, [], row["author_id"], row["version"], None


def _profile(conn, seen: dict, public_id: str):
    row = conn.execute(f"SELECT sp.*, (SELECT username FROM users WHERE id=sp.user_id) AS username FROM social_profiles sp WHERE sp.public_id=:person AND sp.user_id <> :viewer AND {policy.identity_seen('sp.user_id')}",
                       {**seen, "person": public_id}).fetchone()
    if not row:
        _unknown()
    page_open = conn.execute(f"SELECT {policy.profile_seen('sp')} FROM social_profiles sp WHERE sp.user_id=:person", {**seen, "person": row["user_id"]}).fetchone()[0]
    # The bio only where the reporter could read it: a private page shows just the name and picture.
    evidence = {"name": row["display_name"] or row["username"], "username": row["username"], "page_open": bool(page_open), **({"bio": row["bio"]} if page_open else {}), "avatar": bool(row["avatar_sha256"])}
    files = [("avatar", row["avatar_sha256"], row["avatar_size"], "image/jpeg", "", None)] if row["avatar_sha256"] else []
    return evidence, files, row["user_id"], row["version"], None


def _share(conn, user: dict, share_id: str):
    share = conn.execute(f"SELECT s.* FROM shares s WHERE s.id=? AND s.recipient_id=? AND {access.LIVE}", (share_id, user["id"])).fetchone()
    if not share:
        _unknown()
    seen = access.shown(conn, share)
    evidence = {key: value for key, value in seen.items() if key != "id"}
    files = []
    if share["kind"] == "item":
        name = conn.execute("SELECT picture FROM inventory_items WHERE id=?", (share["item_id"],)).fetchone()["picture"]
        if "picture" in json.loads(share["fields_json"]) and name:
            if not item_pictures.NAME.fullmatch(name):
                _missing()
            try:   # the stock picture can change any time: the report keeps a copy of its own
                data = (item_pictures.FOLDER / name).read_bytes()
            except OSError:
                _missing()
            files.append(("item_picture", hashlib.sha256(data).hexdigest(), len(data), "image/jpeg", "", data))
    else:
        # Every file of the shared version that was shown, in a fixed order; terms and credit are in the evidence. What is drawn
        # from a kept file is left out, and the evidence says so. create() refuses when they do not fit.
        listed = sorted(evidence["pattern"]["files"], key=lambda item: (FILE_ORDER.index(item["role"]) if item["role"] in FILE_ORDER else 99, item["position"]))
        has_pdf = any(item["role"] == "pdf" for item in listed)
        kept = set()
        for item in listed:
            if item["role"] not in FILE_ORDER or (item["role"] == "page" and has_pdf):
                continue
            asset = conn.execute("SELECT sha256, size FROM pattern_revision_assets WHERE id=?", (item["id"],)).fetchone()
            if not asset:
                _missing()
            files.append(("pattern_file", asset["sha256"], asset["size"], item["media_type"], item["filename"], None))
            kept.add(item["id"])
        evidence["pattern"]["files"] = [{key: value for key, value in item.items() if key != "id"} | {"kept": item["id"] in kept}
                                        for item in evidence["pattern"]["files"]]
        if native := evidence.get("native"):   # the written pattern exactly as it was passed on (version 20): never what it was made from
            files.append(("pattern_file", native["sha256"], native["size"], "application/json", "pattern.stitch-native-transfer.json", None))
            evidence["native"] = {**native, "kept": True}
        if charts := evidence.get('charts'):
            for chart in charts:
                files.append(('pattern_file', chart['sha256'], chart['size'], 'application/json',
                              f"chart-{chart['position'] + 1}.stitch-chart-transfer.json", None))
                files.append(('picture', chart['preview_sha256'], chart['preview_size'], 'image/png', '', None))
            evidence['charts'] = [{**chart, 'kept': True} for chart in charts]
    return evidence, files, share["owner_id"], 1, digest(conn, share)


def _mine(row) -> dict:
    """What a reporter sees of their own report."""
    disposition = "open" if row["state"] == "open" else "dismissed" if row["outcome"] == "dismissed" else "actioned"
    return {"id": row["id"], "kind": row["kind"], "reason": row["reason"], "created_at": row["created_at"], "disposition": disposition,
            "decided_at": row["decided_at"]}


# ── Routes ───────────────────────────────────────────────────────────────────

def create(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Body: op_id, kind, subject, reason. The same request again answers the first report."""
    _fields(body, {"op_id", "kind", "subject", "reason"})
    op_id = _identifier(body.get("op_id"), "op_id", _EVENT_ID)
    if body.get("kind") not in KINDS:
        fail(400, "invalid_request", "kind is one of " + ", ".join(KINDS))
    subject = body.get("subject")
    if not isinstance(subject, str) or not 1 <= len(subject) <= 64:
        fail(400, "invalid_request", "subject names what is reported")
    reason = _text(body.get("reason"), "reason", REASON, required=True).strip()
    asked = _hash({"kind": body["kind"], "subject": subject, "reason": reason})
    stored = []
    with assets.LIBRARY, assets.PHOTOS:
        try:
            with database(write=True) as conn:
                seen = policy.member(conn, current_user)
                done = conn.execute("SELECT * FROM reports WHERE reporter_id=? AND op_id=?", (current_user["id"], op_id)).fetchone()
                if done:
                    if done["request_sha256"] != asked:
                        fail(409, "operation_reused", "This operation id was used for another report")
                    return {"report": _mine(done), "created": False}
                capture = {"post": _post, "comment": _comment, "profile": _profile}.get(body["kind"])
                evidence, files, owner, version, shown_digest = capture(conn, seen, subject) if capture else _share(conn, current_user, subject)
                mine = conn.execute("SELECT SUM(state='open'), SUM(created_at > ?) FROM reports WHERE reporter_id=?",
                                    ((datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(), current_user["id"])).fetchone()
                if (mine[0] or 0) >= MOST_OPEN or (mine[1] or 0) >= PER_HOUR:
                    fail(429, "report_limit", f"You can have {MOST_OPEN} open reports and send {PER_HOUR} an hour")
                same = conn.execute("SELECT id FROM reports WHERE reporter_id=? AND kind=? AND subject_id=? AND state='open'",
                                    (current_user["id"], body["kind"], subject)).fetchone()
                if same:
                    fail(409, "report_open", "You reported this already. It has not been decided yet", report=same["id"])
                text = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"))
                if len(text) > EVIDENCE or len(files) > MOST_FILES or sum(item[2] for item in files) > MOST_BYTES:
                    fail(413, "report_too_large", "This is too large to keep as a report. Nothing was sent")
                for _, sha, size, _, _, data in files:
                    if data is not None:   # a copy of its own, in the store of files that do not change
                        stored.append(revisions.store(data)[0])
                    elif not revisions.is_present({"sha256": sha, "size": size}):
                        _missing()
                report_id = shown.new_id()
                conn.execute("INSERT INTO reports (id, reporter_id, op_id, request_sha256, kind, subject_id, subject_user_id, subject_version, subject_digest, "
                             "reason, evidence_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                             (report_id, current_user["id"], op_id, asked, body["kind"], subject, owner, version, shown_digest, reason, text, now()))
                conn.executemany("INSERT INTO report_media (report_id, position, role, sha256, size, media_type, filename) VALUES (?,?,?,?,?,?,?)",
                                 [(report_id, position, role, sha, size, kind, name) for position, (role, sha, size, kind, name, _) in enumerate(files)])
                _log_user_action(conn, current_user, "report_sent", metadata={"report": report_id, "kind": body["kind"]})
                return {"report": _mine(conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()), "created": True}
        except Exception:
            media.discard(stored)   # copies that no report took
            raise


def mine(current_user: dict = Depends(get_current_user)):
    """One's own reports: reason, date and how it was decided. Never a note of an administrator or what was kept.
    A purged report is nobody's any more, so it is not listed."""
    retention.expire()
    with database() as conn:
        policy.member(conn, current_user)
        rows = conn.execute("SELECT * FROM reports WHERE reporter_id=? ORDER BY created_at DESC, id LIMIT 200", (current_user["id"],)).fetchall()
        return {"reports": [_mine(row) for row in rows], "limits": {"reason": REASON, "open": MOST_OPEN, "per_hour": PER_HOUR}}
