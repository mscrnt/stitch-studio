"""Reports, for members, and the review of them, for administrators. None of this is open to guests."""
from fastapi import APIRouter

from app.moderation import reports, review

router = APIRouter()

router.add_api_route("/api/reports", reports.create, methods=["POST"])
router.add_api_route("/api/reports", reports.mine, methods=["GET"])

router.add_api_route("/api/admin/reports", review.queue, methods=["GET"])
router.add_api_route("/api/admin/reports/{report_id}", review.detail, methods=["GET"])
router.add_api_route("/api/admin/reports/{report_id}/files/{position}", review.file, methods=["GET"])
router.add_api_route("/api/admin/reports/{report_id}/decision", review.decide, methods=["POST"])
router.add_api_route("/api/admin/reports/{report_id}/purge", review.purge, methods=["POST"])
router.add_api_route("/api/admin/holds", review.holds, methods=["GET"])
router.add_api_route("/api/admin/holds/{hold_id}/lift", review.lift, methods=["POST"])
