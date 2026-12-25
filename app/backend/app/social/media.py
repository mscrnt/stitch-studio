"""Pictures for posts and profiles.

Every picture is drawn again by the server (app/inventory/pictures.py), which leaves out where it was taken and any comment
in the file. The bytes are immutable files in the revision store, named after their content, so a post keeps its own
reference to a project photo after that photo is gone. Files are written under the LIBRARY lock before the record that
needs them, and deleted under it after the transaction that gave them up.

A picture sent for a post that is not written yet waits for a day, for its sender only, and is not called saved."""
import hashlib
from datetime import datetime, timedelta, timezone

from fastapi import Depends, File, Form, Request, Response, UploadFile

from app.auth.service import get_current_user
from app.core import assets
from app.core.database import database
from app.core.errors import fail
from app.inventory import pictures
from app.projects import revisions
from app.projects.photos import FULL, SMALL
from app.projects.revisions import now
from app.projects.service import _EVENT_ID, _identifier
from app.social import gravatar, policy, shown

AVATAR = 512
KEEP = timedelta(days=1)
WAITING = 16   # pictures one person may have waiting
SIDES = {"full": ("sha256", "size"), "small": ("thumb_sha256", "thumb_size")}
# Asked anew every time: what was withdrawn, or seen by somebody who signed out, must not come from a cache.
AGAIN = {"Cache-Control": "private, no-cache", "Vary": "Cookie"}


def _read(file: UploadFile) -> bytes:
    data = file.file.read(pictures.MAX_BYTES + 1)
    if len(data) > pictures.MAX_BYTES:
        fail(413, "photo_too_large", "A photo can have 20 MB at most")
    return data


def _drawn(data: bytes, *sides: int) -> list:
    try:
        return [pictures.redraw(data, side) for side in sides]
    except ValueError:
        fail(400, "unreadable_photo", "This is not a photo that can be read")


def answer(request: Request, sha256: str, size: int) -> Response:
    """Bytes or 304, for somebody who was just found to be allowed. The tag is the content, not where it is."""
    headers = {"ETag": f'"{sha256}"', **AGAIN}
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    return Response(revisions.read_asset({"sha256": sha256, "size": size}), media_type="image/jpeg", headers=headers)


def discard(hashes: list[str]) -> None:
    """Hold LIBRARY, after the commit that gave these up."""
    if hashes:
        with database(write=True) as conn:
            revisions.discard_unused(conn, hashes)


def hashes_of_user(conn, user_id: str) -> list[str]:
    """Every picture that goes with this person's social profile: posts, waiting pictures and the profile picture."""
    rows = conn.execute("SELECT m.sha256, m.thumb_sha256 FROM social_media m JOIN social_posts p ON p.id=m.post_id WHERE p.author_id=? "
                        "UNION ALL SELECT sha256, thumb_sha256 FROM social_uploads WHERE owner_id=? "
                        "UNION ALL SELECT avatar_sha256, avatar_sha256 FROM social_profiles WHERE user_id=? AND avatar_sha256 IS NOT NULL",
                        (user_id,) * 3).fetchall()
    return sorted({sha for row in rows for sha in row})


def expire() -> None:
    """Pictures that waited longer than a day. At the start and with every new one."""
    with assets.LIBRARY:
        with database(write=True) as conn:
            old = conn.execute("SELECT sha256, thumb_sha256 FROM social_uploads WHERE expires_at <= ?", (now(),)).fetchall()
            conn.execute("DELETE FROM social_uploads WHERE expires_at <= ?", (now(),))
        discard([sha for row in old for sha in row])


# ── Pictures for a post that is being written ────────────────────────────────

def _waiting(row) -> dict:
    return {"id": row["id"], "width": row["width"], "height": row["height"], "expires_at": row["expires_at"]}


def upload(file: UploadFile = File(...), op_id: str = Form(...), current_user: dict = Depends(get_current_user)):
    """The device picks op_id, so sending the same picture again after a lost answer makes no second one."""
    op_id = _identifier(op_id, "op_id", _EVENT_ID)
    with database() as conn:
        policy.taking_part(conn, current_user)
        known = conn.execute("SELECT * FROM social_uploads WHERE owner_id=? AND op_id=? AND expires_at > ?", (current_user["id"], op_id, now())).fetchone()
    if known:
        return _waiting(known)
    data = _read(file)
    (full, (width, height)), (small, _) = _drawn(data, FULL, SMALL)
    expire()
    with assets.LIBRARY:
        stored = []
        try:
            stored = [revisions.store(full), revisions.store(small)]
            with database(write=True) as conn:
                policy.taking_part(conn, current_user)
                row = conn.execute("SELECT * FROM social_uploads WHERE owner_id=? AND op_id=?", (current_user["id"], op_id)).fetchone()
                if not row:
                    if conn.execute("SELECT COUNT(*) FROM social_uploads WHERE owner_id=?", (current_user["id"],)).fetchone()[0] >= WAITING:
                        fail(409, "social_uploads_full", f"At most {WAITING} pictures can wait for a post. Post or remove some first.")
                    moment = datetime.now(timezone.utc)
                    conn.execute("INSERT INTO social_uploads (id, owner_id, op_id, sha256, size, thumb_sha256, thumb_size, width, height, created_at, expires_at) "
                                 "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (shown.new_id(), current_user["id"], op_id, *stored[0], *stored[1], width, height,
                                                                     moment.isoformat(), (moment + KEEP).isoformat()))
                    row = conn.execute("SELECT * FROM social_uploads WHERE owner_id=? AND op_id=?", (current_user["id"], op_id)).fetchone()
                return _waiting(row)
        finally:
            discard([sha for sha, _ in stored])   # those that nothing refers to


def waiting_picture(upload_id: str, side: str, request: Request, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        policy.member(conn, current_user)
        row = conn.execute("SELECT * FROM social_uploads WHERE id=? AND owner_id=? AND expires_at > ?", (upload_id, current_user["id"], now())).fetchone()
    if not row or side not in SIDES:
        fail(404, "social_upload_not_found", "This picture is no longer waiting. Choose it again.")
    return answer(request, *(row[column] for column in SIDES[side]))


def forget_upload(upload_id: str, current_user: dict = Depends(get_current_user)):
    with assets.LIBRARY:
        with database(write=True) as conn:
            policy.member(conn, current_user)
            row = conn.execute("SELECT * FROM social_uploads WHERE id=? AND owner_id=?", (upload_id, current_user["id"])).fetchone()
            conn.execute("DELETE FROM social_uploads WHERE id=? AND owner_id=?", (upload_id, current_user["id"]))
        discard([row["sha256"], row["thumb_sha256"]] if row else [])
    return {"removed": upload_id}


def project_photos(current_user: dict = Depends(get_current_user)):
    """One's own project photos, to choose from. Only the picture goes into a post: not its caption, date or project."""
    with database() as conn:
        policy.member(conn, current_user)
        # The title of the version that the project is pinned to, as the project shows it: never the pattern as it is now, which may be somebody else's.
        rows = conn.execute("SELECT ph.project_id, ph.id, ph.width, ph.height, COALESCE(NULLIF(s.name, ''), pr.title, '') AS project "
                            "FROM project_photos ph JOIN project_sessions s ON s.id=ph.project_id AND s.user_id=? LEFT JOIN pattern_revisions pr ON pr.id=s.revision_id "
                            "ORDER BY ph.created_at DESC, ph.id LIMIT 300", (current_user["id"],)).fetchall()
    return {"photos": [{"project_id": row["project_id"], "photo_id": row["id"], "project": row["project"], "width": row["width"], "height": row["height"]}
                       for row in rows]}


# ── Pictures of posts and profiles, for whoever may see them now ─────────────

def _post_picture(conn, seen: dict, media_id: str, side: str, request: Request) -> Response:
    row = conn.execute(f"SELECT m.* FROM social_media m JOIN social_posts p ON p.id=m.post_id WHERE m.id=:media AND {policy.post_seen()}",
                       {**seen, "media": media_id}).fetchone()
    if not row or side not in SIDES:
        fail(404, "social_media_not_found", "Picture not found")
    return answer(request, *(row[column] for column in SIDES[side]))


def post_picture(media_id: str, side: str, request: Request, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        return _post_picture(conn, policy.member(conn, current_user), media_id, side, request)


def guest_post_picture(media_id: str, side: str, request: Request):
    with database() as conn:
        return _post_picture(conn, policy.guest(conn), media_id, side, request)


def _avatar(conn, seen: dict, public_id: str, request: Request):
    """The picture to answer with, or (public id, kind) of a random one still to be asked for, once the database is closed."""
    row = conn.execute(f"SELECT sp.user_id, sp.public_id, sp.avatar_sha256, sp.avatar_size, sp.gravatar, sp.avatar_style, "
                       f"(SELECT m.verified_at FROM mail_identities m WHERE m.user_id=sp.user_id) AS verified "
                       f"FROM social_profiles sp WHERE sp.public_id=:person AND {policy.identity_seen('sp.user_id')}",
                       {**seen, "person": public_id}).fetchone()
    if row and row["avatar_sha256"]:
        return answer(request, row["avatar_sha256"], row["avatar_size"])
    # ST-172: the member's own picture wins; else the Gravatar picture they chose, checked again now, from memory only.
    found = gravatar.shown(row["user_id"], row["gravatar"], row["verified"]) if row else None
    if found:
        return _image(request, found)
    # ST-183: else the random picture of the kind they chose, drawn by Gravatar; else the letter.
    if not row or not gravatar.drawn(row["avatar_style"]):
        fail(404, "social_person_not_found", "Nobody can be found here")
    return row["public_id"], row["avatar_style"]


def _image(request: Request, found: tuple[bytes, str]) -> Response:
    data, tag = found
    headers = {"ETag": f'"{tag}"', **AGAIN}
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    return Response(data, media_type="image/jpeg", headers=headers)


def _shown(request: Request, kept) -> Response:
    if isinstance(kept, Response):
        return kept
    found = gravatar.made(*kept)   # with no database connection open while Gravatar is asked
    if not found:
        fail(404, "social_person_not_found", "Nobody can be found here")
    return _image(request, found)


def avatar(public_id: str, request: Request, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        kept = _avatar(conn, policy.member(conn, current_user), public_id, request)
    return _shown(request, kept)


def guest_avatar(public_id: str, request: Request):
    with database() as conn:
        kept = _avatar(conn, policy.guest(conn), public_id, request)
    return _shown(request, kept)


def own_style(style: str, request: Request, current_user: dict = Depends(get_current_user)):
    """ST-183: the random picture of one kind for the member's own profile, so they can see it before choosing it."""
    with database() as conn:
        policy.member(conn, current_user)
        row = conn.execute("SELECT public_id FROM social_profiles WHERE user_id=?", (current_user["id"],)).fetchone()
    if not row or not gravatar.drawn(style):
        fail(404, "social_person_not_found", "Nobody can be found here")
    return _shown(request, (row["public_id"], style))


def drawn_avatar(file: UploadFile) -> tuple[bytes, int]:
    [(data, _)] = _drawn(_read(file), AVATAR)
    return data, len(data)


def hash_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
