"""Core application endpoints."""
from app.core.foundation import *

def health():
    """Healthy only when the database answers and files can be stored; the container healthcheck uses this."""
    try:
        conn = get_db()
        try:
            conn.execute("SELECT COUNT(*) FROM users").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Database unavailable")
    if not all(os.access(folder, os.W_OK | os.X_OK) for folder in (DATA_ROOT, DATA_DIR)):
        raise HTTPException(status_code=503, detail="Storage unavailable")
    return {"status": "ok"}

# ── Recipes ───────────────────────────────────────────────────────────────────


__all__ = [name for name in globals() if not name.startswith("__")]
