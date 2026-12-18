"""How long a report is kept. Open: until an administrator decides it. Closed: 90 days after the decision, or until an
administrator purges it earlier. Purging keeps only what was decided, when, and about which kind of thing: not the
reason, the notes (also the note of showing it again), who reported or decided it, or anything of what was seen. Whatever an
administrator hid stays hidden, and a hold that was lifted stays lifted.

Purging runs at every start (also the first after a restore), before every read of reports, and on request. Reads check
the date themselves as well, so that evidence that has expired is never answered, even before it is cleaned up."""
from datetime import datetime, timedelta, timezone

from app.core import assets
from app.core.database import database
from app.projects.revisions import now
from app.social import media

DAYS = 90
# SQL for the report `r`: its reason and evidence may still be read.
KEPT = "(r.purged_at IS NULL AND (r.purge_after IS NULL OR r.purge_after > :now))"


def after_days(days: int = DAYS) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def purge(conn, report_ids: list[str]) -> list[str]:
    """Forget the content of these reports, in this transaction. Answers the files that they let go of: discard them after the commit."""
    hashes = []
    for report_id in report_ids:
        hashes += [row[0] for row in conn.execute("SELECT sha256 FROM report_media WHERE report_id=?", (report_id,))]
        conn.execute("DELETE FROM report_media WHERE report_id=?", (report_id,))
        conn.execute("UPDATE reports SET reason=NULL, evidence_json=NULL, note=NULL, reporter_id=NULL, decided_by=NULL, op_id=NULL, request_sha256=NULL, "
                     "subject_digest=NULL, purged_at=? WHERE id=? AND state='closed' AND purged_at IS NULL", (now(), report_id))
        # What hid or showed something because of this report: whether it is in force and when stay; the notes and who go.
        conn.execute("UPDATE social_holds SET lift_reason=NULL, lifted_by=NULL, created_by=NULL WHERE report_id=?", (report_id,))
    from app.charts import stored as charts
    hashes += charts.sweep(conn)
    return sorted(set(hashes))


def expire() -> int:
    """Purge every closed report whose time is up; and every closed Community submission (app/publishing/submissions.py),
    which keeps what was sent for the same 90 days."""
    with assets.LIBRARY:
        with database(write=True) as conn:
            due = [row[0] for row in conn.execute("SELECT id FROM reports WHERE state='closed' AND purged_at IS NULL AND purge_after <= ?", (now(),))]
            hashes = purge(conn, due)
        media.discard(hashes)
    from app.publishing import submissions   # it reads reports' administrators; imported late to keep the two apart
    return len(due) + submissions.expire()
