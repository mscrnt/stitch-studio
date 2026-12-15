"""Core application endpoints."""
from app.core.foundation import *

def health():
    """Healthy only when the database answers; the container healthcheck uses this."""
    try:
        conn = get_db()
        try:
            conn.execute("SELECT COUNT(*) FROM users").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Database unavailable")
    return {"status": "ok"}

# ── Recipes ───────────────────────────────────────────────────────────────────


__all__ = [name for name in globals() if not name.startswith("__")]
