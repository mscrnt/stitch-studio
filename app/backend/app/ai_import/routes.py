from fastapi import APIRouter, Depends, Response
from app.ai_import import consent, preferences, results, settings, usage

def private(response:Response):
    response.headers['Cache-Control']='no-store'


router=APIRouter(dependencies=[Depends(private)])
router.add_api_route('/api/import-ai/settings',settings.read,methods=['GET'])
router.add_api_route('/api/import-ai/preferences',preferences.save,methods=['PUT'])
router.add_api_route('/api/import-ai/connections',settings.create,methods=['POST'])
router.add_api_route('/api/import-ai/connections/{connection_id}',settings.change,methods=['PUT'])
router.add_api_route('/api/import-ai/connections/{connection_id}/remove',settings.archive,methods=['POST'])
router.add_api_route('/api/import-ai/limits',settings.limits,methods=['PUT'])
router.add_api_route('/api/import-ai/local-policy',settings.policy,methods=['PUT'])
router.add_api_route('/api/import-ai/export',settings.export,methods=['GET'])
router.add_api_route('/api/import-ai/default',settings.set_default,methods=['PUT'])
router.add_api_route('/api/import-ai/usage',usage.mine,methods=['GET'])
router.add_api_route('/api/import-ai/usage/export',usage.exported,methods=['GET'])
router.add_api_route('/api/admin/import-ai/usage',usage.funded,methods=['GET'])
router.add_api_route('/api/import-ai/usage/{attempt_id}/reconcile',usage.reconcile,methods=['POST'])
router.add_api_route('/api/recipes/{recipe_id}/import-ai/preview',consent.preview,methods=['POST'])
router.add_api_route('/api/import-ai/consents/{consent_id}',consent.one,methods=['GET'])
router.add_api_route('/api/import-ai/sources/{source_extraction_id}/pages/{number}',consent.source_picture,methods=['GET'])
router.add_api_route('/api/import-ai/consents/{consent_id}',consent.remove,methods=['DELETE'])
router.add_api_route('/api/import-ai/consents/{consent_id}/confirm',consent.confirm,methods=['POST'])
router.add_api_route('/api/import-ai/attempts/{attempt_id}',results.one,methods=['GET'])
router.add_api_route('/api/import-ai/attempts/{attempt_id}/cancel',results.cancel,methods=['POST'])
router.add_api_route('/api/import-ai/attempts/{attempt_id}/apply',results.apply,methods=['POST'])
