from fastapi import APIRouter, Depends, Response
from app.ai_import import settings

def private(response:Response):
    response.headers['Cache-Control']='no-store'


router=APIRouter(dependencies=[Depends(private)])
router.add_api_route('/api/import-ai/settings',settings.read,methods=['GET'])
router.add_api_route('/api/import-ai/connections',settings.create,methods=['POST'])
router.add_api_route('/api/import-ai/connections/{connection_id}',settings.change,methods=['PUT'])
router.add_api_route('/api/import-ai/connections/{connection_id}/remove',settings.archive,methods=['POST'])
router.add_api_route('/api/import-ai/limits',settings.limits,methods=['PUT'])
router.add_api_route('/api/import-ai/local-policy',settings.policy,methods=['PUT'])
router.add_api_route('/api/import-ai/export',settings.export,methods=['GET'])
