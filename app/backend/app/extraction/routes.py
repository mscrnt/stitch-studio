"""Routes of private source-text extraction. The id in an address is `extraction_id`, which no older route uses."""
from fastapi import APIRouter

from app.extraction import service
from app.ocr import settings as ocr_settings

router = APIRouter()
router.add_api_route('/api/admin/ocr', ocr_settings.status, methods=['GET'])

router.add_api_route("/api/recipes/{recipe_id}/extraction-sources", service.sources, methods=["GET"])
router.add_api_route("/api/recipes/{recipe_id}/extractions", service.listed, methods=["GET"])
router.add_api_route("/api/recipes/{recipe_id}/extractions", service.create, methods=["POST"])
router.add_api_route("/api/extractions/{extraction_id}", service.one, methods=["GET"])
router.add_api_route("/api/extractions/{extraction_id}/cancel", service.cancel, methods=["POST"])
router.add_api_route("/api/extractions/{extraction_id}/delete", service.delete, methods=["POST"])
router.add_api_route("/api/extractions/{extraction_id}/pages", service.pages, methods=["GET"])
router.add_api_route("/api/extractions/{extraction_id}/pages/{number}/picture", service.picture, methods=["GET"])
router.add_api_route("/api/extractions/{extraction_id}/text", service.text, methods=["GET"])
router.add_api_route("/api/extractions/{extraction_id}/manifest", service.download, methods=["GET"])
