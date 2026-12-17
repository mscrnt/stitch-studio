"""Outgoing mail, proven addresses, open registration and forgotten passwords.

Those under /api/access and the three for a forgotten password are for anybody; see PUBLIC in tests/test_stitch_foundation.py."""
from fastapi import APIRouter

from app.mail import join, own, settings

router = APIRouter()

router.add_api_route("/api/access/enroll", join.ask, methods=["POST"], status_code=202)
router.add_api_route("/api/access/enroll/check", join.check, methods=["POST"])
router.add_api_route("/api/access/enroll/complete", join.complete, methods=["POST"], status_code=201)
router.add_api_route("/api/auth/forgot-password", own.forgot, methods=["POST"])
router.add_api_route("/api/auth/recovery/check", own.check, methods=["POST"])
router.add_api_route("/api/auth/recovery/complete", own.complete, methods=["POST"])
router.add_api_route("/api/auth/email", own.show, methods=["GET"])
router.add_api_route("/api/auth/email", own.change, methods=["PUT"])
router.add_api_route("/api/auth/email/check", own.inspect, methods=["POST"])
router.add_api_route("/api/auth/email/confirm", own.confirm, methods=["POST"])
router.add_api_route("/api/admin/mail", settings.show, methods=["GET"])
router.add_api_route("/api/admin/mail", settings.change, methods=["PUT"])
router.add_api_route("/api/admin/mail/test", settings.test, methods=["POST"])
router.add_api_route("/api/admin/mail/templates/test", settings.test_template, methods=["POST"])
router.add_api_route("/api/admin/users/{user_id}/welcome-mail", settings.send_welcome, methods=["POST"])
