"""Read-only operator status, available independently of optional provider assistance."""
from fastapi import Depends
from fastapi.responses import JSONResponse

from app.auth.service import require_admin
from app.core.database import database
from app.core.errors import fail
from app.ocr import models
from app.sharing import access


def status(user: dict = Depends(require_admin)):
    with database() as conn:
        access.member_now(conn, user)
        if not conn.execute('SELECT 1 FROM users WHERE id=? AND is_admin=1', (user['id'],)).fetchone():
            fail(403, 'admin_required', 'An administrator needs to check the server OCR settings')
        return JSONResponse(models.describe(), headers={'Cache-Control': 'private, no-store'})
