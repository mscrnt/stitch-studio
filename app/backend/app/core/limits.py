"""How much one request may send. Stops before the rest is read, and before it is kept anywhere."""
import asyncio
import re

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.requests import Request

MB = 1024 * 1024
ANYBODY = 1 * MB      # from somebody who is not signed in
USUAL = 8 * MB        # a text of 1 MB can take six times that in JSON
ONE_PICTURE = 21 * MB
LIBRARY = 251 * MB    # 200 MB of pictures or a PDF of 50 MB, and the form around them
ARCHIVE = 64 * 1024 * MB
_LIBRARY = re.compile(r"/api/(?:recipes|recipes/check-duplicate|recipes/[^/]+/add-images|import/upload-group)")
_PICTURES = re.compile(r"/api/(?:yarns(?:/.+)?|inventory/pictures|projects/[^/]+/photos|admin/branding/icon|social/uploads|social/me/avatar)")
CHECK_ARCHIVE = "/api/admin/backups/validate"


class _TooLarge(Exception):
    pass


def allowed(method: str, path: str) -> int:
    if method == "POST" and path == CHECK_ARCHIVE:
        return ARCHIVE
    if _LIBRARY.fullmatch(path):
        return LIBRARY
    return ONE_PICTURE if _PICTURES.fullmatch(path) else USUAL


class LimitRequests:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        # "/recipes/%2e%2e/..." arrives here as "..", which no browser sends and no file here is called.
        if any(part in (".", "..") or "\0" in part for part in scope["path"].split("/")):
            return await JSONResponse({"detail": "Not found"}, status_code=404)(scope, receive, send)
        if scope["method"] in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)

        request, limit = Request(scope), allowed(scope["method"], scope["path"])
        length = request.headers.get("content-length")
        known = int(length) if length and length.isdecimal() else None   # none: it comes in pieces, or there is nothing
        if "transfer-encoding" in request.headers or (known or 0) > ANYBODY:
            # A form is read completely before the route asks who sent it, so that question comes first here.
            from app.auth.service import get_current_user
            try:
                await asyncio.to_thread(get_current_user, request)
            except HTTPException as exc:
                return await JSONResponse({"detail": exc.detail}, status_code=exc.status_code)(scope, receive, send)
        refusal = JSONResponse({"detail": f"This is too large to send (at most {limit // MB} MB)", "code": "request_too_large"},
                               status_code=413, headers={"Connection": "close"})
        if (known or 0) > limit:
            return await refusal(scope, receive, send)

        received, exceeded, answered = 0, False, False

        async def counted():
            nonlocal received, exceeded
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                exceeded = True
                raise _TooLarge
            return message

        async def answer(message):
            nonlocal answered
            if exceeded and not answered:   # whatever the app made of the interruption
                return
            answered = True
            await send(message)

        try:
            await self.app(scope, counted, answer)
        except _TooLarge:
            pass
        if exceeded and not answered:
            await refusal(scope, receive, send)
