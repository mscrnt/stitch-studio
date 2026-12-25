"""Social routes. Those under /api/social need a signed-in member; those under /api/public/social are for guests and say
no until the administrators let guests browse."""
from fastapi import APIRouter

from app.social import blocks, exports, follows, media, posts, profiles, public, patterns

router = APIRouter()

router.add_api_route('/api/social/pattern-preview', patterns.preview, methods=['POST'])
router.add_api_route('/api/social/posts/{post_id}/patterns/{attachment_id}/files/{asset_id}', patterns.file, methods=['GET'])
router.add_api_route('/api/public/social/posts/{post_id}/patterns/{attachment_id}/files/{asset_id}', patterns.guest_file, methods=['GET'])

router.add_api_route("/api/social/me", profiles.mine, methods=["GET"])
router.add_api_route("/api/social/me", profiles.save, methods=["PUT"])
router.add_api_route("/api/social/me/avatar", profiles.set_avatar, methods=["POST"])
router.add_api_route("/api/social/me/avatar", profiles.remove_avatar, methods=["DELETE"])
router.add_api_route("/api/social/me/state", profiles.set_state, methods=["PUT"])
router.add_api_route("/api/social/me/gravatar", profiles.set_gravatar, methods=["PUT"])
router.add_api_route("/api/social/me/random-pictures/{style}", media.own_style, methods=["GET"])   # ST-183
router.add_api_route("/api/social/me/delete", profiles.leave, methods=["POST"])
router.add_api_route("/api/social/me/export", exports.export, methods=["GET"])
router.add_api_route("/api/social/timeline", posts.timeline, methods=["GET"])
router.add_api_route("/api/social/trending", posts.trending, methods=["GET"])
router.add_api_route("/api/social/uploads", media.upload, methods=["POST"])
router.add_api_route("/api/social/uploads/{upload_id}", media.forget_upload, methods=["DELETE"])
router.add_api_route("/api/social/uploads/{upload_id}/{side}", media.waiting_picture, methods=["GET"])
router.add_api_route("/api/social/project-photos", media.project_photos, methods=["GET"])
router.add_api_route("/api/social/posts", posts.create, methods=["POST"])
router.add_api_route("/api/social/posts/{post_id}", posts.detail, methods=["GET"])
router.add_api_route("/api/social/posts/{post_id}", posts.delete, methods=["DELETE"])
router.add_api_route("/api/social/posts/{post_id}/audience", posts.change_audience, methods=["PUT"])
router.add_api_route("/api/social/posts/{post_id}/body", posts.change_body, methods=["PUT"])
router.add_api_route("/api/social/posts/{post_id}/withdraw", posts.withdraw, methods=["POST"])
router.add_api_route("/api/social/posts/{post_id}/like", posts.like, methods=["PUT"])
router.add_api_route("/api/social/posts/{post_id}/comments", posts.comment, methods=["POST"])
router.add_api_route("/api/social/comments/{comment_id}", posts.change_comment, methods=["PUT"])
router.add_api_route("/api/social/comments/{comment_id}", posts.remove_comment, methods=["DELETE"])
router.add_api_route("/api/social/media/{media_id}/{side}", media.post_picture, methods=["GET"])
router.add_api_route("/api/social/people/{public_id}", follows.person, methods=["GET"])
router.add_api_route("/api/social/people/{public_id}/avatar", media.avatar, methods=["GET"])
router.add_api_route("/api/social/people/{public_id}/follow", follows.follow, methods=["PUT"])
router.add_api_route("/api/social/follows", follows.mine, methods=["GET"])
router.add_api_route("/api/social/follows/{request_id}", follows.decide, methods=["POST"])
router.add_api_route("/api/social/blocks", blocks.listing, methods=["GET"])
router.add_api_route("/api/social/blocks", blocks.block, methods=["POST"])
router.add_api_route("/api/social/blocks/{handle}", blocks.unblock, methods=["DELETE"])

router.add_api_route("/api/public/social/timeline", public.timeline, methods=["GET"])
router.add_api_route("/api/public/social/trending", public.trending, methods=["GET"])
router.add_api_route("/api/public/social/posts/{post_id}", public.post, methods=["GET"])
router.add_api_route("/api/public/social/people/{public_id}", follows.guest_person, methods=["GET"])
router.add_api_route("/api/public/social/people/{public_id}/avatar", media.guest_avatar, methods=["GET"])
router.add_api_route("/api/public/social/media/{media_id}/{side}", media.guest_post_picture, methods=["GET"])
