"""Pure backup bookkeeping; never import the web app or create data directories."""
from app.ai_import.accounting_store import interrupt


def forget(conn):
    interrupt(conn)
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_import_connections'").fetchone():
        conn.execute('DELETE FROM ai_import_keys')
        conn.execute('DELETE FROM ai_import_requests')
        conn.execute('UPDATE ai_import_connections SET enabled=0,version=version+1')
        conn.execute("UPDATE ai_import_policy SET local_origins_json='[]',version=version+1")
