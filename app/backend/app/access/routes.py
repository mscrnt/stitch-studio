"""Guests and registration. The first five are for anybody; see PUBLIC in tests/test_stitch_foundation.py."""
from fastapi import APIRouter

from app.access import policy, public, registration

router = APIRouter()

router.add_api_route("/api/access", policy.for_everybody, methods=["GET"])
router.add_api_route("/api/access/invitation", registration.check_invitation, methods=["POST"])
router.add_api_route("/api/access/register", registration.register, methods=["POST"])
router.add_api_route("/api/public/community", public.browse, methods=["GET"])
router.add_api_route("/api/public/community/page", public.browse_page, methods=["POST"])   # ST-167: a page at a time
router.add_api_route("/api/public/community/entries/{entry_id:path}", public.preview, methods=["GET"])
router.add_api_route("/api/public/community/files/{position}/{entry_id:path}", public.file, methods=["GET"])
router.add_api_route("/api/public/community/covers/{entry_id:path}", public.cover, methods=["GET"])   # ST-179
router.add_api_route("/api/public/community/native/{entry_id:path}", public.native, methods=["GET"])
router.add_api_route('/api/public/community/charts/{chart_position}/{entry_id:path}', public.chart, methods=['GET'])
router.add_api_route('/api/public/community/chart-previews/{chart_position}/{entry_id:path}', public.chart_preview, methods=['GET'])
router.add_api_route("/api/admin/access", policy.show, methods=["GET"])
router.add_api_route("/api/admin/access", policy.change, methods=["PUT"])
router.add_api_route("/api/admin/invitations", registration.list_invitations, methods=["GET"])
router.add_api_route("/api/admin/invitations", registration.invite, methods=["POST"])
router.add_api_route("/api/admin/invitations/{invitation_id}", registration.withdraw, methods=["DELETE"])
router.add_api_route("/api/admin/users/{user_id}/admission", registration.decide, methods=["PUT"])
