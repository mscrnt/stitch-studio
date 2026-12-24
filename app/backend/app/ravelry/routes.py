from fastapi import APIRouter, Response

from app.ravelry import connections, library, service

router = APIRouter()
router.add_api_route('/api/admin/integrations/ravelry', service.read, methods=['GET'])
router.add_api_route('/api/admin/integrations/ravelry', service.change, methods=['PUT'])
router.add_api_route('/api/admin/integrations/ravelry/test', service.test, methods=['POST'])
router.add_api_route('/api/admin/integrations/ravelry/cache', service.clear, methods=['DELETE'])
router.add_api_route('/api/integrations/ravelry', service.status, methods=['GET'])
router.add_api_route('/api/integrations/ravelry/search', service.search, methods=['POST'])   # the words stay out of addresses and logs
router.add_api_route('/api/integrations/ravelry/discover', service.discover, methods=['GET'])
router.add_api_route('/api/integrations/ravelry/friends', service.friends, methods=['GET'])   # ST-164: the member's own
router.add_api_route('/api/integrations/ravelry/favorites', service.favorites, methods=['GET'])   # the member's own, for My Library
# ST-169: the member's own library PDFs, and importing one of them (the import routes before a volume's files).
router.add_api_route('/api/integrations/ravelry/library', library.listed, methods=['GET'])
router.add_api_route('/api/integrations/ravelry/library/imports', library.start, methods=['POST'])
router.add_api_route('/api/integrations/ravelry/library/imports/{op_id}', library.imported, methods=['GET'])
router.add_api_route('/api/integrations/ravelry/library/imports/{op_id}', library.cancel, methods=['DELETE'])
router.add_api_route('/api/integrations/ravelry/library/{page}/{volume_id}', library.files, methods=['GET'])
router.add_api_route('/api/integrations/ravelry/patterns/{pattern_id}', service.pattern, methods=['GET'])   # ST-165: on opening
router.add_api_route('/api/integrations/ravelry/patterns/{pattern_id}/photos/{photo_id}', service.photo, methods=['GET'],
                     response_class=Response)   # ST-165: a member's own view of its photos
router.add_api_route('/api/integrations/ravelry/covers/{source}/{page}/{item_id}/{photo_id}', service.cover, methods=['GET'],
                     response_class=Response)   # ST-167: a card's one cover, for a member's own lists only
# ST-152: members' own Ravelry accounts. The operator's OAuth client is set up apart from the read-only search.
router.add_api_route('/api/admin/integrations/ravelry/accounts', connections.read_setup, methods=['GET'])
router.add_api_route('/api/admin/integrations/ravelry/accounts', connections.change_setup, methods=['PUT'])
router.add_api_route('/api/integrations/ravelry/connection', connections.status, methods=['GET'])
router.add_api_route('/api/integrations/ravelry/connection', connections.disconnect, methods=['DELETE'])
router.add_api_route('/api/integrations/ravelry/connection/check', connections.check, methods=['POST'])
router.add_api_route('/api/integrations/ravelry/connection/pdf', connections.forbid_pdf, methods=['DELETE'])   # ST-169
router.add_api_route('/api/integrations/ravelry/connect', connections.connect, methods=['POST'])
router.add_api_route('/api/integrations/ravelry/callback', connections.callback, methods=['GET'])   # oauth.CALLBACK_PATH
