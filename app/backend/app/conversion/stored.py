"""Import-free conversion bookkeeping for backup/restore and cleanup."""
from datetime import datetime, timedelta, timezone
import json

ACTIVE = ('queued', 'extracting', 'choices', 'reading', 'review')
WORKING = ('queued', 'extracting', 'reading')


def ready(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_import_runs'").fetchone() is not None


def stamp():
    return datetime.now(timezone.utc).isoformat()


def after():
    return (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()


def interrupt(conn):
    if ready(conn):
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_import_assistance'").fetchone():
            conn.execute("UPDATE native_import_assistance SET state='cancelled',updated_at=? WHERE state IN ('waiting','preparing','sending')",(stamp(),))
        conn.execute("UPDATE native_import_runs SET state='interrupted',failure_code='interrupted',finished_at=?,updated_at=?,expires_at=?,version=version+1 "
                     "WHERE state IN ('queued','extracting','reading')", (stamp(), stamp(), after()))


def expire(conn):
    if ready(conn):
        conn.execute("DELETE FROM native_import_runs WHERE expires_at IS NOT NULL AND expires_at<=? AND state NOT IN ('queued','extracting','reading','approved')", (stamp(),))


def latest(conn, recipe_id, owner_id):
    if not ready(conn):
        return None
    return conn.execute('SELECT * FROM native_import_runs WHERE recipe_id=? AND owner_id=? AND (expires_at IS NULL OR expires_at>?) '
                        'ORDER BY created_at DESC,id DESC LIMIT 1', (recipe_id, owner_id, stamp())).fetchone()


def view(row):
    if row is None:
        return None
    keys = ('id', 'recipe_id', 'revision_id', 'extraction_id', 'draft_id', 'approved_revision_id', 'state', 'failure_code',
            'version', 'created_at', 'updated_at', 'expires_at')
    return {**{key: row[key] for key in keys}, 'settings': json.loads(row['settings_json'])}
