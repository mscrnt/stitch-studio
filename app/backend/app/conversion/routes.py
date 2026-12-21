from fastapi import APIRouter

from app.conversion import service

router = APIRouter()
router.add_api_route('/api/recipes/{recipe_id}/native-import', service.one, methods=['GET'])
router.add_api_route('/api/recipes/{recipe_id}/native-import/start', service.start, methods=['POST'])
router.add_api_route('/api/recipes/{recipe_id}/native-import/choices', service.choices, methods=['POST'])
router.add_api_route('/api/recipes/{recipe_id}/native-import/cancel', service.cancel, methods=['POST'])
router.add_api_route('/api/recipes/{recipe_id}/native-import/assistance/cancel', service.cancel_assistance, methods=['POST'])
router.add_api_route('/api/recipes/{recipe_id}/native-import/finish', service.finish, methods=['POST'])
