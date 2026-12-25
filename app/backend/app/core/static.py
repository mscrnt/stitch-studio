"""Static frontend and SPA fallback middleware."""
from app.core.foundation import *

_static_app = StaticFiles(directory=str(STATIC_DIR)) if STATIC_DIR.exists() else None

# Fetches made by a service worker follow the policy of its own script.
_CSP_WORKER = "default-src 'none'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'"


def _static_file(path, media_type=None) -> FileResponse:
    """Names under /assets contain a content hash; everything else is checked for a newer version."""
    name = path.relative_to(STATIC_DIR.resolve()).as_posix()
    response = FileResponse(str(path), media_type=media_type)
    _apply_security_headers(response, is_html="text/html" in (response.media_type or ""))
    response.headers["Cache-Control"] = (
        "public, max-age=31536000, immutable" if name.startswith("assets/") else "no-cache")
    if name == "sw.js":
        response.headers["Content-Security-Policy"] = _CSP_WORKER
    return response


async def _page(request: Request) -> Response:
    """index.html, with what a link to this address shows where it is pasted (ST-181, access/previews.py). Its own ETag,
    since the tags can change with the settings, so that an unchanged page is answered with 304."""
    from starlette.concurrency import run_in_threadpool
    from app.access import previews
    path = request.url.path
    body = await run_in_threadpool(lambda: previews.page((STATIC_DIR.resolve() / "index.html").read_bytes(), path))
    tag = '"page-' + hashlib.sha256(body).hexdigest()[:32] + '"'
    response = Response(status_code=304) if request.headers.get("if-none-match") == tag else Response(body, media_type="text/html")
    _apply_security_headers(response, is_html=True)
    response.headers["Cache-Control"] = "no-cache"
    response.headers["ETag"] = tag
    return response


async def spa_static_middleware(request: Request, call_next):
    path = request.url.path

    # A distinct file-like entry bypasses even older service workers' SPA
    # navigation fallback. A preview must never open an unaware cached app.
    if path=='/admin-preview.html':
        index=STATIC_DIR.resolve()/'index.html'
        if index.is_file():
            response=_static_file(index,'text/html')
            response.headers['Cache-Control']='no-store'
            return response

    # Always pass API and data requests to FastAPI's router
    if path.startswith("/api/") or path.startswith("/data/"):
        return await call_next(request)

    # ST-181: a link to one Community pattern; the app opens it (index.jsx). An id may hold dots and slashes.
    if path.startswith("/community/patterns/") and (STATIC_DIR / "index.html").is_file():
        return await _page(request)

    # Try to serve as a static file
    if _static_app is not None:
        static_path = path.lstrip("/") or "index.html"
        candidate = (STATIC_DIR / static_path).resolve()
        if not candidate.is_relative_to(STATIC_DIR.resolve()):
            return await call_next(request)
        # /index.html itself stays the exact file of the build: the offline worker keeps it only with its hash (worker.ts).
        # A page address, which is what a pasted link is, gets the preview (ST-181).
        if path != "/index.html" and candidate == (STATIC_DIR / "index.html").resolve() and candidate.is_file():
            return await _page(request)
        if candidate.is_file():
            return _static_file(candidate)

    # A missing file must not look like a page: an offline copy would keep the wrong answer.
    if path.startswith("/assets/") or "." in path.rsplit("/", 1)[-1]:
        return _apply_security_headers(Response("Not found", status_code=404, media_type="text/plain"))

    # SPA fallback: return index.html for all other paths (React Router handles routing)
    index = STATIC_DIR.resolve() / "index.html"
    if index.exists():
        return await _page(request)

    return await call_next(request)

__all__ = [name for name in globals() if not name.startswith("__")]
