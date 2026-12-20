"""Admin users, logs, AI settings, 2FA administration, and announcements."""
from app.core.foundation import *
from app.admin import log_view
from app.ai import chatgpt_connection as cg_connection
from app.ai.chatgpt_protocol import ChatGPTError
from app.mail import settings as mail_settings
from app.auth.service import get_current_user, require_admin, _verify_token_param
import threading
from app.recipes.files import IMAGE_PDF_CONVERSION_LOCK, convert_images_to_pdf, _pdf_is_app_generated

# ── Shared helpers ────────────────────────────────────────────────────────────



def _ai_log_lines(limit: int, admin: dict) -> list[str]:
    from app.core.visibility import in_library

    conn = get_db()
    rows = conn.execute(f"""
        SELECT
            j.id, j.recipe_title, j.status, j.progress_stage, j.error, j.provider, j.model,
            j.generated_by, j.pages_sent, j.result_text_chars, j.duration_seconds,
            j.created_at, j.started_at, j.finished_at,
            u.prompt_tokens, u.completion_tokens, u.total_tokens, u.generated_words, u.success
        FROM ai_text_jobs j
        LEFT JOIN ai_usage_events u ON u.job_id=j.id
        WHERE {in_library('j.recipe_id')}
        ORDER BY COALESCE(NULLIF(j.finished_at, ''), NULLIF(j.started_at, ''), j.created_at) DESC
        LIMIT ?
    """, (admin["id"], limit)).fetchall()
    conn.close()
    result = []
    for row in reversed(rows):
        ts = row["finished_at"] or row["started_at"] or row["created_at"]
        model = " / ".join(part for part in (row["provider"], row["model"]) if part) or "unknown-model"
        bits = [
            f"{ts} AI_JOB",
            f"status={row['status']}",
            f"recipe={row['recipe_title'] or row['id']}",
            f"model={model}",
            f"pages={row['pages_sent'] or 0}",
        ]
        if row["duration_seconds"] is not None:
            bits.append(f"duration={round(float(row['duration_seconds']), 1)}s")
        if row["total_tokens"] is not None:
            bits.append(f"tokens={row['total_tokens']}")
            bits.append(f"prompt={row['prompt_tokens'] or 0}")
            bits.append(f"completion={row['completion_tokens'] or 0}")
        if row["generated_words"]:
            bits.append(f"words={row['generated_words']}")
        if row["generated_by"]:
            bits.append(f"user={row['generated_by']}")
        if row["error"]:
            bits.append(f"error={row['error']}")
        result.append(" ".join(str(bit) for bit in bits))
    return result

def _user_action_dict(row: sqlite3.Row) -> dict:
    data = dict(row)
    try:
        data["metadata"] = json.loads(data.pop("metadata_json") or "{}")
    except Exception:
        data["metadata"] = {}
    return data

# Of other people, an administrator sees what concerns accounts, backups and the Community catalog. Whatever else they did with
# their own patterns, projects and stock is theirs: it stays written down, but is not shown. A new kind of action is not shown either.
_ABOUT_THE_SERVER = ("account_created", "account_changed", "account_email_changed", "account_deleted", "password_reset", "password_updated", "two_factor_reset",
                     "two_factor_enabled", "two_factor_disabled", "ownership_assigned", "account_registered", "account_admitted", "account_declined",
                     "policy_changed", "invitation_created", "invitation_withdrawn", "mail_changed", "recovery_address_confirmed", "recovery_address_removed")
_SHOWN_ACTIONS = (f"(user_id=? OR action IN ({','.join(repr(action) for action in _ABOUT_THE_SERVER)}) "
                  "OR action LIKE 'backup!_%' ESCAPE '!' OR action LIKE 'community!_%' ESCAPE '!')")

def _user_action_log_lines(limit: int, admin: dict) -> list[str]:
    conn = get_db()
    rows = conn.execute(
        f"""
        SELECT id, user_id, username, action, recipe_id, recipe_title, metadata_json, created_at
        FROM user_action_log
        WHERE {_SHOWN_ACTIONS}
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (admin["id"], limit)
    ).fetchall()
    conn.close()
    result = []
    for row in reversed(rows):
        bits = [
            f"{row['created_at']} USER_ACTION",
            f"action={row['action']}",
            f"user={row['username'] or row['user_id'] or 'unknown'}",
        ]
        if row["recipe_title"] or row["recipe_id"]:
            bits.append(f"recipe={row['recipe_title'] or row['recipe_id']}")
        result.append(" ".join(str(bit) for bit in bits))
    return result

def get_user_actions(
    limit: int = 200,
    action: str = "",
    user: str = "",
    admin: dict = Depends(require_admin),
):
    limit = max(10, min(limit, 1000))
    query = f"""
        SELECT id, user_id, username, action, recipe_id, recipe_title, metadata_json, created_at
        FROM user_action_log
        WHERE {_SHOWN_ACTIONS}
    """
    params: list = [admin["id"]]
    if action:
        query += " AND action=?"
        params.append(action)
    if user:
        like = f"%{user.strip()}%"
        query += " AND (username LIKE ? OR user_id LIKE ?)"
        params.extend([like, like])
    query += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    conn = get_db()
    rows = conn.execute(query, tuple(params)).fetchall()
    conn.close()
    return {"items": [_user_action_dict(row) for row in rows], "count": len(rows)}

def get_logs(request: Request, lines: int = 200, source: str = "all", admin: dict = Depends(require_admin)):
    """Return the last N lines from the configured persistent log directory, as log_view.py shows them.
    source: 'all' | 'uvicorn' | 'supervisord' | 'auth' | 'ai' | 'user_actions'
    """
    lines = max(10, min(lines, 1000))

    log_files = {
        "uvicorn":     LOG_DIR / "uvicorn.log",
        "supervisord": LOG_DIR / "supervisord.log",
        "auth":        LOG_DIR / "auth.log",
    }

    sources = [*log_files.keys(), "ai", "user_actions"] if source == "all" else [source]
    collected = []

    for src in sources:
        if src == "ai":
            for line in _ai_log_lines(lines, admin):
                collected.append(f"[ai] {line}")
            continue
        if src == "user_actions":
            for line in _user_action_log_lines(lines, admin):
                collected.append(f"[user_actions] {line}")
            continue
        path = log_files.get(src)
        if not path or not path.exists():
            collected.append(f"[{src}] No log file yet. Check where this service saves its logs.")
            continue
        try:
            collected += [f"[{src}] {line}" for line in log_view.read(path, request.app.routes)]
        except OSError as e:
            collected.append(f"[{src}] could not read log: {e.strerror}")

    result = collected[-lines:] if len(collected) > lines else collected
    return {"lines": result}

# ── Admin: AI text recognition settings ─────────────────────────────────────

def get_ai_settings(admin: dict = Depends(require_admin)):
    conn = get_db()
    settings = _ai_settings(conn)
    conn.close()
    return settings


def save_ai_settings(data: dict, admin: dict = Depends(require_admin)):
    if "ai_provider" in data and data["ai_provider"] not in {"openai_compatible", "chatgpt_subscription"}:
        raise HTTPException(status_code=400, detail="Unsupported AI provider")
    conn = get_db()
    existing = _ai_settings(conn, reveal_secret=True)
    if data.get("ai_provider", existing.get("ai_provider")) == "chatgpt_subscription":
        try:
            from app.ai.transcription import options
            options({**existing, **data})
        except ValueError as exc:
            conn.close()
            raise HTTPException(status_code=400, detail=str(exc)) from None
    for key in AI_SETTING_KEYS:
        if key not in data:
            continue
        value = str(data.get(key, ""))
        if key == "ai_api_key" and value == "••••••••":
            value = existing.get("ai_api_key", "")
        conn.execute(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value)
        )
    conn.commit()
    conn.close()
    return {"message": "AI settings saved"}


async def list_ai_models(data: dict = Body(default={}), admin: dict = Depends(require_admin)):
    conn = get_db()
    saved = _ai_settings(conn, reveal_secret=True)
    conn.close()
    cfg = {**saved, **{k: str(v) for k, v in data.items() if k in AI_SETTING_KEYS}}
    if cfg.get("ai_provider") == "chatgpt_subscription":
        try:
            result = await asyncio.to_thread(cg_connection.refresh_models)
            return {"models": [item["id"] for item in result["models"]]}
        except ChatGPTError as exc:
            raise HTTPException(status_code=400, detail=exc.code) from None
    if cfg.get("ai_api_key") == "••••••••":
        cfg["ai_api_key"] = saved.get("ai_api_key", "")
    base_url = cfg.get("ai_base_url", "").rstrip("/")
    if not base_url:
        raise HTTPException(status_code=400, detail="Base URL is required")
    headers = {}
    if cfg.get("ai_api_key"):
        headers["Authorization"] = f"Bearer {cfg['ai_api_key']}"
    timeout = int(_clamped_float(cfg.get("ai_timeout"), 60, 10, 300))
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.get(f"{base_url}/models", headers=headers)
            if res.status_code == 404 and base_url.endswith("/v1"):
                ollama_base = base_url[:-3].rstrip("/")
                res = await client.get(f"{ollama_base}/api/tags", headers=headers)
            res.raise_for_status()
            payload = res.json()
    except httpx.HTTPError as e:
        raise HTTPException(status_code=502, detail=f"Model fetch failed: {e}")

    models = []
    if isinstance(payload.get("data"), list):
        models = [m.get("id") for m in payload["data"] if isinstance(m, dict) and m.get("id")]
    elif isinstance(payload.get("models"), list):
        models = [m.get("name") or m.get("model") for m in payload["models"] if isinstance(m, dict)]
    models = sorted({m for m in models if m})
    return {"models": models}


async def test_ai_settings(data: dict = Body(default={}), admin: dict = Depends(require_admin)):
    conn = get_db()
    saved = _ai_settings(conn, reveal_secret=True)
    conn.close()
    cfg = {**saved, **{k: str(v) for k, v in data.items() if k in AI_SETTING_KEYS}}
    if cfg.get("ai_provider") == "chatgpt_subscription":
        current = cg_connection.status()
        if current.get("owner_id") != admin["id"]:
            raise HTTPException(status_code=403, detail="owner_required")
        try:
            model = cfg.get("ai_chatgpt_model", "").strip()
            if not model:
                raise HTTPException(status_code=400, detail="Select a ChatGPT model")
            cg_connection.unblock(admin["id"])
            result = await asyncio.to_thread(cg_connection.request, model, "Reply with OK.", connection_id=current["connection_id"], timeout=60)
            return {"message": "AI test succeeded", "response": result["text"]}
        except ChatGPTError as exc:
            raise HTTPException(status_code=400, detail=exc.code) from None
    if cfg.get("ai_api_key") == "••••••••":
        cfg["ai_api_key"] = saved.get("ai_api_key", "")
    base_url = cfg.get("ai_base_url", "").rstrip("/")
    model = cfg.get("ai_model", "").strip()
    if not base_url or not model:
        raise HTTPException(status_code=400, detail="Base URL and model are required")
    headers = {"Content-Type": "application/json"}
    if cfg.get("ai_api_key"):
        headers["Authorization"] = f"Bearer {cfg['ai_api_key']}"
    timeout = int(_clamped_float(cfg.get("ai_timeout"), 60, 10, 300))
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "Reply with OK."}],
                    "temperature": 0,
                    "max_tokens": 8,
                },
            )
            res.raise_for_status()
            payload = res.json()
            text = payload.get("choices", [{}])[0].get("message", {}).get("content", "")
    except httpx.HTTPError as e:
        raise HTTPException(status_code=502, detail=f"AI test failed: {e}")
    return {"message": "AI test succeeded", "response": text}

# ── Admin: recipe PDF settings ──────────────────────────────────────────────────

RECIPE_SETTING_KEYS = {"recipes_auto_convert_to_pdf"}


def get_recipe_settings(admin: dict = Depends(require_admin)):
    conn = get_db()
    rows = conn.execute("SELECT key, value FROM app_settings WHERE key LIKE 'recipes_%'").fetchall()
    conn.close()
    settings = {r["key"]: r["value"] for r in rows}
    settings.setdefault("recipes_auto_convert_to_pdf", "false")
    return settings


def save_recipe_settings(data: dict, admin: dict = Depends(require_admin)):
    conn = get_db()
    for key, value in data.items():
        if key not in RECIPE_SETTING_KEYS:
            continue
        conn.execute(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value))
        )
    conn.commit()
    conn.close()
    return {"message": "Recipe settings saved"}


# ── Admin: bulk image-to-PDF migration ──────────────────────────────────────────

def _get_pdf_migration_job(job_id: str) -> Optional[dict]:
    conn = get_db()
    row = conn.execute("SELECT * FROM recipe_pdf_migration_jobs WHERE id=?", (job_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def _latest_pdf_migration_job(conn, admin: dict) -> Optional[sqlite3.Row]:
    """The administrator's own: it names their patterns."""
    return conn.execute(
        "SELECT * FROM recipe_pdf_migration_jobs WHERE user_id=? ORDER BY started_at DESC LIMIT 1", (admin["id"],)
    ).fetchone()


def _run_pdf_migration_job(job_id: str, admin_user: dict) -> None:
    """Sequentially convert every image recipe of this administrator that doesn't
    already have an up-to-date generated PDF. Runs on a dedicated thread: convert_images_to_pdf
    is fully synchronous (Pillow + poppler subprocess work), and the whole job
    is inherently sequential anyway because IMAGE_PDF_CONVERSION_LOCK only
    allows one conversion at a time — a thread that just loops and calls the
    engine directly is simpler than juggling asyncio.to_thread per item."""
    from app.core.visibility import in_library

    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT id, title FROM recipes WHERE file_type='images' "
            f"AND {in_library('id')} ORDER BY created_date", (admin_user["id"],)
        ).fetchall()
        recipes = [(r["id"], r["title"]) for r in rows]
        conn.execute("UPDATE recipe_pdf_migration_jobs SET total=? WHERE id=?", (len(recipes), job_id))
        conn.commit()

        results = []
        converted = skipped_up_to_date = skipped_manual_pdf = failed = 0

        for recipe_id, title in recipes:
            cancel_row = conn.execute(
                "SELECT cancel_requested FROM recipe_pdf_migration_jobs WHERE id=?", (job_id,)
            ).fetchone()
            if cancel_row and cancel_row["cancel_requested"]:
                break

            conn.execute(
                "UPDATE recipe_pdf_migration_jobs SET current_recipe_id=?, current_recipe_title=? WHERE id=?",
                (recipe_id, title, job_id)
            )
            conn.commit()

            recipe_dir = DATA_DIR / recipe_id
            pdf_path = recipe_dir / "recipe.pdf"
            # Hold the lock across the check-and-convert so nothing else can
            # create/replace recipe.pdf between the check and the conversion.
            # convert_images_to_pdf re-acquires the same RLock from this same
            # thread, which is reentrant and therefore never self-blocks.
            with IMAGE_PDF_CONVERSION_LOCK:
                if pdf_path.is_file():
                    if _pdf_is_app_generated(recipe_dir):
                        skipped_up_to_date += 1
                    else:
                        skipped_manual_pdf += 1
                        results.append({"recipe_id": recipe_id, "title": title, "outcome": "manual_pdf", "detail": ""})
                else:
                    try:
                        convert_images_to_pdf(recipe_id, admin_user)
                        converted += 1
                    except HTTPException as exc:
                        failed += 1
                        results.append({"recipe_id": recipe_id, "title": title, "outcome": "failed", "detail": str(exc.detail)})
                    except Exception as exc:
                        failed += 1
                        results.append({"recipe_id": recipe_id, "title": title, "outcome": "failed", "detail": str(exc)})

            conn.execute(
                """UPDATE recipe_pdf_migration_jobs
                   SET processed=processed+1, converted=?, skipped_up_to_date=?, skipped_manual_pdf=?, failed=?, results_json=?
                   WHERE id=?""",
                (converted, skipped_up_to_date, skipped_manual_pdf, failed, json.dumps(results), job_id)
            )
            conn.commit()

        conn.execute(
            "UPDATE recipe_pdf_migration_jobs SET status='finished', current_recipe_id='', current_recipe_title='', finished_at=? WHERE id=?",
            (datetime.utcnow().isoformat(), job_id)
        )
        conn.commit()
    except Exception as exc:
        print(f"PDF migration job {job_id} crashed: {exc}")
        conn.execute(
            "UPDATE recipe_pdf_migration_jobs SET status='failed', finished_at=? WHERE id=?",
            (datetime.utcnow().isoformat(), job_id)
        )
        conn.commit()
    finally:
        conn.close()


def start_pdf_migration(admin: dict = Depends(require_admin)):
    conn = get_db()
    if conn.execute("SELECT 1 FROM recipe_pdf_migration_jobs WHERE status='running'").fetchone():   # also somebody else's: one at a time
        conn.close()
        raise HTTPException(status_code=409, detail="A PDF migration is already running")
    job_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO recipe_pdf_migration_jobs (id, status, started_by, user_id, started_at) VALUES (?, 'running', ?, ?, ?)",
        (job_id, admin.get("username", ""), admin["id"], datetime.utcnow().isoformat())
    )
    conn.commit()
    conn.close()
    threading.Thread(target=_run_pdf_migration_job, args=(job_id, admin), daemon=True).start()
    return {"job": _get_pdf_migration_job(job_id)}


def get_pdf_migration_status(admin: dict = Depends(require_admin)):
    conn = get_db()
    row = _latest_pdf_migration_job(conn, admin)
    conn.close()
    return {"job": dict(row) if row else None}


def cancel_pdf_migration(admin: dict = Depends(require_admin)):
    conn = get_db()
    row = _latest_pdf_migration_job(conn, admin)
    if not row or row["status"] != "running":
        conn.close()
        raise HTTPException(status_code=400, detail="No migration is currently running")
    conn.execute("UPDATE recipe_pdf_migration_jobs SET cancel_requested=1 WHERE id=?", (row["id"],))
    conn.commit()
    conn.close()
    return {"message": "Cancellation requested"}


# ── Admin: 2FA management ─────────────────────────────────────────────────────

def get_2fa_status(admin: dict = Depends(require_admin)):
    """Return 2FA status for every user."""
    conn = get_db()
    users = conn.execute(
        "SELECT id, username, totp_enabled FROM users ORDER BY created_date"
    ).fetchall()
    conn.close()
    return [{"id": u["id"], "username": u["username"], "totp_enabled": bool(u["totp_enabled"])} for u in users]


# ── User: 2FA setup ───────────────────────────────────────────────────────────


def create_announcement(data: dict, admin: dict = Depends(require_admin)):
    """Admin pushes a new update note / patch note to all users."""
    title = data.get("title", "").strip()
    body  = data.get("body",  "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="Title is required")
    ann_id = str(uuid.uuid4())
    now    = datetime.utcnow().isoformat()
    conn   = get_db()
    conn.execute(
        "INSERT INTO announcements (id, title, body, created_at, created_by) VALUES (?,?,?,?,?)",
        (ann_id, title, body, now, admin["username"])
    )
    conn.commit()
    mail_settings.announce(conn, title, body)
    conn.close()
    return {"id": ann_id, "title": title, "body": body, "created_at": now, "created_by": admin["username"]}


def list_announcements(admin: dict = Depends(require_admin)):
    """List all announcements, newest first."""
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM announcements ORDER BY created_at DESC LIMIT 50"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_pending_announcements(current_user: dict = Depends(get_current_user)):
    """Return announcements this user has not yet dismissed, newest first."""
    conn = get_db()
    rows = conn.execute(
        """SELECT a.* FROM announcements a
           WHERE a.id NOT IN (
               SELECT announcement_id FROM announcement_reads WHERE user_id = ?
           )
           ORDER BY a.created_at DESC""",
        (current_user["id"],)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def dismiss_announcement(ann_id: str, current_user: dict = Depends(get_current_user)):
    """Mark a single announcement as read for the current user."""
    conn = get_db()
    conn.execute(
        "INSERT OR IGNORE INTO announcement_reads (user_id, announcement_id, read_at) VALUES (?,?,?)",
        (current_user["id"], ann_id, datetime.utcnow().isoformat())
    )
    conn.commit()
    conn.close()
    return {"ok": True}


# ── Static file serving (replaces nginx) ─────────────────────────────────────
# Mount the compiled React build so FastAPI serves the frontend directly.
# This eliminates nginx entirely — one process, no permission issues.
# The SPA catch-all must be registered LAST so /api/ routes take priority.

# ── SPA middleware: serves React frontend without blocking /api/ routes ───────
# Problem: StaticFiles mounted at "/" intercepts ALL requests including /api/.
# Solution: custom middleware that only serves static files for non-API paths.
# Any path starting with /api/ or /data/ is passed through to FastAPI's router.


__all__ = [name for name in globals() if not name.startswith("__")]
