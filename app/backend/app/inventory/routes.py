"""Routes for household stock, project materials and the shopping list."""
from fastapi import APIRouter

from app.inventory import materials, products, service, shopping

router = APIRouter()

router.add_api_route("/api/inventory", service.list_inventory, methods=["GET"])
router.add_api_route("/api/inventory", service.create_inventory_item, methods=["POST"])
router.add_api_route("/api/inventory/export.csv", service.export_inventory, methods=["GET"])   # before {item_id}
router.add_api_route("/api/inventory/barcode", products.find_barcode, methods=["GET"])
router.add_api_route("/api/inventory/pages", products.read_page, methods=["POST"])
router.add_api_route("/api/inventory/pages/{draft_id}/picture", products.read_picture, methods=["POST"])
router.add_api_route("/api/inventory/pictures", products.upload_picture, methods=["POST"])
router.add_api_route("/api/inventory/pictures/{name}", products.get_picture, methods=["GET"])
router.add_api_route("/api/inventory/movements/{movement_id}/reverse", service.reverse_movement, methods=["POST"])
router.add_api_route("/api/inventory/{item_id}", service.get_inventory_item, methods=["GET"])
router.add_api_route("/api/inventory/{item_id}", service.update_inventory_item, methods=["PUT"])
router.add_api_route("/api/inventory/{item_id}", service.delete_inventory_item, methods=["DELETE"])
router.add_api_route("/api/inventory/{item_id}/log", service.get_inventory_log, methods=["GET"])
router.add_api_route("/api/inventory/{item_id}/matches", service.get_matches, methods=["GET"])
router.add_api_route("/api/inventory/{item_id}/purchases", service.add_purchase, methods=["POST"])
router.add_api_route("/api/inventory/{item_id}/adjust", service.adjust_inventory, methods=["POST"])
router.add_api_route("/api/inventory/{item_id}/archive", service.archive_item, methods=["POST"])
router.add_api_route("/api/inventory/{item_id}/review", service.review_item, methods=["POST"])

router.add_api_route("/api/projects/{project_id}/materials", materials.get_materials, methods=["GET"])
router.add_api_route("/api/projects/{project_id}/materials.csv", materials.export_materials, methods=["GET"])
router.add_api_route("/api/projects/{project_id}/materials/{item_id}", materials.reserve, methods=["PUT"])
router.add_api_route("/api/projects/{project_id}/materials/{item_id}/use", materials.use, methods=["POST"])
router.add_api_route("/api/projects/{project_id}/materials/{item_id}/return", materials.give_back, methods=["POST"])
router.add_api_route("/api/projects/{project_id}/needs", materials.add_need, methods=["POST"])
router.add_api_route("/api/projects/{project_id}/needs/{need_id}", materials.update_need, methods=["PUT"])
router.add_api_route("/api/projects/{project_id}/needs/{need_id}", materials.delete_need, methods=["DELETE"])

router.add_api_route("/api/shopping", shopping.list_shopping, methods=["GET"])
router.add_api_route("/api/shopping", shopping.add_entry, methods=["POST"])
router.add_api_route("/api/shopping/export.csv", shopping.export_shopping, methods=["GET"])
router.add_api_route("/api/shopping/{entry_id}", shopping.update_entry, methods=["PUT"])
router.add_api_route("/api/shopping/{entry_id}", shopping.delete_entry, methods=["DELETE"])
router.add_api_route("/api/shopping/{entry_id}/receipts", shopping.receive, methods=["POST"])
