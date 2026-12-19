"""Replay receipts contain hashes and opaque ids, never payloads or credentials."""
from app.ai_import.accounting import digest, stamp
from app.core.errors import fail


def previous(conn,user,operation,purpose,body):
    sha=digest(body)
    row=conn.execute('SELECT * FROM ai_import_control_requests WHERE user_id=? AND operation_id=?',(user['id'],operation)).fetchone()
    if row and (row['purpose']!=purpose or row['request_sha256']!=sha):
        fail(409,'operation_reused','Please make a new request for this change')
    return row,sha


def remember(conn,user,operation,purpose,sha,subject):
    conn.execute('INSERT INTO ai_import_control_requests VALUES (?,?,?,?,?,?)',(user['id'],operation,purpose,sha,subject,stamp()))
