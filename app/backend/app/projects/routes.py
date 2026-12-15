"""Routes for project instances and pattern revisions."""
from fastapi import APIRouter

from app.projects import service

router = APIRouter()

router.add_api_route("/api/projects", service.list_projects, methods=["GET"])
router.add_api_route("/api/projects", service.create_project, methods=["POST"])
router.add_api_route("/api/projects/{project_id}", service.get_project, methods=["GET"])
router.add_api_route("/api/projects/{project_id}", service.update_project, methods=["PUT"])
router.add_api_route("/api/projects/{project_id}/assets/{asset_id}", service.get_project_asset, methods=["GET"])
router.add_api_route("/api/projects/{project_id}/render-pages", service.render_project_pages, methods=["POST"])
router.add_api_route("/api/projects/{project_id}/earlier-progress", service.adopt_earlier_progress, methods=["POST"])
router.add_api_route("/api/projects/{project_id}/counter-events", service.add_counter_event, methods=["POST"])
router.add_api_route("/api/projects/{project_id}/counters", service.add_counter, methods=["POST"])
router.add_api_route("/api/projects/{project_id}/counters/{key}", service.remove_counter, methods=["DELETE"])
router.add_api_route("/api/projects/{project_id}/notes", service.save_notes, methods=["PUT"])
router.add_api_route("/api/projects/{project_id}/position", service.save_position, methods=["PUT"])
router.add_api_route("/api/recipes/{recipe_id}/revisions", service.list_revisions, methods=["GET"])
router.add_api_route("/api/recipes/{recipe_id}/revisions", service.capture_revision, methods=["POST"])
