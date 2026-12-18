"""Routes of remixes and Community submissions. Ids of Community entries have a slash in them."""
from fastapi import APIRouter

from app.publishing import remixes, submissions

router = APIRouter()

for prefix, chart, crop in (('/api/publishing', submissions.mine_chart, submissions.mine_chart_preview),
                            ('/api/admin', submissions.review_chart, submissions.review_chart_preview)):
    router.add_api_route(prefix + '/submissions/{submission_id}/charts/{number}/{chart_position}', chart, methods=['GET'])
    router.add_api_route(prefix + '/submissions/{submission_id}/chart-previews/{number}/{chart_position}', crop, methods=['GET'])

router.add_api_route("/api/remixes", remixes.create, methods=["POST"])
router.add_api_route("/api/remixes/check", remixes.check, methods=["POST"])
router.add_api_route("/api/publishing/preview", submissions.preview, methods=["POST"])
router.add_api_route("/api/publishing/submissions", submissions.submit, methods=["POST"])
router.add_api_route("/api/publishing/submissions", submissions.mine, methods=["GET"])
router.add_api_route("/api/publishing/submissions/{submission_id}", submissions.mine_one, methods=["GET"])
router.add_api_route("/api/publishing/submissions/{submission_id}/files/{number}/{position}", submissions.mine_file, methods=["GET"])
router.add_api_route("/api/publishing/submissions/{submission_id}/native/{number}", submissions.mine_native, methods=["GET"])
router.add_api_route("/api/publishing/submissions/{submission_id}/resubmit", submissions.resubmit, methods=["POST"])
router.add_api_route("/api/publishing/submissions/{submission_id}/withdraw", submissions.withdraw, methods=["POST"])
router.add_api_route("/api/publishing/submissions/{submission_id}/forget", submissions.forget, methods=["POST"])
router.add_api_route("/api/publishing/entries", submissions.entries_mine, methods=["GET"])
router.add_api_route("/api/publishing/export", submissions.export, methods=["GET"])
router.add_api_route("/api/publishing/entries/withdraw/{entry_id:path}", submissions.withdraw_entry, methods=["POST"])
router.add_api_route("/api/admin/submissions", submissions.queue, methods=["GET"])
router.add_api_route("/api/admin/submissions/{submission_id}", submissions.detail, methods=["GET"])
router.add_api_route("/api/admin/submissions/{submission_id}/files/{number}/{position}", submissions.review_file, methods=["GET"])
router.add_api_route("/api/admin/submissions/{submission_id}/native/{number}", submissions.review_native, methods=["GET"])
router.add_api_route("/api/admin/submissions/{submission_id}/decision", submissions.decide, methods=["POST"])
