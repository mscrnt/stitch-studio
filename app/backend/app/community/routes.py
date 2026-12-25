"""Routes of the Community catalog. The ids of entries have a slash in them."""
from fastapi import APIRouter

from app.community import adoption, catalog

router = APIRouter()

router.add_api_route("/api/community", catalog.browse, methods=["GET"])
router.add_api_route("/api/community/page", catalog.browse_page, methods=["POST"])   # ST-167: a page at a time
router.add_api_route("/api/community/adoptions", adoption.add, methods=["POST"])
router.add_api_route("/api/community/entries/{entry_id:path}", catalog.preview, methods=["GET"])
router.add_api_route("/api/community/files/{position}/{entry_id:path}", catalog.file, methods=["GET"])
router.add_api_route("/api/community/covers/{entry_id:path}", catalog.cover, methods=["GET"])   # ST-179
router.add_api_route("/api/community/native/{entry_id:path}", catalog.native, methods=["GET"])
router.add_api_route('/api/community/charts/{chart_position}/{entry_id:path}', catalog.chart, methods=['GET'])
router.add_api_route('/api/community/chart-previews/{chart_position}/{entry_id:path}', catalog.chart_preview, methods=['GET'])
router.add_api_route("/api/admin/community", catalog.manage, methods=["GET"])
router.add_api_route("/api/admin/community", catalog.create, methods=["POST"])
router.add_api_route("/api/admin/community/entries/{entry_id:path}", catalog.manage_one, methods=["GET"])
router.add_api_route("/api/admin/community/entries/{entry_id:path}", catalog.edit, methods=["PUT"])
router.add_api_route("/api/admin/community/state/{entry_id:path}", catalog.set_state, methods=["PUT"])
