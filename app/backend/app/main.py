"""FastAPI application assembly for Stitch Studio."""

from fastapi import Depends, FastAPI

from app.service_registry import wire_services
from app.access.routes import router as access_router
from app.admin.routes import router as admin_router
from app.ai.routes import router as ai_router
from app.ai.chatgpt_routes import router as chatgpt_router
from app.ai_import.routes import router as ai_import_router
from app.ai_import import accounting_store,worker as import_ai_worker
from app.auth.routes import router as auth_router
from app.catalog.routes import router as catalog_router
from app.ravelry.routes import router as ravelry_router
from app.community import catalog
from app.community.routes import router as community_router
from app.core.routes import router as core_router
from app.extraction.routes import router as extraction_router
from app.native.routes import router as native_router
from app.charts.routes import router as charts_router
from app.conversion.routes import router as conversion_router
from app.inventory.routes import router as inventory_router
from app.recipes.routes import router as recipes_router
from app.sharing.routes import router as sharing_router
from app.social.routes import router as social_router
from app.moderation.routes import router as moderation_router
from app.publishing.routes import router as publishing_router
from app.review.routes import router as review_router
from app.mail.routes import router as mail_router
from app.projects.routes import router as projects_router
from app.stats.routes import router as stats_router
from app.yarns.routes import router as yarns_router
from app import ownership
from app.core import config, features, foundation, identity, limits, runtime, security, static, visibility
from app.core.database import database
from app.ai import service as ai_service
from app.backups import service as backups
from app.catalog import service as product_catalog
from app.extraction import service as extraction
from app.native import service as native
from app.charts import service as charts
from app.conversion import service as conversion
from app.db import upgrade
from app.projects import revisions
from app.recipes import importing, search
from app.ravelry import library as ravelry_library
from app.social import media as social_media
from app.moderation import retention


wire_services()
upgrade.start(foundation.init_db)
runtime.apply_clock()
with database(write=True) as conn:
    accounting_store.interrupt(conn)
ownership.remind()
catalog.reconcile()
revisions.clear_staging()
social_media.expire()
retention.expire()
product_catalog.expire()
extraction.recover()
native.recover()
charts.recover()
conversion.recover()
importing.recover()
ravelry_library.recover()   # ST-169: downloads a stopped server left unfinished
search.fill()
backups.recover()
import_ai_worker.install()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Stitch Studio",
        version=identity.IDENTITY["version"],   # FastAPI would say 0.1.0
        # Disable the auto-generated docs endpoints in production.
        # They expose route names and models to anyone who can reach the server.
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    app.add_middleware(limits.LimitRequests)   # the innermost one: the others do not read what was sent
    app.middleware("http")(security.security_headers)
    app.add_middleware(runtime.ConfiguredCORS)
    app.middleware("http")(security.csrf_cookie_guard)

    app.include_router(auth_router)
    app.include_router(access_router)
    app.include_router(admin_router)
    app.include_router(mail_router)
    app.include_router(core_router)
    only_visible = [Depends(visibility.only_visible)]
    app.include_router(recipes_router, dependencies=only_visible)
    app.include_router(community_router)
    app.include_router(sharing_router)
    app.include_router(social_router)
    app.include_router(publishing_router)
    app.include_router(moderation_router)
    app.include_router(projects_router, dependencies=only_visible)
    app.include_router(ai_router, dependencies=only_visible)
    app.include_router(chatgpt_router, dependencies=only_visible)
    app.include_router(ai_import_router)
    app.include_router(review_router, dependencies=only_visible)
    app.include_router(extraction_router, dependencies=only_visible)
    app.include_router(native_router, dependencies=only_visible)
    app.include_router(charts_router, dependencies=only_visible)
    app.include_router(conversion_router, dependencies=only_visible)
    app.include_router(yarns_router)
    app.include_router(inventory_router)
    app.include_router(catalog_router)
    app.include_router(ravelry_router)
    app.include_router(stats_router)
    @app.middleware('http')
    async def optional_assistance(request, call_next):
        if features.is_ai_path(request.url.path) and not features.ai_enabled():
            if features.is_ai_setup_path(request.method, request.url.path):
                from app.auth.service import get_current_user
                from fastapi import HTTPException
                from starlette.concurrency import run_in_threadpool
                try:
                    user = await run_in_threadpool(get_current_user, request)
                except HTTPException:
                    user = None
                if user:
                    return await call_next(request)
            from starlette.responses import JSONResponse
            return JSONResponse({'detail': 'Not found'}, status_code=404, headers={'Cache-Control': 'no-store'})
        return await call_next(request)

    app.on_event("startup")(ai_service._resume_ai_queue_on_startup)
    app.on_event("startup")(search.start_reading)
    app.on_event("startup")(backups.start_clock)
    app.on_event("startup")(revisions.start_linking)   # ST-187
    from app.admin import preview
    app.middleware('http')(preview.guard)
    app.middleware("http")(static.spa_static_middleware)
    return app


app = create_app()
