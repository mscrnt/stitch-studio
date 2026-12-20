"""Optional assistance, as the operator chooses it in the app."""
_AI_PATHS = ("/api/admin/ai", "/text-version/generate", "/text-version/jobs", "/charts/extract")


def ai_enabled(conn=None) -> bool:
    """The operator can choose import assistance in Settings, Server settings."""
    from app.core.runtime import values
    return values(conn)['ai_enabled']


def is_ai_path(path: str) -> bool:
    """Routes that configure or call an AI provider; not served while AI is off."""
    preview=path.startswith('/api/recipes/') and path.endswith('/import-ai/preview') and path.count('/')==5
    return path.startswith((_AI_PATHS[0], '/api/import-ai/', '/api/admin/import-ai/')) or preview or path.endswith(_AI_PATHS[1:])
