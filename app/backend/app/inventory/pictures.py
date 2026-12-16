"""Pictures of lots. Every picture is drawn again by the server, whoever sent it.

That leaves out whatever else the file carried, such as the place where a photo was
taken. Files are named after their content, so the same picture is stored once.
"""
import hashlib
import io
import json
import os
import re
import time
import uuid
import warnings
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageOps

from app.core.paths import DATA_ROOT
from app.inventory.stock import fail

FOLDER = DATA_ROOT / "stock"
MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 60_000_000   # more than phones take
SIDE = 1600
KEEP = timedelta(days=1)
NAME = re.compile(r"[0-9a-f]{64}\.jpg")


def store(data: bytes) -> str:
    """The name of the stored copy. ValueError when this is not a usable picture."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)   # the limit below is stricter
            with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
                if image.width * image.height > MAX_PIXELS or min(image.size) < 8:
                    raise ValueError("The picture is too large or too small")
                image.draft("RGB", (SIDE, SIDE))
                image.load()
                image = ImageOps.exif_transpose(image)
                image.thumbnail((SIDE, SIDE))
                if image.mode != "RGB":
                    image = image.convert("RGBA")
                    paper = Image.new("RGB", image.size, "white")
                    paper.paste(image, mask=image.getchannel("A"))
                    image = paper
                buffer = io.BytesIO()
                image.save(buffer, "JPEG", quality=85)   # a new file without any of the old one's records
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("This is not a picture that can be read") from exc
    name = hashlib.sha256(buffer.getvalue()).hexdigest() + ".jpg"
    FOLDER.mkdir(mode=0o750, exist_ok=True)
    if (FOLDER / name).is_file():
        os.utime(FOLDER / name)
        return name
    staged = FOLDER / f"{uuid.uuid4().hex}.tmp"
    try:
        staged.write_bytes(buffer.getvalue())
        os.replace(staged, FOLDER / name)
    finally:
        staged.unlink(missing_ok=True)
    return name


def in_drafts(conn, user_id: str, name: str) -> bool:
    return any(name in json.loads(row["pictures_json"]).values()
               for row in conn.execute("SELECT pictures_json FROM product_drafts WHERE user_id=?", (user_id,)))


def choose(conn, user: dict, name, current: str = "") -> str:
    """A picture can be given to a lot by the person who has it in front of them."""
    if name in (None, ""):
        return ""
    if not isinstance(name, str) or (name != current and not (NAME.fullmatch(name) and in_drafts(conn, user["id"], name))):
        fail(410, "draft_expired", "This picture is no longer available. Choose it again.")
    return name


def clean_up(conn) -> None:
    """Forget what was looked at more than a day ago. Runs inside the caller's write transaction."""
    used = {row[0] for row in conn.execute("SELECT picture FROM inventory_items WHERE picture <> ''")}
    for row in conn.execute("SELECT pictures_json FROM product_drafts"):
        used.update(json.loads(row["pictures_json"]).values())
    conn.execute("DELETE FROM product_drafts WHERE created_at < ?", ((datetime.now(timezone.utc) - KEEP).isoformat(),))
    if FOLDER.is_dir():
        for path in FOLDER.iterdir():
            # A fresh file can belong to a request that has not written its record yet.
            if path.name not in used and path.stat().st_mtime < time.time() - KEEP.total_seconds():
                path.unlink(missing_ok=True)
