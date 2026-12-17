"""Application and AI usage statistics endpoints."""
from app.core.foundation import *
from app.auth.service import get_current_user, require_admin, _verify_token_param
from app.core import features
from app.inventory.service import stock_summary
from app.projects.service import ENDED_STATUSES, OPEN_STATUSES

AI_STATS_RANGES = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "all": None,
}


def _normalise_ai_stats_range(value: str) -> str:
    value = (value or "all").lower()
    if value in ("7days", "7_day", "7-day"):
        value = "7d"
    if value in ("30days", "30_day", "30-day"):
        value = "30d"
    return value if value in AI_STATS_RANGES else "all"


def _ai_range_start(scope: str) -> str:
    delta = AI_STATS_RANGES.get(scope)
    return (datetime.utcnow() - delta).isoformat() if delta else ""


def _effective_ai_stats_start(conn, user: dict, scope: str) -> str:
    starts = [_ai_range_start(scope)]
    # Before version 8 a reset was for everybody.
    starts.extend(row["reset_at"] for row in conn.execute("SELECT reset_at FROM ai_stats_resets WHERE scope IN (?,?)", (scope, f"{user['id']}/{scope}")))
    return max((start for start in starts if start), default="")


# What this person asked for. Jobs from before they had a name count for whoever has the pattern.
_OWN_EVENTS = ("(job_id IN (SELECT id FROM ai_text_jobs WHERE requester_id=?) OR (recipe_id IN (SELECT recipe_id FROM pattern_owners WHERE user_id=?) "
               "AND job_id NOT IN (SELECT id FROM ai_text_jobs WHERE requester_id<>'')))")


def _ai_event_where(user: dict, start_at: str, success: Optional[int] = None) -> tuple[str, tuple]:
    clauses = [_OWN_EVENTS]
    params = [user["id"], user["id"]]
    if start_at:
        clauses.append("created_at >= ?")
        params.append(start_at)
    if success is not None:
        clauses.append(f"success={success}")
    return f" WHERE {' AND '.join(clauses)}", tuple(params)


def _ai_usage_stats(conn, user: dict, scope: str = "all") -> dict:
    scope = _normalise_ai_stats_range(scope)
    start_at = _effective_ai_stats_start(conn, user, scope)

    def scalar(sql: str, params: tuple = ()):
        return conn.execute(sql, params).fetchone()["value"]

    where, params = _ai_event_where(user, start_at)
    success_where, success_params = _ai_event_where(user, start_at, success=1)
    failed_where, failed_params = _ai_event_where(user, start_at, success=0)
    ai_total_jobs = scalar(f"SELECT COUNT(*) as value FROM ai_usage_events{where}", params)
    ai_finished_jobs = scalar(f"SELECT COUNT(*) as value FROM ai_usage_events{success_where}", success_params)
    ai_failed_jobs = scalar(f"SELECT COUNT(*) as value FROM ai_usage_events{failed_where}", failed_params)
    ai_prompt_tokens = scalar(f"SELECT COALESCE(SUM(prompt_tokens), 0) as value FROM ai_usage_events{where}", params)
    ai_completion_tokens = scalar(f"SELECT COALESCE(SUM(completion_tokens), 0) as value FROM ai_usage_events{where}", params)
    ai_total_tokens = scalar(f"SELECT COALESCE(SUM(total_tokens), 0) as value FROM ai_usage_events{where}", params)
    ai_generated_chars = scalar(f"SELECT COALESCE(SUM(generated_chars), 0) as value FROM ai_usage_events{success_where}", success_params)
    ai_generated_words = scalar(f"SELECT COALESCE(SUM(generated_words), 0) as value FROM ai_usage_events{success_where}", success_params)
    ai_pages_processed = scalar(f"SELECT COALESCE(SUM(pages_sent), 0) as value FROM ai_usage_events{where}", params)
    ai_avg_duration = scalar(f"SELECT COALESCE(AVG(duration_seconds), 0) as value FROM ai_usage_events{success_where}", success_params)
    ai_model_row = conn.execute(f"""
        SELECT provider, model, COUNT(*) as count
        FROM ai_usage_events
        {success_where}
        AND (provider!='' OR model!='')
        GROUP BY provider, model
        ORDER BY count DESC
        LIMIT 1
    """, success_params).fetchone()

    return {
        "range": scope,
        "effective_start_at": start_at,
        "total_jobs": ai_total_jobs,
        "finished_jobs": ai_finished_jobs,
        "failed_jobs": ai_failed_jobs,
        "cancelled_jobs": 0,
        "success_rate": round((ai_finished_jobs / ai_total_jobs) * 100) if ai_total_jobs else 0,
        "prompt_tokens": ai_prompt_tokens,
        "completion_tokens": ai_completion_tokens,
        "total_tokens": ai_total_tokens,
        "generated_chars": ai_generated_chars,
        "generated_words": ai_generated_words,
        "pages_processed": ai_pages_processed,
        "avg_duration_seconds": round(float(ai_avg_duration), 1),
        "top_provider": ai_model_row["provider"] if ai_model_row else "",
        "top_model": ai_model_row["model"] if ai_model_row else "",
    }


def get_stats(ai_range: str = "all", current_user: dict = Depends(get_current_user)):
    """Everything is counted for the person asking, and nothing of anybody else's."""
    conn = get_db()
    def scalar(sql: str, params: tuple = ()):
        return conn.execute(sql, params).fetchone()["value"]

    from app.core.visibility import in_library, in_stash
    from app.recipes import labels

    mine = (current_user["id"],)
    recipes = scalar(f"SELECT COUNT(*) as value FROM recipes WHERE {in_library('id')}", mine)
    yarns  = scalar(f"SELECT COUNT(*) as value FROM yarns y WHERE {in_stash('y')}", mine)
    projects = dict.fromkeys((*OPEN_STATUSES, *ENDED_STATUSES), 0)
    projects.update({row["status"]: row["value"] for row in conn.execute(
        "SELECT status, COUNT(*) AS value FROM project_sessions WHERE user_id=? GROUP BY status", mine)})
    total_projects = sum(projects.values())
    categories, tags = (len(labels.listed(conn, kind, current_user)) for kind in ("category", "tag"))
    items = scalar(f"SELECT COUNT(*) as value FROM inventory_items i WHERE {in_stash('i')} AND archived_at IS NULL", mine)
    recipes_with_categories = scalar(
        f"SELECT COUNT(DISTINCT recipe_id) as value FROM recipe_categories WHERE {in_library('recipe_id')}", mine
    )
    recipes_with_tags = scalar(
        f"SELECT COUNT(DISTINCT recipe_id) as value FROM recipe_tags WHERE {in_library('recipe_id')}", mine
    )
    yarn_colours = scalar(f"SELECT COUNT(*) as value FROM yarn_colours c JOIN yarns y ON y.id=c.yarn_id WHERE {in_stash('y')}", mine)
    inventory_yarn_items = scalar(
        f"SELECT COUNT(*) as value FROM inventory_items i WHERE {in_stash('i')} AND archived_at IS NULL AND type='yarn'", mine
    )
    inventory_tool_items = scalar(
        f"SELECT COUNT(*) as value FROM inventory_items i WHERE {in_stash('i')} AND archived_at IS NULL AND type<>'yarn'", mine
    )
    tool_category_rows = conn.execute(f"""
        SELECT COALESCE(NULLIF(category, ''), 'other') as category, COUNT(*) as count
        FROM inventory_items i
        WHERE {in_stash('i')} AND archived_at IS NULL AND type<>'yarn'
        GROUP BY COALESCE(NULLIF(category, ''), 'other')
    """, mine).fetchall()
    tool_categories = {row["category"]: row["count"] for row in tool_category_rows}
    inventory_summary = stock_summary(conn, current_user)
    ai = _ai_usage_stats(conn, current_user, ai_range) if features.ai_enabled() else None
    conn.close()
    return {
        "recipes": recipes,
        "yarns": yarns,
        "projects": projects,
        "open_projects": sum(projects[status] for status in OPEN_STATUSES),
        "active_projects": projects["active"],
        "finished_projects": projects["completed"],
        "categories": categories,
        "tags": tags,
        "inventory_items": items,
        "total_projects": total_projects,
        "recipes_with_categories": recipes_with_categories,
        "recipes_with_tags": recipes_with_tags,
        "uncategorized_recipes": max(0, recipes - recipes_with_categories),
        "untagged_recipes": max(0, recipes - recipes_with_tags),
        "completion_rate": round(projects["completed"] / total_projects * 100) if total_projects else 0,
        "category_coverage": round((recipes_with_categories / recipes) * 100) if recipes else 0,
        "tag_coverage": round((recipes_with_tags / recipes) * 100) if recipes else 0,
        "yarn_colours": yarn_colours,
        "inventory_yarn_items": inventory_yarn_items,
        "inventory_tool_items": inventory_tool_items,
        **inventory_summary,
        "tool_categories": {
            "needle": tool_categories.pop("needle", 0) + tool_categories.pop("hook", 0),
            "tool": tool_categories.pop("tool", 0),
            "notion": tool_categories.pop("notion", 0),
            "other": sum(tool_categories.values()),
        },
        "ai": ai,
    }



def reset_ai_stats(data: dict = Body(default={}), admin: dict = Depends(require_admin)):
    scope = _normalise_ai_stats_range(data.get("range", "all"))
    now = datetime.utcnow().isoformat()
    conn = get_db()
    conn.execute("""
        INSERT INTO ai_stats_resets (scope, reset_at, reset_by)
        VALUES (?, ?, ?)
        ON CONFLICT(scope) DO UPDATE SET reset_at=excluded.reset_at, reset_by=excluded.reset_by
    """, (f"{admin['id']}/{scope}", now, admin["username"]))
    conn.commit()
    ai = _ai_usage_stats(conn, admin, scope)
    conn.close()
    return {"message": "AI stats reset", "range": scope, "reset_at": now, "ai": ai}


# ── Admin: 2FA management ─────────────────────────────────────────────────────


__all__ = [name for name in globals() if not name.startswith("__")]
