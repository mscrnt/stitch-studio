"""Optional assistance, as the operator chooses it in the app."""
import re
_AI_PATHS = ("/api/admin/ai", "/text-version/generate", "/text-version/jobs", "/charts/extract")


def ai_enabled(conn=None) -> bool:
    """The operator can choose import assistance in Settings, Server settings."""
    from app.core.runtime import values
    return values(conn)['ai_enabled']


def is_ai_path(path: str) -> bool:
    """Routes that configure or call an AI provider; not served while AI is off."""
    preview=path.startswith('/api/recipes/') and path.endswith('/import-ai/preview') and path.count('/')==5
    return path.startswith((_AI_PATHS[0], '/api/import-ai/', '/api/admin/import-ai/')) or preview or path.endswith(_AI_PATHS[1:])


def is_ai_setup_path(method: str, path: str) -> bool:
    """Local configuration/ledger only. Provider execution never belongs here."""
    exact = {
        'GET': {'/api/import-ai/settings', '/api/import-ai/export', '/api/import-ai/usage', '/api/import-ai/usage/export', '/api/admin/import-ai/usage'},
        'PUT': {'/api/import-ai/limits', '/api/import-ai/local-policy', '/api/import-ai/default', '/api/import-ai/preferences'},
        'POST': {'/api/import-ai/connections'},
    }
    return path in exact.get(method, set()) or bool(
        method == 'PUT' and re.fullmatch(r'/api/import-ai/connections/[^/]+', path)
        or method == 'POST' and re.fullmatch(r'/api/import-ai/(?:connections/[^/]+/remove|usage/[^/]+/reconcile)', path))
