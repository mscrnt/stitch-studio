from fastapi import APIRouter

from app.ravelry import service

router = APIRouter()
router.add_api_route('/api/admin/integrations/ravelry', service.read, methods=['GET'])
router.add_api_route('/api/admin/integrations/ravelry', service.change, methods=['PUT'])
router.add_api_route('/api/admin/integrations/ravelry/test', service.test, methods=['POST'])
router.add_api_route('/api/admin/integrations/ravelry/cache', service.clear, methods=['DELETE'])
router.add_api_route('/api/integrations/ravelry', service.status, methods=['GET'])
router.add_api_route('/api/integrations/ravelry/search', service.search, methods=['POST'])   # the words stay out of addresses and logs
router.add_api_route('/api/integrations/ravelry/discover', service.discover, methods=['GET'])
