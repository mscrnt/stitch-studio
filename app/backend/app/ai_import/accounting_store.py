"""Pure restart/backup bookkeeping. Never import startup or send a request."""
from datetime import datetime, timezone


def interrupt(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_import_attempts'").fetchone():
        return
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("UPDATE ai_import_attempts SET state='cancelled',cost_state='not_sent',exposure_micro=0,estimated_cost_micro=0,finished_at=? WHERE state='reserved'", (now,))
    # A sending attempt might have reached the provider. It must not look free.
    conn.execute("UPDATE ai_import_attempts SET state='unknown',cost_state=CASE billing WHEN 'local' THEN 'local' ELSE 'unknown' END,finished_at=? WHERE state='sending'", (now,))
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_import_consents'").fetchone():
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_import_assistance'").fetchone():
            conn.execute("UPDATE native_import_assistance SET consent_id=NULL,state=CASE WHEN state IN ('waiting','preparing','sending') THEN 'cancelled' ELSE state END,updated_at=? WHERE consent_id IS NOT NULL OR state IN ('waiting','preparing','sending')",(now,))
        # Backup copies deliberately use connections without cascading FKs.
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_import_consent_images'").fetchone():
            conn.execute('DELETE FROM ai_import_consent_images')
        conn.execute('DELETE FROM ai_import_consents')
