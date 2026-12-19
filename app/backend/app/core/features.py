"""Deployment-level feature switches. Optional modules are off unless enabled."""
import os

_TRUE = {"1", "true", "yes", "on"}
_AI_PATHS = ("/api/admin/ai", "/text-version/generate", "/text-version/jobs", "/charts/extract")


def ai_enabled() -> bool:
    """AI text recognition needs both this switch and the in-app admin setting."""
    return os.environ.get("STITCH_AI_ENABLED", "").strip().lower() in _TRUE


def is_ai_path(path: str) -> bool:
    """Routes that configure or call an AI provider; not served while AI is off."""
    preview=path.startswith('/api/recipes/') and path.endswith('/import-ai/preview') and path.count('/')==5
    return path.startswith((_AI_PATHS[0], '/api/import-ai/', '/api/admin/import-ai/')) or preview or path.endswith(_AI_PATHS[1:])
