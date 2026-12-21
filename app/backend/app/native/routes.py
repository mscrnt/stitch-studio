"""Routes of written-pattern drafts. The id in an address is `native_draft_id`, which no older route uses."""
from fastapi import APIRouter

from app.native import service,source_routes,guide

router = APIRouter()

router.add_api_route("/api/recipes/{recipe_id}/native-drafts", service.listed, methods=["GET"])
router.add_api_route("/api/recipes/{recipe_id}/native-drafts", service.create, methods=["POST"])
router.add_api_route("/api/recipes/{recipe_id}/revisions/{revision_id}/native", service.revision_native, methods=["GET"])
router.add_api_route("/api/projects/{project_id}/native", service.project_native, methods=["GET"])
router.add_api_route("/api/native-drafts/{native_draft_id}", service.one, methods=["GET"])
router.add_api_route("/api/native-drafts/{native_draft_id}/versions", service.versions, methods=["GET"])
router.add_api_route("/api/native-drafts/{native_draft_id}/document", service.read_document, methods=["GET"])
router.add_api_route("/api/native-drafts/{native_draft_id}/guide", guide.one, methods=["GET"])
router.add_api_route("/api/native-drafts/{native_draft_id}/guide", guide.save, methods=["PUT"])
router.add_api_route("/api/native-drafts/{native_draft_id}/guide/roles", guide.roles, methods=["GET"])
router.add_api_route("/api/native-drafts/{native_draft_id}/download", service.download, methods=["GET"])
router.add_api_route("/api/native-drafts/{native_draft_id}/pages/{number}/picture", service.picture, methods=["GET"])
router.add_api_route("/api/native-drafts/{native_draft_id}/figures/pages/{number}/picture", service.figure_picture, methods=["GET"])
router.add_api_route("/api/native-drafts/{native_draft_id}/source-readings", source_routes.preview, methods=["POST"])
router.add_api_route("/api/native-drafts/{native_draft_id}/save", service.save, methods=["POST"])
router.add_api_route("/api/native-drafts/{native_draft_id}/approve", service.approve, methods=["POST"])
router.add_api_route("/api/native-drafts/{native_draft_id}/cancel", service.cancel, methods=["POST"])
router.add_api_route("/api/native-drafts/{native_draft_id}/delete", service.delete, methods=["POST"])
