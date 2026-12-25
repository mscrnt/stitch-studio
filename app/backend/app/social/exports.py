"""A person's own data to take away: the profile they chose, their posts with their pictures, what they did, and the
private notes they wrote on their patterns (ST-157). Every account has a profile, so this is the one download that a
person can ask for themselves; the notes are the only private words of theirs that nothing else lets them keep, since
a pattern export leaves them out on purpose.

Nothing of anybody else: not the words of other people's comments, not who exactly a post was for, not the account
behind anybody, not what a report kept or what an administrator wrote. Nothing of a project either, also when a post shows one of its photos. A full backup of the
installation is something else, for administrators (app/backups)."""
import io
import json
import zipfile

from fastapi import Depends
from fastapi.responses import Response

from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.projects import revisions
from app.projects.revisions import now
from app.moderation import retention
from app.moderation.reports import _mine
from app.social import policy

FORMAT = "stitch-social/1"


def export(current_user: dict = Depends(get_current_user)):
    from app.recipes import notes as pattern_notes

    files: dict[str, dict] = {}
    retention.expire()
    with database() as conn:
        policy.member(conn, current_user)
        me = conn.execute("SELECT * FROM social_profiles WHERE user_id=?", (current_user["id"],)).fetchone()
        if not me:
            fail(404, "social_profile_needed", "You have no profile to export")
        if me["avatar_sha256"]:
            files["avatar.jpg"] = {"sha256": me["avatar_sha256"], "size": me["avatar_size"]}
        posts = []
        for post in conn.execute("SELECT * FROM social_posts WHERE author_id=? ORDER BY created_at, id", (current_user["id"],)).fetchall():
            pictures = []
            from app.social import patterns
            shared_patterns = []
            for attached in patterns.attached(conn, post['id']):
                row = conn.execute('SELECT revision_id FROM social_post_patterns WHERE id=?', (attached['id'],)).fetchone()
                exported = []
                for position, asset in enumerate(patterns.files(conn, row['revision_id'])):
                    safe_name = asset['filename'].replace('\\', '/').rsplit('/', 1)[-1]
                    name = f"patterns/{post['id']}/{attached['id']}/{position+1}-{safe_name}"
                    files[name] = asset
                    exported.append(name)
                shared_patterns.append({'title': attached['title'], 'credit': attached['credit'], 'files': exported})
            for media in conn.execute("SELECT * FROM social_media WHERE post_id=? ORDER BY position", (post["id"],)):
                name = f"media/{post['id']}-{media['position'] + 1}.jpg"
                files[name] = {"sha256": media["sha256"], "size": media["size"]}
                pictures.append({"file": name, "alt": media["alt"], "width": media["width"], "height": media["height"]})
            chosen = conn.execute("SELECT COUNT(*) FROM social_post_people WHERE post_id=?", (post["id"],)).fetchone()[0]
            posts.append({"id": post["id"], "body": post["body"], "audience": post["audience"], **({"chosen_people": chosen} if post["audience"] == "selected" else {}),
                          "state": post["state"], "created_at": post["created_at"], "edited_at": post["edited_at"], "withdrawn_at": post["withdrawn_at"], "pictures": pictures,
                          **({'patterns': shared_patterns} if shared_patterns else {}),
                          **({"hidden_by_administrators": True} if conn.execute(f"SELECT {policy.held('post', '?')}", (post["id"],)).fetchone()[0] else {})})
        data = {"format": FORMAT, "exported_at": now(),
                "profile": {"id": me["public_id"], "username": current_user["username"], "name": me["display_name"] or current_user["username"], "preferred_name": me["display_name"], "bio": me["bio"], "visibility": me["visibility"], "state": me["state"],
                            "avatar": "avatar.jpg" if me["avatar_sha256"] else None, "created_at": me["created_at"],
                            "gravatar": bool(me["gravatar"]), "avatar_style": me["avatar_style"]},   # ST-172: the choice only; Gravatar's picture is not this server's to hand out
                "posts": posts,
                "comments": [dict(row) for row in conn.execute("SELECT post_id AS post, body, created_at, updated_at FROM social_comments "
                                                               "WHERE author_id=? ORDER BY created_at, id", (current_user["id"],))],
                "likes": [row["post_id"] for row in conn.execute("SELECT post_id FROM social_likes WHERE user_id=? ORDER BY created_at", (current_user["id"],))],
                "following": [dict(row) for row in conn.execute("SELECT sp.public_id AS person, f.state FROM social_follows f JOIN social_profiles sp "
                                                                "ON sp.user_id=f.author_id WHERE f.follower_id=? ORDER BY f.requested_at", (current_user["id"],))],
                "followers": conn.execute("SELECT COUNT(*) FROM social_follows WHERE author_id=? AND state='approved'", (current_user["id"],)).fetchone()[0],
                # Whom one blocked, by the name one saw then; and one's own reports, as one sees them in the app.
                "blocked": [dict(row) for row in conn.execute("SELECT label AS name, created_at AS since FROM blocks WHERE blocker_id=? ORDER BY created_at",
                                                              (current_user["id"],))],
                "reports": [_mine(row) for row in conn.execute("SELECT * FROM reports WHERE reporter_id=? ORDER BY created_at, id", (current_user["id"],))],
                # Their own notes on their own patterns. Nobody else's, and no pattern of anybody else is named.
                "pattern_notes": pattern_notes.of_person(conn, current_user["id"])}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("social.json", json.dumps(data, ensure_ascii=False, indent=1))
        for name, blob in files.items():
            archive.writestr(name, revisions.read_asset(blob), compress_type=zipfile.ZIP_STORED)
    return Response(buffer.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="stitch-social.zip"', "Cache-Control": "no-store"})
