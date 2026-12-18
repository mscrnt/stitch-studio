"""Sharing. Every route here needs a signed-in person; nothing here is for guests."""
from fastapi import APIRouter

from app.sharing import copies, names, offers, received

router = APIRouter()

router.add_api_route("/api/sharing/me", names.mine, methods=["GET"])
router.add_api_route("/api/sharing/name", names.choose, methods=["PUT"])
router.add_api_route("/api/sharing/name", names.give_up, methods=["DELETE"])
router.add_api_route("/api/sharing/find", names.find, methods=["POST"])
router.add_api_route("/api/sharing/preview", offers.preview, methods=["POST"])
router.add_api_route("/api/shares", offers.mine, methods=["GET"])
router.add_api_route("/api/shares", offers.share, methods=["POST"])
router.add_api_route("/api/shares/{share_id}/end", offers.end, methods=["POST"])
router.add_api_route("/api/shares/{share_id}/replace", offers.replace, methods=["POST"])
router.add_api_route("/api/shared", received.listing, methods=["GET"])
router.add_api_route("/api/shared/{share_id}", received.detail, methods=["GET"])
router.add_api_route("/api/shared/{share_id}/files/{asset_id}", received.file, methods=["GET"])
router.add_api_route("/api/shared/{share_id}/picture", received.picture, methods=["GET"])
router.add_api_route("/api/shared/{share_id}/native", received.native, methods=["GET"])
router.add_api_route('/api/shared/{share_id}/charts/{chart_position}', received.chart, methods=['GET'])
router.add_api_route('/api/shared/{share_id}/charts/{chart_position}/preview', received.chart_preview, methods=['GET'])
router.add_api_route("/api/shared/{share_id}/copy", copies.copy, methods=["POST"])
router.add_api_route("/api/shared/{share_id}/remove", received.remove, methods=["POST"])
