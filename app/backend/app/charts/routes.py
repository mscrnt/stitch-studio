"""Routes of charts. The id in an address is `chart_draft_id`, which no older route uses."""
from fastapi import APIRouter

from app.charts import service

router = APIRouter()

router.add_api_route("/api/recipes/{recipe_id}/revisions/{revision_id}/chart-sources", service.sources, methods=["GET"])
router.add_api_route("/api/recipes/{recipe_id}/revisions/{revision_id}/chart-sources/{asset_id}/page", service.page_picture, methods=["GET"])
router.add_api_route("/api/recipes/{recipe_id}/revisions/{revision_id}/charts", service.revision_charts, methods=["GET"])
router.add_api_route("/api/recipes/{recipe_id}/revisions/{revision_id}/charts/{position}", service.revision_chart, methods=["GET"])
router.add_api_route("/api/recipes/{recipe_id}/revisions/{revision_id}/charts/{position}/preview", service.revision_chart_preview, methods=["GET"])
router.add_api_route("/api/recipes/{recipe_id}/revisions/{revision_id}/charts/{position}/download", service.revision_chart_download, methods=["GET"])
router.add_api_route("/api/recipes/{recipe_id}/chart-drafts", service.listed, methods=["GET"])
router.add_api_route("/api/recipes/{recipe_id}/chart-drafts", service.create, methods=["POST"])
router.add_api_route("/api/chart-drafts/{chart_draft_id}", service.one, methods=["GET"])
router.add_api_route("/api/chart-drafts/{chart_draft_id}/versions", service.versions, methods=["GET"])
router.add_api_route("/api/chart-drafts/{chart_draft_id}/document", service.read_document, methods=["GET"])
router.add_api_route("/api/chart-drafts/{chart_draft_id}/preview", service.preview, methods=["GET"])
router.add_api_route("/api/chart-drafts/{chart_draft_id}/page", service.draft_page, methods=["GET"])
router.add_api_route("/api/chart-drafts/{chart_draft_id}/download", service.download, methods=["GET"])
router.add_api_route("/api/chart-drafts/{chart_draft_id}/save", service.save, methods=["POST"])
router.add_api_route("/api/chart-drafts/{chart_draft_id}/reselect", service.reselect, methods=["POST"])
router.add_api_route("/api/chart-drafts/{chart_draft_id}/approve", service.approve, methods=["POST"])
router.add_api_route("/api/chart-drafts/{chart_draft_id}/cancel", service.cancel, methods=["POST"])
router.add_api_route("/api/chart-drafts/{chart_draft_id}/delete", service.delete, methods=["POST"])
