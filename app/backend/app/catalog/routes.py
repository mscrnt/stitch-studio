"""Routes of the shared barcode catalog. Looking up a barcode is GET /api/inventory/barcode (inventory/products.py)."""
from fastapi import APIRouter

from app.catalog import imports, service

router = APIRouter()

router.add_api_route("/api/catalog/submissions", service.submit, methods=["POST"])
router.add_api_route("/api/catalog/submissions", service.mine, methods=["GET"])
router.add_api_route("/api/catalog/submissions/export", service.export, methods=["GET"])   # before {submission_id}
router.add_api_route("/api/catalog/submissions/{suggestion_id}", service.edit, methods=["PUT"])
router.add_api_route("/api/catalog/submissions/{suggestion_id}", service.forget, methods=["DELETE"])
router.add_api_route("/api/catalog/submissions/{suggestion_id}/withdraw", service.withdraw, methods=["POST"])
router.add_api_route("/api/catalog/entries/{product_id}", service.entry_for_member, methods=["GET"])
router.add_api_route("/api/catalog/entries/{product_id}/picture", service.product_picture, methods=["POST"])
router.add_api_route("/api/admin/catalog/submissions", service.queue, methods=["GET"])
router.add_api_route("/api/admin/catalog/submissions/{submission_id}", service.detail, methods=["GET"])
router.add_api_route("/api/admin/catalog/submissions/{submission_id}/decision", service.decide, methods=["POST"])
router.add_api_route("/api/admin/catalog/entries", service.entries, methods=["GET"])
router.add_api_route("/api/admin/catalog/entries/{entry_id}", service.entry_detail, methods=["GET"])
router.add_api_route("/api/admin/catalog/entries/{entry_id}/archive", service.archive, methods=["POST"])
router.add_api_route("/api/admin/catalog/entries/{entry_id}/restore", service.restore, methods=["POST"])
router.add_api_route("/api/admin/catalog/imports", imports.listed, methods=["GET"])
router.add_api_route("/api/admin/catalog/imports", imports.upload, methods=["POST"])
router.add_api_route("/api/admin/catalog/imports/{import_id}", imports.one, methods=["GET"])
router.add_api_route("/api/admin/catalog/imports/{import_id}", imports.discard, methods=["DELETE"])
router.add_api_route("/api/admin/catalog/imports/{import_id}/preview", imports.preview, methods=["POST"])
router.add_api_route("/api/admin/catalog/imports/{import_id}/rows", imports.rows, methods=["GET"])
router.add_api_route("/api/admin/catalog/imports/{import_id}/confirm", imports.confirm, methods=["POST"])
