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
import warnings
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageOps

from app.core import assets
from app.core.database import database
from app.core.errors import fail
from app.core.paths import DATA_ROOT

FOLDER = DATA_ROOT / "stock"
MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 60_000_000   # more than phones take
MAX_KEPT_PIXELS = 100_000_000   # scans are larger
SIDE = 1600
KEEP = timedelta(days=1)
NAME = re.compile(r"[0-9a-f]{64}\.jpg")


def check(data: bytes, name: str = "") -> None:
    """For a picture that is kept exactly as it came: whether it can be read, and is not a small file that unpacks into a huge one."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)   # the limit below is stricter
            with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP", "MPO")) as image:
                if image.width * image.height > MAX_KEPT_PIXELS:
                    raise ValueError
                image.verify()
    except Exception:
        fail(400, "unreadable_file", f"This picture cannot be read: {name}".rstrip(": "), file=name)


def redraw(data: bytes, side: int = SIDE) -> tuple[bytes, tuple[int, int]]:
    """A new JPEG without any of the old file's records, and its width and height. ValueError when this is not a usable picture."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)   # the limit below is stricter
            with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
                if image.width * image.height > MAX_PIXELS or min(image.size) < 8:
                    raise ValueError("The picture is too large or too small")
                image.draft("RGB", (side, side))
                image.load()
                image = ImageOps.exif_transpose(image)
                image.thumbnail((side, side))
                if image.mode != "RGB":
                    image = image.convert("RGBA")
                    paper = Image.new("RGB", image.size, "white")
                    paper.paste(image, mask=image.getchannel("A"))
                    image = paper
                image.info = {}   # otherwise a comment in the old file is written into the new one
                buffer = io.BytesIO()
                image.save(buffer, "JPEG", quality=85)
                return buffer.getvalue(), image.size
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("This is not a picture that can be read") from exc


def store(data: bytes) -> str:
    """The name of the stored copy. ValueError when this is not a usable picture."""
    drawn, _ = redraw(data)
    name = hashlib.sha256(drawn).hexdigest() + ".jpg"
    FOLDER.mkdir(mode=0o750, exist_ok=True)
    with assets.PHOTOS:
        if (FOLDER / name).is_file():
            os.utime(FOLDER / name)   # fresh again for clean_up()
        else:
            assets.replace(FOLDER / name, drawn)
    return name


def oldest_draft() -> str:
    """Drafts from before this moment count as gone, also while their rows are still there."""
    return (datetime.now(timezone.utc) - KEEP).isoformat()


def in_drafts(conn, user_id: str, name: str) -> bool:
    return any(name in json.loads(row["pictures_json"]).values() for row in conn.execute(
        "SELECT pictures_json FROM product_drafts WHERE user_id=? AND created_at >= ?", (user_id, oldest_draft())))


def choose(conn, user: dict, name, current: str = "") -> str:
    """A picture can be given to a lot by the person who has it in front of them."""
    if name in (None, ""):
        return ""
    if not isinstance(name, str) or (name != current and not (NAME.fullmatch(name) and in_drafts(conn, user["id"], name))):
        fail(410, "draft_expired", "This picture is no longer available. Choose it again.")
    return name


def clean_up() -> None:
    """Forget what was looked at more than a day ago. Not inside a transaction: the lock comes first."""
    with assets.PHOTOS:
        with database(write=True) as conn:
            conn.execute("DELETE FROM product_drafts WHERE created_at < ?", (oldest_draft(),))
            used = {row[0] for row in conn.execute("SELECT picture FROM inventory_items WHERE picture <> ''")}
            for row in conn.execute("SELECT pictures_json FROM product_drafts"):
                used.update(json.loads(row["pictures_json"]).values())
        # From here on nobody can start using an unused file: that takes a draft, and a new draft
        # takes store(), which waits for this lock and then makes the file again.
        for path in FOLDER.iterdir() if FOLDER.is_dir() else ():
            # A fresh file can belong to a request that has not written its record yet.
            if path.name not in used and path.lstat().st_mtime < time.time() - KEEP.total_seconds():
                path.unlink(missing_ok=True)
