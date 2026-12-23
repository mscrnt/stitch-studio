"""Recipe persistence, taxonomy, project state, and annotations."""
from app.core.foundation import *
from app.auth.service import get_current_user, require_admin, _verify_token_param
from app.recipes.files import IMAGE_PDF_CONVERSION_LOCK, _discover_pdf_pages, _pdf_is_app_generated, _source_image_names
import math
from typing import Annotated

MAX_VIEWER_PROGRESS_INTEGER = 9_007_199_254_740_991
MAX_VIEWER_PROGRESS_REVISION = MAX_VIEWER_PROGRESS_INTEGER - 1_000_000

def _slugify(title: str) -> str:
    """Convert a recipe title to a safe folder name.
    'My Cozy Socks Pattern!' -> 'my-cozy-socks-pattern'
    """
    slug = title.lower().strip()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-+", "-", slug).strip("-")
    return slug or "recipe"


def _new_recipe_dir(title: str):
    """Return (recipe_id, recipe_dir) for a folder name that a person can read.
    It always ends in something random. A number would tell that somebody else has a pattern of this name.
    """
    recipe_id = f"{_slugify(title)[:80]}-{secrets.token_hex(5)}"
    return recipe_id, DATA_DIR / recipe_id


def _prune_orphan_categories(conn):
    """Legacy no-op.

    Categories are now user-managed taxonomy items and must stay available even
    when no recipe currently uses them.
    """
    return


def _save_cats_tags(conn, recipe_id: str, categories: str, tags: str):
    from app.recipes import labels

    labels.attach(conn, recipe_id, categories, tags)


def _project_owner_filter(current_user: Optional[dict], alias: str = "ps") -> tuple[str, list]:
    """Projects and their ratings belong to one person. Nobody else sees them, administrators included; without a person there are none."""
    return f" AND {alias}.user_id=?", [current_user["id"] if current_user else ""]


# What a pattern shows when somebody has several projects on it: the one that needs them most.
_STATUS_ORDER = ("active", "paused", "planned", "completed", "abandoned", "frogged")
_OPEN_STATUSES = _STATUS_ORDER[:3]
# The names that the library filter understands. "started" and "finished" are the ones from before.
_STATUS_FILTERS = {**{status: (status,) for status in _STATUS_ORDER}, "open": _OPEN_STATUSES, "started": ("active",), "finished": ("completed",)}


def _apply_project_status(recipe: dict, sessions: list[dict]) -> None:
    """sessions: one person's own projects on this pattern, oldest first."""
    def newest(statuses):
        for status in statuses:
            found = next((s for s in reversed(sessions) if s["status"] == status), None)
            if found:
                return found
        return None

    shown, open_one, done = newest(_STATUS_ORDER), newest(_OPEN_STATUSES), newest(("completed",))
    recipe["project_status"] = shown["status"] if shown else "none"
    for prefix, stamp, project in (("active", "started_at", open_one), ("finished", "finished_at", done)):
        recipe[f"{prefix}_session_id"] = project["id"] if project else None
        recipe[f"{prefix}_{'started_at' if prefix == 'active' else 'at'}"] = project[stamp] if project else None


def _get_recipe_full(recipe_id: str, conn, current_user: Optional[dict] = None) -> Optional[dict]:
    row = conn.execute("SELECT * FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    if not row:
        return None
    recipe = dict(row)
    recipe["categories"] = [r["name"] for r in conn.execute(
        "SELECT c.name FROM categories c JOIN recipe_categories rc ON c.id=rc.category_id WHERE rc.recipe_id=?",
        (recipe_id,)
    ).fetchall()]
    recipe["tags"] = [r["name"] for r in conn.execute(
        "SELECT t.name FROM tags t JOIN recipe_tags rt ON t.id=rt.tag_id WHERE rt.recipe_id=?",
        (recipe_id,)
    ).fetchall()]
    recipe_dir = DATA_DIR / recipe_id
    if recipe["file_type"] == "images":
        recipe["images"] = _source_image_names(recipe_dir, recipe.get("image_order", ""))
    else:
        recipe["images"] = []
    recipe["has_images"] = bool(recipe["images"])
    recipe["has_pdf"] = (recipe_dir / "recipe.pdf").is_file()
    recipe["pdf_generated"] = _pdf_is_app_generated(recipe_dir)
    from app.community import adoption
    from app.recipes import details, texts

    del recipe["deleted_at"]
    recipe["community"] = adoption.provenance(conn, recipe_id)
    from app.sharing import copies

    recipe["shared_copy"] = copies.provenance(conn, recipe_id)
    from app.projects import revisions
    from app.publishing import remixes, rights

    if recipe["shared_copy"]:
        recipe["shared_copy"]["earlier"] = rights.readable(recipe["shared_copy"]["earlier"])

    recipe["remix"] = remixes.provenance(conn, recipe_id) if revisions.publishing(conn) else None
    recipe["details"] = details.read(conn, recipe_id)
    recipe["text_state"] = texts.state(conn, recipe_id)
    recipe["favorite"] = bool(current_user and conn.execute(
        "SELECT 1 FROM pattern_favorites WHERE recipe_id=? AND user_id=?", (recipe_id, current_user["id"])).fetchone())
    pdf = conn.execute("SELECT pdf_sha256 FROM pattern_search WHERE recipe_id=?", (recipe_id,)).fetchone()
    recipe["missing_fonts"] = texts.missing_fonts(conn, pdf["pdf_sha256"]) if pdf else []
    recipe["preferred_source"] = "pdf" if recipe["has_pdf"] else ("images" if recipe["has_images"] else recipe["file_type"])
    owner_sql, owner_params = _project_owner_filter(current_user, "ps")
    sessions = conn.execute(
        """SELECT ps.id, ps.user_id, ps.username, ps.started_at, ps.finished_at, y.id AS yarn_id, yc.id AS yarn_colour_id,
                  ps.name, ps.status,
                  y.name as yarn_name, yc.name as yarn_colour
           FROM project_sessions ps
           LEFT JOIN yarns y        ON ps.yarn_id=y.id AND y.owner_id=ps.user_id   -- not a yarn from when they were shared
           LEFT JOIN yarn_colours yc ON ps.yarn_colour_id=yc.id AND yc.yarn_id=y.id
           WHERE ps.recipe_id=?""" + owner_sql + " ORDER BY ps.started_at ASC",
        (recipe_id, *owner_params)
    ).fetchall()
    session_list = []
    for s in sessions:
        sd = dict(s)
        sd["feedback"] = [dict(f) for f in conn.execute(
            "SELECT id, user_id, username, rating_recipe, rating_difficulty, rating_result, notes, created_date FROM project_feedback WHERE session_id=? AND user_id=?",
            (sd["id"], sd["user_id"])
        ).fetchall()]
        session_list.append(sd)
    recipe["sessions"] = session_list
    feedback_owner_sql, feedback_owner_params = _project_owner_filter(current_user, "project_feedback")
    all_fb = conn.execute(
        "SELECT rating_recipe, rating_difficulty, rating_result FROM project_feedback WHERE recipe_id=?" + feedback_owner_sql,
        (recipe_id, *feedback_owner_params)
    ).fetchall()
    if all_fb:
        total = sum(f["rating_recipe"] + f["rating_difficulty"] + f["rating_result"] for f in all_fb)
        recipe["avg_score"]      = round(total / (len(all_fb) * 3), 1)
        recipe["feedback_count"] = len(all_fb)
    else:
        recipe["avg_score"]      = None
        recipe["feedback_count"] = 0
    _apply_project_status(recipe, recipe["sessions"])
    if current_user:
        from app.conversion import stored as conversion
        if run := conversion.latest(conn, recipe_id, current_user['id']):
            recipe['native_import'] = conversion.view(run)
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pattern_authoring_requests'").fetchone():
            authored=conn.execute('SELECT id,run_id FROM pattern_authoring_requests WHERE recipe_id=? AND owner_id=?', (recipe_id,current_user['id'])).fetchone()
            recipe['authored_by_me'] = bool(authored)
            recipe['authoring_id'] = authored['id'] if authored and (not run or authored['run_id']==run['id']) else None
    return recipe



def _bump_recipe_thumbnail(conn, recipe_id: str) -> Optional[int]:
    recipe_dir = DATA_DIR / recipe_id
    thumb = _generate_thumbnail(recipe_dir, "images")
    if not thumb:
        return None
    conn.execute(
        "UPDATE recipes SET thumbnail_path=?, thumbnail_version=thumbnail_version+1 WHERE id=?",
        (thumb, recipe_id)
    )
    row = conn.execute("SELECT thumbnail_version FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    return row["thumbnail_version"] if row else None


def _clamped_float(value, default: float, minimum: float, maximum: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(maximum, parsed))


def _source_fingerprint(recipe_id: str, conn) -> str:
    with IMAGE_PDF_CONVERSION_LOCK:
        recipe = _get_recipe_full(recipe_id, conn)
        if not recipe:
            raise HTTPException(status_code=404, detail="Recipe not found")
        recipe_dir = DATA_DIR / recipe_id
        paths = (
            [recipe_dir / name for name in recipe["images"]]
            if recipe["file_type"] == "images"
            else _discover_pdf_pages(recipe_dir)
        )
        parts = []
        for path in paths:
            if path.exists():
                stat = path.stat()
                relative_name = path.relative_to(recipe_dir).as_posix()
                parts.append(f"{relative_name}:{stat.st_size}:{int(stat.st_mtime)}")
        return hashlib.sha256("|".join(parts).encode()).hexdigest()


def _text_version_dict(row: Optional[sqlite3.Row], current_fingerprint: str = "") -> dict:
    if not row:
        return {
            "exists": False,
            "content_markdown": "",
            "status": "empty",
            "is_outdated": False,
            "generation_audit": None,
        }
    data = dict(row)
    data["exists"] = bool(data.get("content_markdown"))
    data["is_outdated"] = bool(current_fingerprint and data.get("source_fingerprint") and data.get("source_fingerprint") != current_fingerprint)
    data["generation_audit"] = None
    return data


def _audit_dict(row: Optional[sqlite3.Row]) -> Optional[dict]:
    if not row:
        return None
    data = dict(row)
    for key in ("steps_json", "warnings_json"):
        try:
            data[key.replace("_json", "")] = json.loads(data.get(key) or "[]")
        except json.JSONDecodeError:
            data[key.replace("_json", "")] = []
        data.pop(key, None)
    for key in (
        "pages_processed", "ocr_chars", "ocr_words", "output_chars", "output_words",
        "provider_prompt_tokens", "provider_completion_tokens", "provider_total_tokens",
        "estimated_input_tokens", "estimated_image_tokens",
    ):
        if data.get(key) is not None:
            data[key] = int(data[key] or 0)
    if data.get("duration_seconds") is not None:
        data["duration_seconds"] = round(float(data["duration_seconds"]), 1)
    return data



def _get_recipes_summary(
    conn,
    ids: list[str],
    current_user: Optional[dict] = None,
    statuses: tuple = (),
    search: str = "",
) -> list[dict]:
    """Fetch lightweight recipe summaries for the grid view.

    Instead of making 5+ queries per recipe (the old N+1 pattern), this
    fetches categories, tags and project-status for ALL recipes in 3 bulk
    queries and joins the data in Python.  For a library of 200 recipes that
    drops ~1000 DB round-trips down to ~3.
    """
    if not ids:
        return []

    placeholders = ",".join("?" * len(ids))

    # 1. Base recipe rows
    rows = conn.execute(
        f"SELECT id,title,description,file_type,thumbnail_path,thumbnail_version,created_date FROM recipes WHERE id IN ({placeholders})",
        ids
    ).fetchall()
    by_id = {r["id"]: dict(r) for r in rows}
    for d in by_id.values():
        d["categories"] = []
        d["tags"] = []
        _apply_project_status(d, [])
        d["avg_score"] = None
        d["feedback_count"] = 0

    # 2. Categories for all recipes in one query
    for row in conn.execute(
        f"""SELECT rc.recipe_id, c.name
            FROM recipe_categories rc
            JOIN categories c ON c.id = rc.category_id
            WHERE rc.recipe_id IN ({placeholders})""",
        ids
    ).fetchall():
        if row["recipe_id"] in by_id:
            by_id[row["recipe_id"]]["categories"].append(row["name"])

    # 3. Tags for all recipes in one query
    for row in conn.execute(
        f"""SELECT rt.recipe_id, t.name
            FROM recipe_tags rt
            JOIN tags t ON t.id = rt.tag_id
            WHERE rt.recipe_id IN ({placeholders})""",
        ids
    ).fetchall():
        if row["recipe_id"] in by_id:
            by_id[row["recipe_id"]]["tags"].append(row["name"])

    # 4. The status of the person's own projects. A filtered list shows the status it was filtered by.
    owner_sql, owner_params = _project_owner_filter(current_user, "ps")
    session_rows = conn.execute(
        f"""SELECT ps.recipe_id, ps.id, ps.user_id, ps.username, ps.started_at, ps.finished_at, ps.status
            FROM project_sessions ps
            WHERE ps.recipe_id IN ({placeholders}){owner_sql}
            ORDER BY ps.started_at ASC""",
        (*ids, *owner_params)
    ).fetchall()
    sessions_by_recipe: dict[str, list[dict]] = {}
    for row in session_rows:
        sessions_by_recipe.setdefault(row["recipe_id"], []).append(dict(row))
    for rid, sessions in sessions_by_recipe.items():
        if rid in by_id:
            _apply_project_status(by_id[rid], [s for s in sessions if not statuses or s["status"] in statuses])

    # 5. Feedback averages in one query
    feedback_owner_sql, feedback_owner_params = _project_owner_filter(current_user, "project_feedback")
    for row in conn.execute(
        f"""SELECT recipe_id,
                   ROUND(AVG((rating_recipe + rating_difficulty + rating_result) / 3.0), 1) as avg_score,
                   COUNT(*) as feedback_count
            FROM project_feedback
            WHERE recipe_id IN ({placeholders}){feedback_owner_sql}
            GROUP BY recipe_id""",
        (*ids, *feedback_owner_params)
    ).fetchall():
        rid = row["recipe_id"]
        if rid in by_id:
            by_id[rid]["avg_score"]      = row["avg_score"]
            by_id[rid]["feedback_count"] = row["feedback_count"]

    from app.recipes import search as index, texts

    favorites = {row[0] for row in conn.execute(
        "SELECT recipe_id FROM pattern_favorites WHERE user_id=?", (current_user["id"] if current_user else "",))}
    for rid, item in by_id.items():
        item["favorite"] = rid in favorites
        item["text_state"] = texts.state(conn, rid)
        if search:
            item["found_in_text"] = index.excerpt(conn, rid, search)

    # Return in the original order
    return [by_id[i] for i in ids if i in by_id]


_RECIPES_PER_PAGE = 60   # default page size for the recipe grid

def list_recipes(
    search:   Optional[str] = None,
    category: Optional[str] = None,
    tags:     Optional[str] = None,
    status:   Optional[str] = None,
    favorites: bool = False,
    folder: Optional[str] = None,
    sort:     str = "default",
    page:     int = 1,
    per_page: int = _RECIPES_PER_PAGE,
    current_user: dict = Depends(get_current_user)
):
    from app.core.visibility import in_library

    # Clamp per_page to a safe range so one request can't load the whole DB
    per_page = max(1, min(per_page, 200))
    page     = max(1, page)

    conn = get_db()

    allowed_sorts = {
        "default",
        "title_asc",
        "title_desc",
        "created_desc",
        "created_asc",
        "last_completed_desc",
        "rating_desc",
    }
    if sort not in allowed_sorts:
        sort = "default"
    mine = current_user["id"]
    statuses = _STATUS_FILTERS.get(status or "", ())

    # Build the filtered ID list with a single query
    id_query = """
        SELECT DISTINCT
            r.id,
            r.title,
            r.created_date,
            CASE WHEN active_ps.recipe_id IS NOT NULL THEN 1 ELSE 0 END AS has_active,
            CASE WHEN any_ps.recipe_id IS NOT NULL THEN 1 ELSE 0 END AS has_sessions,
            completed_ps.last_completed_at,
            rating.avg_score
        FROM recipes r
        LEFT JOIN recipe_categories rc ON r.id=rc.recipe_id
        LEFT JOIN categories c         ON rc.category_id=c.id
        LEFT JOIN recipe_tags rt       ON r.id=rt.recipe_id
        LEFT JOIN tags t               ON rt.tag_id=t.id
        LEFT JOIN (
            SELECT DISTINCT recipe_id FROM project_sessions WHERE finished_at IS NULL AND user_id=?
        ) active_ps ON active_ps.recipe_id = r.id
        LEFT JOIN (
            SELECT DISTINCT recipe_id FROM project_sessions WHERE user_id=?
        ) any_ps ON any_ps.recipe_id = r.id
        LEFT JOIN (
            SELECT recipe_id, MAX(finished_at) AS last_completed_at
            FROM project_sessions
            WHERE status='completed' AND user_id=?
            GROUP BY recipe_id
        ) completed_ps ON completed_ps.recipe_id = r.id
        LEFT JOIN (
            SELECT recipe_id, AVG((rating_recipe + rating_difficulty + rating_result) / 3.0) AS avg_score
            FROM project_feedback
            WHERE user_id=?
            GROUP BY recipe_id
        ) rating ON rating.recipe_id = r.id
        LEFT JOIN pattern_search s ON s.recipe_id = r.id
    """ + f" WHERE {in_library('r.id')}"
    params = [mine] * 5
    if folder:
        from app.recipes.folders import _folder
        if folder == '@unfiled':
            id_query += ' AND NOT EXISTS (SELECT 1 FROM pattern_folder_members fm WHERE fm.recipe_id=r.id)'
        else:
            _folder(conn, current_user, folder)
            id_query += ' AND EXISTS (SELECT 1 FROM pattern_folder_members fm WHERE fm.recipe_id=r.id AND fm.folder_id=?)'
            params.append(folder)
    if search:
        from app.recipes.search import condition

        words_sql, words = condition(search)
        id_query += words_sql
        params.extend(words)
    if favorites:
        id_query += " AND r.id IN (SELECT recipe_id FROM pattern_favorites WHERE user_id=?)"
        params.append(current_user["id"])
    if category:
        id_query += " AND c.name=?"; params.append(category)
    if tags:
        tl = [t.strip() for t in tags.split(",") if t.strip()]
        id_query += f" AND t.name IN ({','.join('?'*len(tl))})"; params.extend(tl)

    if statuses:
        id_query += f" AND r.id IN (SELECT recipe_id FROM project_sessions WHERE user_id=? AND status IN ({','.join('?' * len(statuses))}))"
        params.extend([mine, *statuses])

    sort_sql = {
        "default": """
            ORDER BY
                CASE WHEN has_active = 1 THEN 0
                     WHEN has_sessions = 1 THEN 1
                     ELSE 2 END,
                r.created_date DESC,
                LOWER(r.title) ASC
        """,
        "title_asc": "ORDER BY LOWER(r.title) ASC, r.created_date DESC",
        "title_desc": "ORDER BY LOWER(r.title) DESC, r.created_date DESC",
        "created_desc": "ORDER BY r.created_date DESC, LOWER(r.title) ASC",
        "created_asc": "ORDER BY r.created_date ASC, LOWER(r.title) ASC",
        "last_completed_desc": """
            ORDER BY
                CASE WHEN completed_ps.last_completed_at IS NULL THEN 1 ELSE 0 END,
                completed_ps.last_completed_at DESC,
                LOWER(r.title) ASC
        """,
        "rating_desc": """
            ORDER BY
                CASE WHEN rating.avg_score IS NULL THEN 1 ELSE 0 END,
                rating.avg_score DESC,
                LOWER(r.title) ASC
        """,
    }
    id_query += sort_sql[sort]

    all_ids = [row["id"] for row in conn.execute(id_query, params).fetchall()]
    total   = len(all_ids)

    # Paginate — slice the ID list, then bulk-fetch only those recipes
    offset   = (page - 1) * per_page
    page_ids = all_ids[offset : offset + per_page]

    result = _get_recipes_summary(conn, page_ids, current_user, statuses, search or "")
    conn.close()

    return {
        "recipes":  result,
        "total":    total,
        "page":     page,
        "per_page": per_page,
        "pages":    max(1, (total + per_page - 1) // per_page),
    }


def get_recipe(recipe_id: str, current_user: dict = Depends(get_current_user)):
    conn   = get_db()
    recipe = _get_recipe_full(recipe_id, conn, current_user)
    conn.close()
    if not recipe:
        raise HTTPException(status_code=404, detail="Recipe not found")
    return recipe


def _viewer_progress_dict(row) -> dict:
    if not row:
        return {"exists": False}
    return {
        "exists": True,
        "recipeId": row["recipe_id"],
        "viewMode": row["view_mode"],
        "sourceMode": row["source_mode"],
        "imageIndex": row["image_index"],
        "zoom": row["zoom"],
        "scrollY": row["scroll_y"],
        "pdfScrollY": row["pdf_scroll_y"],
        "textScrollY": row["text_scroll_y"],
        "mobileImagesVisible": bool(row["mobile_images_visible"]),
        "revision": row["revision"],
        "updatedAt": row["updated_at"],
    }


def get_recipe_viewer_progress(recipe_id: str, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    if not conn.execute("SELECT id FROM recipes WHERE id=?", (recipe_id,)).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Recipe not found")
    row = conn.execute(
        "SELECT * FROM recipe_viewer_progress WHERE recipe_id=? AND user_id=?",
        (recipe_id, current_user["id"])
    ).fetchone()
    conn.close()
    return _viewer_progress_dict(row)


def _bounded_viewer_integer(value, default: int = 0, allow_fraction: bool = False) -> int:
    try:
        if allow_fraction and not isinstance(value, int):
            numeric = float(value or 0)
            if not math.isfinite(numeric):
                return default
            parsed = int(numeric)
        else:
            parsed = int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(0, min(MAX_VIEWER_PROGRESS_INTEGER, parsed))


def _bounded_viewer_zoom(value) -> float:
    try:
        parsed = float(value or 1)
    except (TypeError, ValueError, OverflowError):
        return 1
    if not math.isfinite(parsed):
        return 1
    return max(0.5, min(4, parsed))


def save_recipe_viewer_progress(recipe_id: str, data: dict = Body(default={}), current_user: dict = Depends(get_current_user)):
    view_mode = str(data.get("viewMode") or data.get("view_mode") or "original")
    if view_mode not in {"original", "text", "review", "charts"}:
        view_mode = "original"
    source_mode = str(data.get("sourceMode") or data.get("source_mode") or "")
    if source_mode not in {"", "pdf", "images"}:
        source_mode = ""
    image_index = _bounded_viewer_integer(data.get("imageIndex", data.get("image_index", 0)))
    zoom = _bounded_viewer_zoom(data.get("zoom", 1))
    scroll_y = _bounded_viewer_integer(
        data.get("scrollY", data.get("scroll_y", 0)), allow_fraction=True
    )
    pdf_scroll_y = _bounded_viewer_integer(
        data.get("pdfScrollY", data.get("pdf_scroll_y", 0)), allow_fraction=True
    )
    text_scroll_y = _bounded_viewer_integer(
        data.get("textScrollY", data.get("text_scroll_y", 0)), allow_fraction=True
    )
    mobile_images_visible = 1 if data.get("mobileImagesVisible", data.get("mobile_images_visible", False)) else 0
    revision = _bounded_viewer_integer(data.get("revision", 0))
    if revision >= MAX_VIEWER_PROGRESS_REVISION:
        revision = min(int(time.time() * 1000), MAX_VIEWER_PROGRESS_REVISION - 1)
    now = datetime.utcnow().isoformat()
    conn = get_db()
    # However the request ends, give the connection back: an open write left behind locks the library for every writer.
    try:
        if not conn.execute("SELECT id FROM recipes WHERE id=?", (recipe_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Recipe not found")
        current = conn.execute(
            "SELECT revision FROM recipe_viewer_progress WHERE recipe_id=? AND user_id=?",
            (recipe_id, current_user["id"]),
        ).fetchone()
        if current and int(current["revision"] or 0) >= MAX_VIEWER_PROGRESS_REVISION:
            conn.execute(
                "UPDATE recipe_viewer_progress SET revision=0 WHERE recipe_id=? AND user_id=?",
                (recipe_id, current_user["id"]),
            )
        try:
            conn.execute(
                """
            INSERT INTO recipe_viewer_progress
                (recipe_id,user_id,view_mode,source_mode,image_index,zoom,scroll_y,pdf_scroll_y,text_scroll_y,mobile_images_visible,revision,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(recipe_id,user_id) DO UPDATE SET
                view_mode=excluded.view_mode,
                source_mode=excluded.source_mode,
                image_index=excluded.image_index,
                zoom=excluded.zoom,
                scroll_y=excluded.scroll_y,
                pdf_scroll_y=excluded.pdf_scroll_y,
                text_scroll_y=excluded.text_scroll_y,
                mobile_images_visible=excluded.mobile_images_visible,
                revision=excluded.revision,
                updated_at=excluded.updated_at
            WHERE excluded.revision > recipe_viewer_progress.revision
            """,
                (recipe_id, current_user["id"], view_mode, source_mode, image_index, zoom, scroll_y, pdf_scroll_y, text_scroll_y, mobile_images_visible, revision, now)
            )
        except sqlite3.IntegrityError:
            # The pattern was deleted after the check above: there is no place left to keep.
            raise HTTPException(status_code=404, detail="Recipe not found")
        conn.commit()
        row = conn.execute(
            "SELECT * FROM recipe_viewer_progress WHERE recipe_id=? AND user_id=?",
            (recipe_id, current_user["id"])
        ).fetchone()
    finally:
        if conn.in_transaction:
            conn.rollback()
        conn.close()
    return _viewer_progress_dict(row)


def _knitting_tools_dict(row) -> dict:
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


def get_recipe_knitting_tools(recipe_id: str, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    if not conn.execute("SELECT id FROM recipes WHERE id=?", (recipe_id,)).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Recipe not found")
    row = conn.execute(
        "SELECT data_json, updated_at FROM recipe_knitting_tools WHERE recipe_id=? AND user_id=?",
        (recipe_id, current_user["id"])
    ).fetchone()
    conn.close()
    return _knitting_tools_dict(row)


def save_recipe_knitting_tools(recipe_id: str, data: dict = Body(default={}), current_user: dict = Depends(get_current_user)):
    payload = data.get("data") if isinstance(data, dict) and isinstance(data.get("data"), dict) else data
    if not isinstance(payload, dict):
        payload = {}
    payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(payload_json.encode("utf-8")) > 200_000:
        raise HTTPException(status_code=413, detail="Tool data is too large")
    now = datetime.utcnow().isoformat()
    conn = get_db()
    if not conn.execute("SELECT id FROM recipes WHERE id=?", (recipe_id,)).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Recipe not found")
    conn.execute(
        """
        INSERT INTO recipe_knitting_tools (recipe_id,user_id,data_json,updated_at)
        VALUES (?,?,?,?)
        ON CONFLICT(recipe_id,user_id) DO UPDATE SET
            data_json=excluded.data_json,
            updated_at=excluded.updated_at
        """,
        (recipe_id, current_user["id"], payload_json, now)
    )
    conn.commit()
    row = conn.execute(
        "SELECT data_json, updated_at FROM recipe_knitting_tools WHERE recipe_id=? AND user_id=?",
        (recipe_id, current_user["id"])
    ).fetchone()
    conn.close()
    return _knitting_tools_dict(row)


def _reindex(conn, recipe_ids: list[str]) -> None:
    from app.recipes import search

    for recipe_id in recipe_ids:
        search.update(conn, recipe_id)


def bulk_update_recipes(data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Add tags and/or categories to multiple recipes (additive — never removes existing ones).
    If one of them cannot be changed, none is."""
    from app.core.visibility import require_confirmed
    from app.projects.service import database, fail

    ids, tags, categories = (data.get(key) or [] for key in ("ids", "tags", "categories"))
    if not all(isinstance(items, list) and all(isinstance(item, str) for item in items) for items in (ids, tags, categories)):
        fail(400, "invalid_request", "ids, tags and categories must be lists of text")
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise HTTPException(status_code=400, detail="No recipe IDs provided")
    with database(write=True) as conn:
        require_confirmed(conn, ids, current_user)
        for recipe_id in ids:
            # _save_cats_tags uses INSERT OR IGNORE so existing links are preserved
            _save_cats_tags(conn, recipe_id, ",".join(categories), ",".join(tags))
        _reindex(conn, ids)
        _log_user_action(conn, current_user, "recipes_labelled", metadata={"patterns": len(ids), "tags": len(tags), "categories": len(categories)})
    return {"status": "ok", "updated": len(ids)}


async def update_recipe(
    recipe_id:   str,
    title:       str = Form(...),
    description: str = Form(""),
    categories:  str = Form(""),
    tags:        str = Form(""),
    details:     Annotated[Optional[str], Form()] = None,
    current_user: dict = Depends(get_current_user)
):
    """details is a JSON object; without it they stay as they are."""
    from app.projects.revisions import fail
    from app.recipes import details as pattern_details

    stated = None
    if details is not None:
        try:
            stated = pattern_details.check(json.loads(details))
        except (ValueError, RecursionError):
            fail(400, "invalid_details", "details must be a JSON object")
    conn = get_db()
    if not conn.execute("SELECT id FROM recipes WHERE id=?", (recipe_id,)).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Recipe not found")
    conn.execute("UPDATE recipes SET title=?, description=? WHERE id=?", (title, description, recipe_id))
    conn.execute("DELETE FROM recipe_categories WHERE recipe_id=?", (recipe_id,))
    conn.execute("DELETE FROM recipe_tags       WHERE recipe_id=?", (recipe_id,))
    _save_cats_tags(conn, recipe_id, categories, tags)
    if stated is not None:
        pattern_details.save(conn, recipe_id, stated)
    _reindex(conn, [recipe_id])
    _prune_orphan_categories(conn)
    conn.commit()
    recipe = _get_recipe_full(recipe_id, conn, current_user)
    conn.close()
    return recipe


def _project_use(conn, recipe_id: str, user: dict) -> dict:
    """How many of the person's own projects keep this pattern from being deleted."""
    ids = [row[0] for row in conn.execute("SELECT id FROM project_sessions WHERE recipe_id=? AND user_id=? ORDER BY id", (recipe_id, user["id"]))]
    # ST-160: the person's projects that only had it added keep their saved copy, so they hold nothing up; the count is
    # only for saying so. Only this person's projects: links are always to one's own pattern from one's own project.
    attached = conn.execute("SELECT COUNT(*) FROM project_patterns l JOIN project_sessions p ON p.id=l.project_id "
                            "WHERE l.recipe_id=? AND p.user_id=?", (recipe_id, user["id"])).fetchone()[0]
    return {"own": len(ids), "project_ids": ids, "attached": attached}


def get_project_use(recipe_id: str, current_user: dict = Depends(get_current_user)):
    from app.core.database import database
    from app.core.visibility import require_confirmed

    with database() as conn:
        require_confirmed(conn, [recipe_id], current_user)
        return _project_use(conn, recipe_id, current_user)


def delete_recipe(recipe_id: str, data: dict | None = Body(None), current_user: dict = Depends(get_current_user)):
    from app.projects import revisions
    from app.projects import photos, service as projects
    chosen = None
    keep_projects = False
    if data is not None:
        projects._fields(data, {'project_ids', 'keep_projects'})
        keep_projects = data.get('keep_projects') is True
        if keep_projects:
            if set(data) != {'keep_projects'}:
                revisions.fail(400, 'invalid_request', 'Choose whether to keep or delete the projects')
        else:
            chosen = data.get('project_ids')
            if not isinstance(chosen, list) or any(not isinstance(item, str) for item in chosen) or len(set(chosen)) != len(chosen):
                revisions.fail(400, 'invalid_request', 'Choose the projects to delete with this pattern')

    with revisions.SOURCE_LOCK:
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")   # no project may start between the check and the delete
            found = conn.execute("SELECT r.title FROM recipes r JOIN pattern_owners o ON o.recipe_id=r.id WHERE r.id=? AND o.user_id=?", (recipe_id, current_user['id'])).fetchone()
            if not found:
                raise HTTPException(status_code=404, detail="Recipe not found")
            use = _project_use(conn, recipe_id, current_user)
            if chosen is not None and sorted(chosen) != use['project_ids']:
                revisions.fail(409, 'pattern_in_use', 'The projects have changed. Please choose again.', projects=use)
            if use["own"] and chosen is None and not keep_projects:
                revisions.fail(409, "pattern_in_use", "This pattern still has projects. Delete those projects first.", projects=use)
            stored = []
            if chosen:
                owned = conn.execute('SELECT id, recipe_id FROM project_sessions WHERE recipe_id=? AND user_id=?', (recipe_id, current_user['id'])).fetchall()
                stored += photos.hashes_of(conn, chosen) + projects.delete_rows(conn, owned)
                for project_id in chosen:
                    _log_user_action(conn, current_user, 'project_session_deleted', recipe_id=recipe_id, recipe_title=found['title'], metadata={'session_id': project_id})
            stored += revisions.delete_pattern(conn, recipe_id, current_user["id"])
            _log_user_action(conn, current_user, "recipe_deleted", recipe_id=recipe_id, recipe_title=found["title"])
            _prune_orphan_categories(conn)
            conn.commit()
            revisions.discard_unused(conn, stored)
        finally:
            conn.close()
        recipe_dir = DATA_DIR / recipe_id
        if recipe_dir.exists():
            shutil.rmtree(recipe_dir)
    return {"message": "Recipe deleted"}


def _list_labels(kind: str, user: dict, everything: bool, details: bool):
    from app.core.database import database
    from app.recipes import labels

    with database() as conn:
        found = labels.listed(conn, kind, user, assigned_only=not everything)
    return found if details else [item["name"] for item in found]


def _add_label(kind: str, data: dict, user: dict):
    """Body: name. Nobody else hears of it."""
    from app.core.database import database
    from app.recipes import labels

    name = str(data.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name required")
    with database(write=True) as conn:
        labels.add(conn, kind, name, user["id"])
    return {"message": f"{kind.title()} '{name}' added"}


def _delete_label(kind: str, name: str, user: dict):
    from app.core.database import database
    from app.recipes import labels

    with database(write=True) as conn:
        changed, usage = labels.delete(conn, kind, name, user)
        _reindex(conn, changed)
        _log_user_action(conn, user, f"{kind}_deleted", metadata={"patterns": usage})
    return {"message": f"{kind.title()} '{name}' deleted", "usage_count": usage}


def list_categories(all: bool = False, details: bool = False, current_user: dict = Depends(get_current_user)):
    return _list_labels("category", current_user, all, details)


def add_category(data: dict, current_user: dict = Depends(get_current_user)):
    return _add_label("category", data, current_user)


def delete_category(name: str, current_user: dict = Depends(get_current_user)):
    return _delete_label("category", name, current_user)


def list_tags(all: bool = False, details: bool = False, current_user: dict = Depends(get_current_user)):
    return _list_labels("tag", current_user, all, details)


def add_tag(data: dict, current_user: dict = Depends(get_current_user)):
    return _add_label("tag", data, current_user)


def delete_tag(name: str, current_user: dict = Depends(get_current_user)):
    return _delete_label("tag", name, current_user)


# ── File serving ──────────────────────────────────────────────────────────────


def _get_editable_project_session(conn, recipe_id: str, session_id: str, current_user: dict):
    query = """
        SELECT ps.id, ps.recipe_id, ps.user_id, ps.username, ps.started_at, ps.finished_at,
               ps.yarn_id, ps.yarn_colour_id, r.title
        FROM project_sessions ps
        JOIN recipes r ON r.id=ps.recipe_id
        WHERE ps.id=? AND ps.recipe_id=? AND ps.user_id=?
    """
    row = conn.execute(query, (session_id, recipe_id, current_user["id"])).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Session not found")
    return row


def _clean_project_time(value, field_name: str) -> str:
    value = str(value or "").strip()
    if not value:
        raise HTTPException(status_code=400, detail=f"{field_name} is required")
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid {field_name}")
    return value


def start_project(recipe_id: str, body: dict = Body(default={}), current_user: dict = Depends(get_current_user)):
    """Compatibility route for POST /api/projects: starts a project on the current pattern."""
    from app.projects.service import start

    if body.get("inventory_item_id") or body.get("skeins_used"):
        raise HTTPException(status_code=400, detail="Starting a project does not change stock. Update the inventory instead.")
    start(current_user, recipe_id, yarn_id=body.get("yarn_id") or None, yarn_colour_id=body.get("yarn_colour_id") or None)
    conn = get_db()
    recipe = _get_recipe_full(recipe_id, conn, current_user)
    conn.close()
    return recipe


def _complete_session(conn, session_id: str) -> None:
    now = datetime.utcnow().isoformat()
    conn.execute("UPDATE project_sessions SET status='completed', finished_at=?, updated_at=?, version=version+1 WHERE id=?",
                 (now, now, session_id))


def _delete_sessions(conn, recipe_id: str, session_ids: list) -> list:
    """Returns the hashes of their photos, for discard_unused() after the commit. Hold SOURCE_LOCK."""
    from app.projects import photos, service

    stored = photos.hashes_of(conn, session_ids)
    return stored + service.delete_rows(conn, [{"id": session_id, "recipe_id": recipe_id} for session_id in session_ids])


def finish_project(recipe_id: str, data: dict = Body(default={}), current_user: dict = Depends(get_current_user)):
    conn   = get_db()
    session_id = (data or {}).get("session_id")
    active_sql = ("SELECT ps.id, r.title FROM project_sessions ps JOIN recipes r ON r.id=ps.recipe_id "
                  "WHERE ps.recipe_id=? AND ps.user_id=? AND ps.finished_at IS NULL")
    active_params = [recipe_id, current_user["id"]]
    if session_id:
        active_sql += " AND ps.id=?"
        active_params.append(session_id)
    # Without an id: the one being worked on before one that is planned or paused.
    active_sql += " ORDER BY ps.status='active' DESC, ps.started_at DESC LIMIT 1"
    active = conn.execute(active_sql, tuple(active_params)).fetchone()
    if not active:
        conn.close()
        raise HTTPException(status_code=400, detail="No active session")
    _complete_session(conn, active["id"])
    _log_user_action(
        conn,
        current_user,
        "project_finished",
        recipe_id=recipe_id,
        recipe_title=active["title"],
        metadata={"session_id": active["id"]},
    )
    conn.commit()
    recipe = _get_recipe_full(recipe_id, conn, current_user)
    conn.close()
    return recipe


def save_feedback(recipe_id: str, data: dict, current_user: dict = Depends(get_current_user)):
    session_id = data.get("session_id")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id required")
    r_recipe = int(data.get("rating_recipe", 0))
    r_diff   = int(data.get("rating_difficulty", 0))
    r_result = int(data.get("rating_result", 0))
    for r in (r_recipe, r_diff, r_result):
        if not (1 <= r <= 6):
            raise HTTPException(status_code=400, detail="Ratings must be 1–6")
    conn = get_db()
    sess = conn.execute(
        "SELECT ps.id, ps.finished_at, r.title FROM project_sessions ps JOIN recipes r ON r.id=ps.recipe_id WHERE ps.id=? AND ps.recipe_id=? AND ps.user_id=?",
        (session_id, recipe_id, current_user["id"])
    ).fetchone()
    if not sess:
        conn.close()
        raise HTTPException(status_code=404, detail="Session not found")
    now = datetime.utcnow().isoformat()
    if data.get("finish_session") and not sess["finished_at"]:
        _complete_session(conn, session_id)
        _log_user_action(
            conn,
            current_user,
            "project_finished",
            recipe_id=recipe_id,
            recipe_title=sess["title"],
            metadata={"session_id": session_id, "source": "feedback"},
        )
    existing = conn.execute(
        "SELECT id FROM project_feedback WHERE session_id=? AND user_id=?", (session_id, current_user["id"])
    ).fetchone()
    if existing:
        conn.execute(
            "UPDATE project_feedback SET rating_recipe=?, rating_difficulty=?, rating_result=?, notes=?, username=? WHERE id=?",
            (r_recipe, r_diff, r_result, data.get("notes", "").strip(), current_user["username"], existing["id"])
        )
    else:
        conn.execute(
            "INSERT INTO project_feedback (id,recipe_id,user_id,session_id,username,rating_recipe,rating_difficulty,rating_result,notes,created_date) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), recipe_id, current_user["id"], session_id,
             current_user["username"], r_recipe, r_diff, r_result, data.get("notes", "").strip(), now)
        )
    conn.commit()
    recipe = _get_recipe_full(recipe_id, conn, current_user)
    conn.close()
    return recipe


def get_session_feedback(recipe_id: str, session_id: str, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    if not conn.execute("SELECT id FROM project_sessions WHERE id=? AND recipe_id=? AND user_id=?",
                        (session_id, recipe_id, current_user["id"])).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Session not found")
    rows = conn.execute(
        "SELECT id, user_id, username, rating_recipe, rating_difficulty, rating_result, notes, created_date FROM project_feedback WHERE session_id=? AND recipe_id=? AND user_id=?",
        (session_id, recipe_id, current_user["id"])
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_project_session(recipe_id: str, session_id: str, data: dict = Body(default={}), current_user: dict = Depends(get_current_user)):
    from app.core import visibility

    conn = get_db()
    try:
        sess = _get_editable_project_session(conn, recipe_id, session_id, current_user)
        started_at = _clean_project_time(data.get("started_at", sess["started_at"]), "started_at")
        yarn_id = data.get("yarn_id") or None
        yarn_colour_id = data.get("yarn_colour_id") or None
        if yarn_colour_id and not yarn_id:
            raise HTTPException(status_code=400, detail="yarn_id required when yarn_colour_id is set")
        if yarn_id and not visibility.yarn(conn, current_user, yarn_id):
            raise HTTPException(status_code=400, detail="Yarn not found")
        if yarn_colour_id and not visibility.yarn_colour(conn, current_user, yarn_id, yarn_colour_id):
            raise HTTPException(status_code=400, detail="Yarn colour not found")
        if not yarn_id and sess["yarn_id"] and not visibility.yarn(conn, current_user, sess["yarn_id"]):
            yarn_id, yarn_colour_id = sess["yarn_id"], sess["yarn_colour_id"]   # nobody was shown that it has one, so nobody took it away
        conn.execute(
            "UPDATE project_sessions SET started_at=?, yarn_id=?, yarn_colour_id=?, updated_at=?, version=version+1 WHERE id=?",
            (started_at, yarn_id, yarn_colour_id, datetime.utcnow().isoformat(), session_id),
        )
        _log_user_action(
            conn,
            current_user,
            "project_session_updated",
            recipe_id=recipe_id,
            recipe_title=sess["title"],
            metadata={"session_id": session_id},
        )
        conn.commit()
        recipe = _get_recipe_full(recipe_id, conn, current_user)
    finally:
        conn.close()
    return recipe


def reopen_project_session(recipe_id: str, session_id: str, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    try:
        sess = _get_editable_project_session(conn, recipe_id, session_id, current_user)
        conn.execute(
            "UPDATE project_sessions SET status='active', finished_at=NULL, updated_at=?, version=version+1 WHERE id=?",
            (datetime.utcnow().isoformat(), session_id),
        )
        _log_user_action(
            conn,
            current_user,
            "project_session_reopened",
            recipe_id=recipe_id,
            recipe_title=sess["title"],
            metadata={"session_id": session_id},
        )
        conn.commit()
        recipe = _get_recipe_full(recipe_id, conn, current_user)
    finally:
        conn.close()
    return recipe


def delete_project_session(recipe_id: str, session_id: str, current_user: dict = Depends(get_current_user)):
    from app.projects import revisions

    with revisions.SOURCE_LOCK:
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            sess = _get_editable_project_session(conn, recipe_id, session_id, current_user)
            stored = _delete_sessions(conn, recipe_id, [session_id])
            _log_user_action(
                conn,
                current_user,
                "project_session_deleted",
                recipe_id=recipe_id,
                recipe_title=sess["title"],
                metadata={"session_id": session_id},
            )
            conn.commit()
            revisions.discard_unused(conn, stored)
            recipe = _get_recipe_full(recipe_id, conn, current_user)
        finally:
            conn.close()
    return recipe


def clear_sessions(recipe_id: str, current_user: dict = Depends(get_current_user)):
    """Delete the person's own projects on this pattern. Other people's are neither touched nor mentioned."""
    from app.core.database import database
    from app.projects import revisions

    with revisions.SOURCE_LOCK:
        stored = []
        with database(write=True) as conn:
            found = conn.execute("SELECT title FROM recipes WHERE id=?", (recipe_id,)).fetchone()
            if not found:
                raise HTTPException(status_code=404, detail="Recipe not found")
            mine = [row["id"] for row in conn.execute(
                "SELECT id FROM project_sessions WHERE recipe_id=? AND user_id=?", (recipe_id, current_user["id"])).fetchall()]
            if mine:
                stored = _delete_sessions(conn, recipe_id, mine)
                _log_user_action(conn, current_user, "project_sessions_cleared", recipe_id=recipe_id,
                                 recipe_title=found["title"], metadata={"projects": len(mine)})
            answer = _get_recipe_full(recipe_id, conn, current_user)
        with database() as conn:
            revisions.discard_unused(conn, stored)
    return answer


# ── Annotations ───────────────────────────────────────────────────────────────

def get_annotations(recipe_id: str, page_key: str, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    row  = conn.execute(
        "SELECT data FROM annotations WHERE recipe_id=? AND page_key=? AND user_id=?",
        (recipe_id, page_key, current_user["id"])
    ).fetchone()
    conn.close()
    return {"strokes": json.loads(row["data"]) if row else []}


def save_annotations(recipe_id: str, page_key: str, data: dict, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    conn.execute(
        "INSERT INTO annotations (recipe_id,page_key,user_id,data,updated) VALUES (?,?,?,?,?) "
        "ON CONFLICT(recipe_id,page_key,user_id) DO UPDATE SET data=excluded.data, updated=excluded.updated",
        (recipe_id, page_key, current_user["id"], json.dumps(data.get("strokes", [])), datetime.utcnow().isoformat())
    )
    conn.commit()
    conn.close()
    return {"ok": True}


def clear_annotations(recipe_id: str, page_key: str, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    conn.execute(
        "DELETE FROM annotations WHERE recipe_id=? AND page_key=? AND user_id=?",
        (recipe_id, page_key, current_user["id"])
    )
    conn.commit()
    conn.close()
    return {"ok": True}

__all__ = [name for name in globals() if not name.startswith("__")]
