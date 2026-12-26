"""Authentication endpoints and account security workflows."""
from app.auth import attempts, identity, passwords
from app.core import library
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import *

MAX_CODE_FAILURES = 5
# All that an account can reach before its owner has replaced a temporary password.
# SQL: whoever this row of users is about may use the app. The only such rule, for every kind of sign-in.
MAY_SIGN_IN = "disabled_at IS NULL AND admission='active'"
WHILE_PASSWORD_IS_TEMPORARY = {"/api/auth/me", "/api/auth/change-password", "/api/auth/logout"}


def _given(data, key: str, limit: int = 1024) -> str:
    value = data.get(key) if isinstance(data, dict) else None
    if value is not None and (not isinstance(value, str) or len(value) > limit):
        fail(400, "invalid_request", f"{key} is not usable")
    return value or ""


def new_username(value) -> str:
    """Names from before this rule stay as they are."""
    name = value.strip() if isinstance(value, str) else ""
    if not name or len(name) > 80 or not name.isprintable():
        fail(400, "username_invalid", "Username must have 1 to 80 characters that can be read")
    return name


def new_password_hash(password) -> str:
    try:
        return passwords.make_hash(password)
    except passwords.Refused as exc:
        fail(400, exc.code, str(exc))


def _open_session(conn, user_id: str, challenge: bool = False) -> str:
    """Only for a transaction in which the account was just checked."""
    now, token = datetime.utcnow(), secrets.token_hex(32)
    lifetime = timedelta(minutes=CHALLENGE_LIFETIME_MINS) if challenge else timedelta(days=SESSION_LIFETIME_DAYS)
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now.isoformat(),))
    conn.execute("INSERT INTO sessions (token, user_id, created_date, expires_at, is_challenge) VALUES (?,?,?,?,?)",
                 (token, user_id, now.isoformat(), (now + lifetime).isoformat(), int(challenge)))
    return token


def _about(user: dict) -> dict:
    from app import ownership

    about = {**_user_dict(user), "library": library.current()}
    if user.get('preview'):
        about['preview']=user['preview']
    if user.get("is_admin"):   # that there are some, and nothing about them
        with database() as conn:
            about["records_waiting"] = ownership.waiting(conn)
            about["applicants_waiting"] = conn.execute("SELECT COUNT(*) FROM users WHERE admission='pending'").fetchone()[0]
    return about


def _signed_in(request: Request, token: str, user: dict, more: dict | None = None) -> Response:
    response = JSONResponse({"token": token, "user": _about(user), **(more or {})})
    _set_auth_cookies(response, token, request)
    _auth_ok(request, user["username"])
    return response


def _try(request: Request, username: str, what: str = "") -> str:
    """Counts one try at a password, a code or an account. Returns the place it came from."""
    ip = _get_client_ip(request)
    if not attempts.start(ip, username, what):
        _auth_fail(request, reason="rate_limited", username=username)
        fail(429, "too_many_attempts", "Too many failed attempts. Please wait 15 minutes.")
    return ip


def setup_status():
    conn = get_db()
    count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    conn.close()
    return {"setup_required": count == 0}


def setup_admin(data: dict, request: Request):
    username, password_hash = new_username(_given(data, "username")), None
    if not setup_status()["setup_required"]:   # before the slow hash
        fail(409, "setup_done", "Setup has already been completed")
    password_hash = new_password_hash(data.get("password"))
    with database(write=True) as conn:   # of two at the same time, one waits here and then finds the other's account
        if conn.execute("SELECT 1 FROM users").fetchone():
            fail(409, "setup_done", "Setup has already been completed")
        uid = str(uuid.uuid4())
        identity.add_user(conn, id=uid, username=username, password_hash=password_hash, is_admin=1, created_date=datetime.utcnow().isoformat())
        token = _open_session(conn, uid)
        user = dict(conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone())
    return _signed_in(request, token, user)


def _authenticate(request: Request, token: str) -> dict:
    """The one place that decides whose request this is. Every route that is not public comes through here."""
    token=getattr(request.state,'preview_token',None) or token
    if not token:
        raise HTTPException(status_code=401, detail="Not logged in")
    if token.startswith('preview.'):
        from app.admin import preview
        user=preview.authenticate(request,token)
        if not preview._allowed(request):
            fail(403,'preview_read_only','This preview is read-only')
        expected=request.headers.get('X-Stitch-User')
        if expected and expected!=user['id']:
            fail(401,'different_user','Somebody else is signed in now')
        wanted=request.headers.get('X-Stitch-Library')
        if wanted and wanted!=library.current():
            fail(409,'library_restored','The library was restored. Open a new preview')
        return user
    conn = get_db()
    row = conn.execute(
        "SELECT u.* FROM users u JOIN sessions s ON u.id=s.user_id "
        f"WHERE s.token=? AND s.is_challenge=0 AND s.expires_at > ? AND {MAY_SIGN_IN}", (token, datetime.utcnow().isoformat())
    ).fetchone()
    wanted = request.headers.get("X-Stitch-Library")
    here = library.name(conn) if wanted else None
    conn.close()
    if not row:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    # Work that waited offline names its owner, so it can never be taken for somebody else's.
    expected = request.headers.get("X-Stitch-User")
    if expected and expected != row["id"]:
        fail(401, "different_user", "Somebody else is signed in now")
    if row["temporary_until"] and request.url.path not in WHILE_PASSWORD_IS_TEMPORARY:
        fail(403, "password_change_required", "Choose a new password first")
    if wanted != here:
        fail(409, "library_restored", "The library was restored from a backup. Load this again")
    return dict(row)


def get_current_user(request: Request) -> dict:
    return _authenticate(request, _request_session_token(request))


def require_admin(current_user: dict = Depends(get_current_user)) -> dict:
    if not current_user["is_admin"]:
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user


def _verify_token_param(request: Request, token: Optional[str] = None) -> None:
    """Auth check for file-serving endpoints where the browser sends token as
    a query param instead of a header (used by <img> and <iframe> tags)."""
    _authenticate(request, token or _request_session_token(request))

# ── Auth routes ───────────────────────────────────────────────────────────────

def login(data: dict, request: Request):
    username, password = _given(data, "username").strip(), _given(data, "password")
    if not username or not password:
        raise HTTPException(status_code=400, detail="Username and password required")
    ip = _try(request, username)

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username_key=?", (identity.username_key(username),)).fetchone()   # one at most: v0046
    conn.close()
    # An unknown name takes as long as a known one and gets the same answer.
    if not passwords.matches(password, user["password_hash"] if user else None):
        _auth_fail(request, reason="bad_password" if user else "unknown_user", username=username)
        fail(401, "wrong_sign_in", "Incorrect username or password")

    # From here on the person knows the password, so they may hear what is wrong with the account.
    with database(write=True) as conn:
        user = conn.execute("SELECT * FROM users WHERE id=? AND password_hash=?", (user["id"], user["password_hash"])).fetchone()
        if not user:   # changed while the old one was being checked
            fail(401, "wrong_sign_in", "Incorrect username or password")
        if user["admission"] != "active":   # this answer is how an applicant hears how it stands, as often as they like
            attempts.succeeded(ip, username)
            _auth_fail(request, reason=f"account_{user['admission']}", username=username)
            fail(403, f"account_{user['admission']}", "An administrator has not approved this account yet" if user["admission"] == "pending" else
                 "An administrator declined the request for this account")
        if user["disabled_at"]:
            _auth_fail(request, reason="account_disabled", username=username)
            fail(403, "account_disabled", "This account is turned off. Ask an administrator of this Stitch Studio.")
        if user["temporary_until"] and user["temporary_until"] < datetime.utcnow().isoformat():
            _auth_fail(request, reason="temporary_password_expired", username=username)
            fail(403, "temporary_password_expired", "This temporary password has expired. Ask an administrator for a new one.")
        token = _open_session(conn, user["id"], challenge=bool(user["totp_enabled"]))
    if user["totp_enabled"]:
        return {"needs_2fa": True, "challenge_token": token}
    attempts.succeeded(ip, username)
    return _signed_in(request, token, dict(user))


def logout(request: Request):
    token = _request_session_token(request)
    if token:
        conn = get_db()
        conn.execute("DELETE FROM sessions WHERE token=?", (token,))
        conn.commit()
        conn.close()
    # ST-196: and what the browser kept of this account for a day (pictures, covers, pinned pages), so that a shared
    # browser shows none of it to whoever comes next. Browsers do this over HTTPS only.
    response = JSONResponse({"message": "Logged out"}, headers={"Clear-Site-Data": '"cache"'})
    _clear_auth_cookies(response, request)
    return response


def get_me(current_user: dict = Depends(get_current_user)):
    return _about(current_user)


def get_navigation_progress(current_user: dict = Depends(get_current_user)):
    conn = get_db()
    row = conn.execute(
        "SELECT data_json, updated_at FROM app_navigation_progress WHERE user_id=?",
        (current_user["id"],)
    ).fetchone()
    conn.close()
    if not row:
        return {"exists": False}
    try:
        data = json.loads(row["data_json"] or "{}")
    except json.JSONDecodeError:
        data = {}
    return {"exists": True, "updatedAt": row["updated_at"], **data}


def save_navigation_progress(data: dict = Body(default={}), current_user: dict = Depends(get_current_user)):
    allowed_views = {"home", "projects", "recipes", "sharedPatterns", "inventory", "yarnDatabase", "shopping", "community", "ravelryFavorites", "shared", "timeline", "calculators", "settings", "stats", "help"}
    active_view = str(data.get("activeView") or data.get("active_view") or "home")
    if active_view not in allowed_views:
        active_view = "home"
    payload = {
        "activeView": active_view,
        "recipeId": str(data.get("recipeId") or "")[:160],
        "initialViewMode": str(data.get("initialViewMode") or data.get("initial_view_mode") or "original")[:40],
        "yarnId": str(data.get("yarnId") or "")[:160],
        "projectId": str(data.get("projectId") or "")[:160],
        "updatedAt": datetime.utcnow().isoformat(),
    }
    now = payload["updatedAt"]
    conn = get_db()
    conn.execute(
        """
        INSERT INTO app_navigation_progress (user_id,data_json,updated_at)
        VALUES (?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET
            data_json=excluded.data_json,
            updated_at=excluded.updated_at
        """,
        (current_user["id"], json.dumps(payload), now)
    )
    conn.commit()
    conn.close()
    return {"exists": True, **payload}


def _user_tools_dict(row) -> dict:
    if not row:
        return {"exists": False, "data": {}, "updatedAt": ""}
    try:
        data = json.loads(row["data_json"] or "{}")
    except (TypeError, json.JSONDecodeError):
        data = {}
    return {
        "exists": True,
        "data": data if isinstance(data, dict) else {},
        "updatedAt": row["updated_at"],
    }


# Named with a `user_` prefix so wire_services() cannot clobber the recipe-scoped
# get_recipe_knitting_tools / save_recipe_knitting_tools in app.recipes.repository.
def get_user_knitting_tools(current_user: dict = Depends(get_current_user)):
    conn = get_db()
    row = conn.execute(
        "SELECT data_json, updated_at FROM app_knitting_tools WHERE user_id=?",
        (current_user["id"],)
    ).fetchone()
    conn.close()
    return _user_tools_dict(row)


def save_user_knitting_tools(data: dict = Body(default={}), current_user: dict = Depends(get_current_user)):
    payload = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
    if not isinstance(payload, dict):
        payload = {}
    payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(payload_json.encode("utf-8")) > 200_000:
        raise HTTPException(status_code=413, detail="Tool data is too large")
    now = datetime.utcnow().isoformat()
    conn = get_db()
    conn.execute(
        """
        INSERT INTO app_knitting_tools (user_id,data_json,updated_at)
        VALUES (?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET
            data_json=excluded.data_json,
            updated_at=excluded.updated_at
        """,
        (current_user["id"], payload_json, now)
    )
    conn.commit()
    row = conn.execute(
        "SELECT data_json, updated_at FROM app_knitting_tools WHERE user_id=?",
        (current_user["id"],)
    ).fetchone()
    conn.close()
    return _user_tools_dict(row)


def update_settings(data: dict, current_user: dict = Depends(get_current_user)):
    theme        = data.get("theme",        current_user.get("theme", "light"))
    language     = data.get("language",     current_user.get("language", "en"))
    currency     = data.get("currency",     current_user.get("currency", "NOK"))
    colour_theme = data.get("colour_theme", current_user.get("colour_theme", "studio"))
    background   = data.get("background",   current_user.get("background", "soft-paper"))
    if theme not in ("light", "dark"):
        raise HTTPException(status_code=400, detail="Invalid theme")
    if not isinstance(language, str) or not LANGUAGE_CODE_RE.fullmatch(language):
        raise HTTPException(status_code=400, detail="Invalid language")
    if currency not in ("NOK", "USD", "GBP", "HUF", "EUR"):
        raise HTTPException(status_code=400, detail="Invalid currency")
    if colour_theme not in ("studio", "terracotta", "rose", "lavender", "sage", "berry", "ocean", "willow"):
        raise HTTPException(status_code=400, detail="Invalid colour theme")
    if background not in ("floral", "default", "realistic", "plain-white", "cotton", "soft-paper", "warm-linen"):
        raise HTTPException(status_code=400, detail="Invalid background")
    conn = get_db()
    conn.execute(
        "UPDATE users SET theme=?, language=?, currency=?, colour_theme=?, background=? WHERE id=?",
        (theme, language, currency, colour_theme, background, current_user["id"])
    )
    conn.commit()
    conn.close()
    return {"theme": theme, "language": language, "currency": currency, "colour_theme": colour_theme, "background": background}


def change_password(data: dict, request: Request, current_user: dict = Depends(get_current_user)):
    """Ends every sign-in of this person, on all devices, and answers with a fresh one for this device.

    `mail_link`, if given, is a link from a message to this account, a welcome for one. Together with the password it proves
    that address. A link that does not, for whatever reason, changes nothing about the password: the answer says why.
    """
    from app.mail import own   # which needs this module
    old, new, link = _given(data, "old_password"), data.get("new_password"), _given(data, "mail_link", 200).strip()
    ip = _try(request, current_user["username"])
    if not passwords.matches(old, current_user["password_hash"]):
        _auth_fail(request, reason="bad_password", username=current_user["username"])
        fail(400, "wrong_password", "Current password is incorrect")
    password_hash = new_password_hash(new)
    if new == old:
        fail(400, "password_same", "Choose a password that is different from the one you have now")
    with database(write=True) as conn:
        grant, problem = own.welcomed(conn, current_user["id"], link) if link else (None, "")   # before the new password ends it
        # An administrator may have reset or disabled the account in the meantime. Then that counts, and not this.
        changed = conn.execute(f"UPDATE users SET password_hash=?, temporary_until=NULL WHERE id=? AND password_hash=? AND {MAY_SIGN_IN} "
                               "AND (temporary_until IS NULL OR temporary_until > ?)",
                               (password_hash, current_user["id"], current_user["password_hash"], datetime.utcnow().isoformat())).rowcount
        if not changed:
            fail(401, "session_ended", "This sign-in has ended")
        conn.execute("DELETE FROM sessions WHERE user_id=?", (current_user["id"],))
        token = _open_session(conn, current_user["id"])
        _log_user_action(conn, current_user, "password_updated",
                         metadata={"method": "after_reset" if current_user["temporary_until"] else "self_change"})
        told = own.welcome(conn, current_user, grant) if grant else None
        user = dict(conn.execute("SELECT * FROM users WHERE id=?", (current_user["id"],)).fetchone())
    attempts.succeeded(ip, current_user["username"])
    if told:
        told()
    return _signed_in(request, token, user, {"email_confirmed": grant["address"]} if grant else {"email_problem": problem} if problem else None)


# ── Admin: user management ────────────────────────────────────────────────────


def setup_2fa(current_user: dict = Depends(get_current_user)):
    """Generate a new TOTP secret and return a QR code URI for the authenticator app."""
    import pyotp, qrcode, base64, io as _io
    if current_user["totp_enabled"]:
        fail(409, "two_factor_on", "Two-factor sign-in is already on. Turn it off first to set up another device.")
    secret = pyotp.random_base32()
    totp   = pyotp.TOTP(secret)
    uri    = totp.provisioning_uri(name=current_user["username"], issuer_name="Stitch Studio")
    # Generate QR code as base64 PNG
    qr  = qrcode.make(uri)
    buf = _io.BytesIO()
    qr.save(buf, format="PNG")
    qr_b64 = base64.b64encode(buf.getvalue()).decode()
    # It becomes active after the user verifies. Until then it is kept apart, so stopping here locks nobody out.
    with database(write=True) as conn:
        conn.execute("UPDATE users SET totp_pending=? WHERE id=?", (secret, current_user["id"]))
    return {"secret": secret, "qr_code": f"data:image/png;base64,{qr_b64}"}


def verify_2fa_setup(data: dict, current_user: dict = Depends(get_current_user)):
    """Confirm the user's authenticator is working, then enable 2FA."""
    import pyotp
    code = _given(data, "code", 20).strip()
    with database(write=True) as conn:
        secret = conn.execute("SELECT totp_pending FROM users WHERE id=?", (current_user["id"],)).fetchone()["totp_pending"]
        if not secret:
            raise HTTPException(status_code=400, detail="No 2FA setup in progress")
        if not pyotp.TOTP(secret).verify(code, valid_window=1):
            fail(400, "wrong_code", "Please check the current code in your authenticator app.")
        conn.execute("UPDATE users SET totp_secret=?, totp_enabled=1, totp_pending=NULL WHERE id=?", (secret, current_user["id"]))
        _log_user_action(conn, current_user, "two_factor_enabled", metadata={})
    return {"message": "2FA enabled successfully"}


def disable_2fa(data: dict, request: Request, current_user: dict = Depends(get_current_user)):
    """User disables their own 2FA (requires password confirmation)."""
    ip = _try(request, current_user["username"])
    if not passwords.matches(_given(data, "password"), current_user["password_hash"]):
        fail(400, "wrong_password", "Incorrect password")
    with database(write=True) as conn:
        conn.execute("UPDATE users SET totp_secret=NULL, totp_pending=NULL, totp_enabled=0 WHERE id=?", (current_user["id"],))
        _log_user_action(conn, current_user, "two_factor_disabled", metadata={})
    attempts.succeeded(ip, current_user["username"])
    return {"message": "2FA disabled"}


def verify_2fa_login(data: dict, request: Request):
    """Second step of login when 2FA is enabled.
    The first login step returns needs_2fa=True and a temporary challenge token
    instead of a full session token. This endpoint exchanges the challenge + TOTP
    code for a real session token, once."""
    import pyotp
    challenge, code = _given(data, "challenge_token"), _given(data, "code", 20).strip()
    if not challenge or not code:
        raise HTTPException(status_code=400, detail="challenge_token and code required")
    token = problem = None
    with database(write=True) as conn:
        user = conn.execute("SELECT u.* FROM users u JOIN sessions s ON u.id=s.user_id WHERE s.token=? AND s.is_challenge=1 AND s.expires_at > ? "
                            f"AND {MAY_SIGN_IN} AND u.totp_enabled=1", (challenge, datetime.utcnow().isoformat())).fetchone()
        if not user:
            conn.execute("DELETE FROM sessions WHERE token=? AND is_challenge=1", (challenge,))
            problem = "invalid_2fa_challenge"
        elif not pyotp.TOTP(user["totp_secret"]).verify(code, valid_window=1):
            problem = "bad_2fa_code"
            conn.execute("UPDATE sessions SET failures=failures+1 WHERE token=?", (challenge,))
            if conn.execute("DELETE FROM sessions WHERE token=? AND failures >= ?", (challenge, MAX_CODE_FAILURES)).rowcount:
                problem = "too_many_2fa_codes"
        else:
            conn.execute("DELETE FROM sessions WHERE token=?", (challenge,))
            token = _open_session(conn, user["id"])
    if problem:
        _auth_fail(request, reason=problem, username=user["username"] if user else "")
        if problem == "bad_2fa_code":
            fail(401, "wrong_code", "Incorrect 2FA code")
        fail(401, "challenge_expired", "That sign-in attempt has expired. Please sign in again.")
    attempts.succeeded(_get_client_ip(request), user["username"])
    return _signed_in(request, token, dict(user))

# ── GitHub release notes ──────────────────────────────────────────────────────


__all__ = [name for name in globals() if not name.startswith("__")]
