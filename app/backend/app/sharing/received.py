"""What others share with a person: the list, one share, its files, and taking it off the list.

Every answer asks app/sharing/access.py first, in the same transaction, also for a file that the browser already has."""
import json

from fastapi import Depends, Request, Response
from fastapi.responses import FileResponse

from app.auth.service import get_current_user
from app.core.database import database
from app.core.errors import fail
from app.core.foundation import _log_user_action
from app.inventory import pictures
from app.projects import revisions
from app.projects.revisions import now
from app.sharing import access

# Ask again every time: a file (other than a picture, below) must not be shown from a cache after the share ended.
AGAIN = "private, no-cache"
# ST-193: a picture of a shared version is kept by this browser for a day without asking again. A version's files never
# change once written, so an address always means the same picture. The owner accepted that one already seen may show
# from this browser's own copy for that day after the share ends (also by moderation or a block), or to whoever signs in
# next on the same browser; a day, not a year, so that the server's refusal reaches it by the next day.
KEPT = "private, max-age=86400"


def _summary(conn, share, filed=None) -> dict:
    common = {"id": share["id"], "kind": share["kind"], "from": access.name_seen(conn, share["recipient_id"], share["owner_id"]), "shared_at": share["created_at"]}
    if share["kind"] == "item":
        item = access.item_of(conn, share)
        return {**common, "title": item["name"], "type": item["type"]}
    revision = conn.execute("SELECT title, number FROM pattern_revisions WHERE id=?", (share["revision_id"],)).fetchone()
    # ST-187: shown among one's own patterns as one of them, with its picture (its thumbnail, else its first picture or
    # page), its kind of file, and in the folder one put it in
    roles = {row["role"]: row["id"] for row in conn.execute(
        "SELECT role, id FROM pattern_revision_assets WHERE revision_id=? AND role IN ('thumbnail','image','page','pdf','text') "
        "ORDER BY position DESC", (share["revision_id"],))}   # the first of each role is the one kept
    cover = roles.get("thumbnail") or roles.get("image") or roles.get("page")
    kind = "pdf" if "pdf" in roles else "images" if "image" in roles else "text" if "text" in roles else None
    return {**common, "title": revision["title"], "version": revision["number"], "rights": access.rights_of(share),
            "cover": cover, "file_type": kind, "folder_id": (filed or {}).get(share["id"])}


def listing(current_user: dict = Depends(get_current_user)):
    with database() as conn:
        from app.recipes import folders   # which needs sharing
        filed = folders.filed_shares(conn, current_user)
        return {"shared": [_summary(conn, row, filed) for row in access.all_received(conn, current_user)]}


def detail(share_id: str, current_user: dict = Depends(get_current_user)):
    with database() as conn:
        share = access.received(conn, share_id, current_user)
        copied = conn.execute("SELECT c.recipe_id FROM pattern_copies c JOIN recipes r ON r.id=c.recipe_id AND r.deleted_at IS NULL "
                              "WHERE c.user_id=? AND c.share_id=?", (current_user["id"], share_id)).fetchone()
        return {**access.shown(conn, share), "copy": copied["recipe_id"] if copied else None}


def _revalidated(request: Request, tag: str, data, media_type: str, keep: bool = False) -> Response:
    headers = {"ETag": f'"{tag}"', "Cache-Control": KEPT if keep else AGAIN}
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    if isinstance(data, Response):
        data.headers.update(headers)
        return data
    return Response(data, media_type=media_type, headers=headers)


def file(share_id: str, asset_id: str, request: Request, current_user: dict = Depends(get_current_user)):
    """One file of the shared version, and only those that are shown."""
    with database() as conn:
        share = access.received(conn, share_id, current_user)
        row = conn.execute(f"SELECT * FROM pattern_revision_assets WHERE id=? AND revision_id=? AND role IN ({','.join('?' * len(access.PATTERN_ROLES))})",
                           (asset_id, share["revision_id"], *access.PATTERN_ROLES)).fetchone() if share["kind"] == "pattern" else None
    if not row:
        fail(404, "asset_not_found", "File not found")
    keep = row["media_type"].startswith("image/")
    if request.headers.get("if-none-match") == f'"{row["sha256"]}"':
        return _revalidated(request, row["sha256"], b"", row["media_type"], keep)
    return _revalidated(request, row["sha256"], revisions.read_asset(dict(row)), row["media_type"], keep)


def native(share_id: str, request: Request, current_user: dict = Depends(get_current_user)):
    """The written pattern the share passes on, as it was passed on. Asked again every time: after the share ended, nothing."""
    from app.native import transfers

    with database() as conn:
        share = access.received(conn, share_id, current_user)
        row = access.native_of(conn, share)
        found = conn.execute("SELECT sha256, size FROM native_projections WHERE sha256=?", (row["transfer_sha256"],)).fetchone() if row else None
        title = conn.execute("SELECT title FROM pattern_revisions WHERE id=?", (share["revision_id"],)).fetchone() if found else None
    if not found:
        fail(404, "native_not_found", "This share has no written pattern")
    return transfers.answer(request, found["sha256"], found["size"], f"{(title['title'] or 'pattern')[:80]}.stitch-native-transfer.json")


def picture(share_id: str, request: Request, current_user: dict = Depends(get_current_user)):
    """The picture of a shared item, if it was chosen to be shown."""
    with database() as conn:
        share = access.received(conn, share_id, current_user)
        name = ""
        if share["kind"] == "item" and "picture" in json.loads(share["fields_json"]):
            name = conn.execute("SELECT picture FROM inventory_items WHERE id=?", (share["item_id"],)).fetchone()["picture"]
    if not name or not pictures.NAME.fullmatch(name) or not (pictures.FOLDER / name).is_file():
        fail(404, "picture_not_found", "Picture not found")
    return _revalidated(request, name[:64], FileResponse(pictures.FOLDER / name, media_type="image/jpeg"), "image/jpeg")


def chart(share_id: str, chart_position: int, request: Request, current_user: dict = Depends(get_current_user)):
    from app.native import transfers
    position = chart_position
    with database() as conn:
        share = access.received(conn, share_id, current_user)
        row = next((row for row in access.charts_of(conn, share) if row['position'] == position), None)
    if row is None:
        fail(404, 'chart_not_found', 'This share has no such chart')
    return transfers.answer(request, row['sha256'], row['size'], f'chart-{position + 1}.stitch-chart-transfer.json')


def chart_preview(share_id: str, chart_position: int, request: Request, current_user: dict = Depends(get_current_user)):
    position = chart_position
    with database() as conn:
        share = access.received(conn, share_id, current_user)
        row = next((row for row in access.charts_of(conn, share) if row['position'] == position), None)
    if row is None:
        fail(404, 'chart_not_found', 'This share has no such chart')
    if request.headers.get('if-none-match') == f'"{row["preview_sha256"]}"':
        return _revalidated(request, row['preview_sha256'], b'', 'image/png')
    data = revisions.read_asset({'sha256': row['preview_sha256'], 'size': row['preview_size']})
    return _revalidated(request, row['preview_sha256'], data, 'image/png')


def remove(share_id: str, current_user: dict = Depends(get_current_user)):
    """The person it is shared with does not want it any more. Its owner sees that it ended."""
    with database(write=True) as conn:
        access.received(conn, share_id, current_user)
        conn.execute("UPDATE shares SET state='ended', ended_by='recipient', ended_at=? WHERE id=?", (now(), share_id))
        _log_user_action(conn, current_user, "share_removed", metadata={"share": share_id})
    return {"removed": share_id}
