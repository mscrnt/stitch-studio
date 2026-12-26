"""Recipe file, image, PDF, thumbnail, and text-version handlers."""
from app.core.foundation import *
from app.auth.service import get_current_user, require_admin, _verify_token_param
import threading
import hmac
import functools
import asyncio
from starlette.background import BackgroundTask
from app.ai import chatgpt_connection as cg_connection
from app.core import assets, features
from app.inventory import pictures

GENERATED_PDF_MANIFEST = ".generated-pdf.json"
PDF_PAGES_DIR = "pdf-pages"
PDF_PAGES_MANIFEST = ".pdf-identity.json"
PDF_PAGES_DRAWN = 2   # 2: with fonts for Symbol and ZapfDingbats. Pages drawn before miss some marks of such PDFs.
MAX_IMAGE_PDF_PAGES = 80
MAX_IMAGE_PDF_SOURCE_PIXELS = 50_000_000
MAX_IMAGE_PDF_PIXELS = 80_000_000
MAX_ADD_IMAGE_FILES = 80
MAX_ADD_IMAGE_TOTAL_BYTES = 200 * 1024 * 1024
MAX_PDF_RENDER_PAGES = 200
MAX_PDF_RENDER_OUTPUT_BYTES = 500 * 1024 * 1024
MAX_PDF_RENDER_DECODED_PIXELS = 300_000_000
MAX_PDF_RENDER_TEMP_BYTES = 1024 * 1024 * 1024
MAX_PDF_RENDER_SECONDS = 120
IMAGE_PDF_CONVERSION_LOCK = assets.LIBRARY   # one lock for every change to these files


def _serialized_recipe_source_mutation(func):
    """Serialize source mutations with generated-PDF conversion/publication."""
    @functools.wraps(func)
    def wrapped(*args, **kwargs):
        with IMAGE_PDF_CONVERSION_LOCK:
            return func(*args, **kwargs)
    return wrapped


def _source_image_names(recipe_dir: Path, image_order_json: str = "") -> list[str]:
    """Return editable source images in their saved display order."""
    if not recipe_dir.exists():
        return []
    image_names = sorted(
        path.name
        for path in recipe_dir.iterdir()
        if path.is_file()
        and path.suffix.lower() in IMAGE_EXTS
        and path.name != "thumbnail.jpg"
    )
    if not image_order_json:
        return image_names
    try:
        saved_order = json.loads(image_order_json)
        if not isinstance(saved_order, list):
            return image_names
        existing = set(image_names)
        ordered = [name for name in saved_order if isinstance(name, str) and name in existing]
        ordered_set = set(ordered)
        ordered.extend(name for name in image_names if name not in ordered_set)
        return ordered
    except (TypeError, json.JSONDecodeError):
        return image_names


def _discover_pdf_pages(recipe_dir: Path) -> list[Path]:
    """Return only page artifacts bound to the current PDF identity."""
    with IMAGE_PDF_CONVERSION_LOCK:
        isolated_dir = recipe_dir / PDF_PAGES_DIR
        if isolated_dir.is_dir():
            if not _pdf_page_dir_matches_pdf(recipe_dir, isolated_dir):
                return []
            return sorted(isolated_dir.glob("page-*.jpg"))
        if not _pdf_page_dir_matches_pdf(recipe_dir, recipe_dir):
            return []
        return sorted(recipe_dir.glob("page-*.jpg"))


def _normalise_pdf_page(path: Path):
    from PIL import Image as PILImage, ImageOps

    try:
        with PILImage.open(path) as source:
            if source.width * source.height > MAX_IMAGE_PDF_SOURCE_PIXELS:
                raise ValueError(f"Could not read image {path.name}: source image is too large")
            source.draft("RGB", (2200, 3100))
            image = ImageOps.exif_transpose(source)
            if image.mode in {"RGBA", "LA"} or (image.mode == "P" and "transparency" in image.info):
                rgba = image.convert("RGBA")
                flattened = PILImage.new("RGB", rgba.size, "white")
                flattened.paste(rgba, mask=rgba.getchannel("A"))
                image = flattened
            else:
                image = image.convert("RGB")
            image.thumbnail((2200, 3100), PILImage.Resampling.LANCZOS)
            return image.copy()
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not read image {path.name}: {exc}") from exc


def _convert_images_to_pdf(recipe_dir: Path, image_names: list[str]) -> Path:
    """Build recipe.pdf atomically from ordered source images."""
    if not image_names:
        raise ValueError("No source images found")
    if len(image_names) > MAX_IMAGE_PDF_PAGES:
        raise ValueError(f"A PDF can contain at most {MAX_IMAGE_PDF_PAGES} pages")
    temp_pdf = recipe_dir / "recipe.pdf.tmp"
    final_pdf = recipe_dir / "recipe.pdf"
    pages = []
    total_pixels = 0
    try:
        for name in image_names:
            safe_name = Path(name).name
            if safe_name != name or Path(name).suffix.lower() not in IMAGE_EXTS:
                raise ValueError(f"Invalid image filename: {name}")
            path = recipe_dir / safe_name
            if not path.is_file():
                raise ValueError(f"Image not found: {safe_name}")
            page = _normalise_pdf_page(path)
            total_pixels += page.width * page.height
            if total_pixels > MAX_IMAGE_PDF_PIXELS:
                page.close()
                raise ValueError("Recipe images are too large to convert safely")
            pages.append(page)
        pages[0].save(
            temp_pdf,
            format="PDF",
            save_all=True,
            append_images=pages[1:],
            resolution=150,
            quality=92,
        )
        with temp_pdf.open("rb") as handle:
            os.fsync(handle.fileno())
        from pdf2image import pdfinfo_from_path
        page_count = int(pdfinfo_from_path(str(temp_pdf)).get("Pages", 0))
        if page_count != len(pages):
            raise ValueError(f"Generated PDF has {page_count} pages; expected {len(pages)}")
        os.replace(temp_pdf, final_pdf)
        return final_pdf
    except Exception:
        temp_pdf.unlink(missing_ok=True)
        raise
    finally:
        for page in pages:
            page.close()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _pdf_identity(pdf_path: Path) -> dict:
    stat = pdf_path.stat()
    return {"sha256": _file_sha256(pdf_path), "size": stat.st_size}


def _pdf_page_dir_matches_pdf(recipe_dir: Path, pages_dir: Path) -> bool:
    manifest = pages_dir / PDF_PAGES_MANIFEST
    pdf_path = recipe_dir / "recipe.pdf"
    if not manifest.is_file() or not pdf_path.is_file():
        return False
    try:
        expected = json.loads(manifest.read_text(encoding="utf-8"))
        if isinstance(expected, dict):
            expected.pop("drawn", None)
        return isinstance(expected, dict) and expected == _pdf_identity(pdf_path)
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return False


def pages_drawn_without_symbols(recipe_dir: Path) -> bool:
    pages = _discover_pdf_pages(recipe_dir)
    try:
        return bool(pages) and json.loads((pages[0].parent / PDF_PAGES_MANIFEST).read_text(encoding="utf-8")).get("drawn", 1) < PDF_PAGES_DRAWN
    except (OSError, ValueError):
        return False


def _generated_manifest_matches_pdf(recipe_dir: Path) -> bool:
    pdf_path = recipe_dir / "recipe.pdf"
    manifest_path = recipe_dir / GENERATED_PDF_MANIFEST
    if not pdf_path.is_file() or not manifest_path.is_file():
        return False
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        identity = payload.get("pdf_identity") if isinstance(payload, dict) else None
        if not isinstance(identity, dict):
            return False
        expected_hash = identity.get("sha256")
        expected_size = identity.get("size")
        if not isinstance(expected_hash, str) or len(expected_hash) != 64:
            return False
        if not isinstance(expected_size, int) or expected_size < 1:
            return False
        stat = pdf_path.stat()
        return stat.st_size == expected_size and hmac.compare_digest(_file_sha256(pdf_path), expected_hash)
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return False


def _remove_generated_pdf_unlocked(recipe_dir: Path) -> bool:
    if not _generated_manifest_matches_pdf(recipe_dir):
        return False
    manifest = recipe_dir / GENERATED_PDF_MANIFEST
    (recipe_dir / "recipe.pdf").unlink(missing_ok=True)
    manifest.unlink(missing_ok=True)
    shutil.rmtree(recipe_dir / PDF_PAGES_DIR, ignore_errors=True)
    return True


def _invalidate_generated_pdf(recipe_dir: Path) -> bool:
    """Remove stale derived PDF assets, but never remove a manually supplied PDF."""
    with IMAGE_PDF_CONVERSION_LOCK:
        return _remove_generated_pdf_unlocked(recipe_dir)


def _write_generated_pdf_manifest(recipe_dir: Path, image_names: list[str]) -> None:
    fingerprint = hashlib.sha256()
    for name in image_names:
        path = recipe_dir / name
        stat = path.stat()
        fingerprint.update(f"{name}:{stat.st_size}:{stat.st_mtime_ns}|".encode())
    payload = {
        "source_fingerprint": fingerprint.hexdigest(),
        "pdf_identity": _pdf_identity(recipe_dir / "recipe.pdf"),
        "images": image_names,
        "generated_at": datetime.utcnow().isoformat(),
    }
    temp = recipe_dir / f"{GENERATED_PDF_MANIFEST}.tmp"
    temp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(temp, recipe_dir / GENERATED_PDF_MANIFEST)


def _pdf_is_app_generated(recipe_dir: Path) -> bool:
    return _generated_manifest_matches_pdf(recipe_dir)


def _convert_pdf_to_pages(recipe_dir: Path):
    """Convert recipe.pdf to page-001.jpg, page-002.jpg, etc.
    Poppler writes directly into a staging directory so multi-page PDFs are not
    retained as a large list of decoded images in backend memory."""
    with IMAGE_PDF_CONVERSION_LOCK:
        return _convert_pdf_to_pages_unlocked(recipe_dir)


def _convert_pdf_to_pages_unlocked(recipe_dir: Path):
    pdf_path = recipe_dir / "recipe.pdf"
    if not pdf_path.exists():
        return []
    source_identity = _pdf_identity(pdf_path)
    temp_dir = None
    old_output = None
    try:
        from pdf2image import convert_from_path, pdfinfo_from_path
        output_dir = recipe_dir / PDF_PAGES_DIR
        page_count = int(pdfinfo_from_path(str(pdf_path)).get("Pages", 0))
        if page_count < 1 or page_count > MAX_PDF_RENDER_PAGES:
            return []
        temp_dir = recipe_dir / f".{PDF_PAGES_DIR}-{uuid.uuid4().hex}.tmp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        rendered_paths = convert_from_path(
            str(pdf_path),
            dpi=180,
            fmt="jpeg",
            jpegopt={"quality": 90},
            output_folder=str(temp_dir),
            output_file="rendered",
            paths_only=True,
            thread_count=1,
            timeout=MAX_PDF_RENDER_SECONDS,
        )
        for i, rendered_path in enumerate(rendered_paths):
            out = temp_dir / f"page-{i+1:03d}.jpg"
            os.replace(rendered_path, out)
            with out.open("rb") as f:
                f.flush()
                os.fsync(f.fileno())
        # Retry pages that are suspiciously small — indicates a blank render
        # from a poppler font-cache miss on first conversion.
        blank = [i+1 for i in range(len(rendered_paths)) if (temp_dir / f"page-{i+1:03d}.jpg").stat().st_size < 10_000]
        for page_num in blank:
            retry = convert_from_path(
                str(pdf_path), dpi=250, first_page=page_num, last_page=page_num,
                fmt="jpeg", timeout=MAX_PDF_RENDER_SECONDS,
            )
            if retry:
                out = temp_dir / f"page-{page_num:03d}.jpg"
                with open(str(out), "wb") as f:
                    retry[0].save(f, "JPEG", quality=90)
                    f.flush()
                    os.fsync(f.fileno())
        temp_bytes = sum(path.stat().st_size for path in temp_dir.iterdir() if path.is_file())
        output_bytes = sum(path.stat().st_size for path in temp_dir.glob("page-*.jpg"))
        decoded_pixels = 0
        from PIL import Image as PILImage
        for page_path in temp_dir.glob("page-*.jpg"):
            with PILImage.open(page_path) as image:
                decoded_pixels += image.width * image.height
        if (
            temp_bytes > MAX_PDF_RENDER_TEMP_BYTES
            or output_bytes > MAX_PDF_RENDER_OUTPUT_BYTES
            or decoded_pixels > MAX_PDF_RENDER_DECODED_PIXELS
        ):
            raise ValueError("Rendered PDF pages exceed resource limits")
        if not pdf_path.is_file() or _pdf_identity(pdf_path) != source_identity:
            raise RuntimeError("PDF changed while pages were being rendered")
        (temp_dir / PDF_PAGES_MANIFEST).write_text(json.dumps({**source_identity, "drawn": PDF_PAGES_DRAWN}), encoding="utf-8")
        old_output = recipe_dir / f".{PDF_PAGES_DIR}-{uuid.uuid4().hex}.old"
        if output_dir.exists():
            os.replace(output_dir, old_output)
        os.replace(temp_dir, output_dir)
        shutil.rmtree(old_output, ignore_errors=True)
        print(f"PDF converted: {len(rendered_paths)} pages → {output_dir}")
        return sorted(output_dir.glob("page-*.jpg"))
    except Exception as e:
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)
        if old_output is not None and old_output.exists() and not (recipe_dir / PDF_PAGES_DIR).exists():
            os.replace(old_output, recipe_dir / PDF_PAGES_DIR)
        print(f"PDF conversion failed: {e}")
        return []


def _pdf_pages_signature(path: Path) -> list[tuple[str, int]]:
    if not path.is_dir():
        return []
    return [(page.name, page.stat().st_size) for page in sorted(path.glob("page-*.jpg"))]


def _create_generated_pdf_backup(recipe_dir: Path) -> Optional[Path]:
    """Create and verify a complete backup before exposing it to rollback code."""
    if not _pdf_is_app_generated(recipe_dir):
        return None
    staging = recipe_dir / f".pdf-conversion-backup-{uuid.uuid4().hex}.tmp"
    backup = recipe_dir / staging.name.removesuffix(".tmp")
    try:
        staging.mkdir()
        shutil.copy2(recipe_dir / "recipe.pdf", staging / "recipe.pdf")
        shutil.copy2(recipe_dir / GENERATED_PDF_MANIFEST, staging / GENERATED_PDF_MANIFEST)
        pages = recipe_dir / PDF_PAGES_DIR
        if pages.is_dir():
            shutil.copytree(pages, staging / PDF_PAGES_DIR)
        if not _generated_manifest_matches_pdf(staging):
            raise RuntimeError("Generated PDF backup identity verification failed")
        if _pdf_pages_signature(pages) != _pdf_pages_signature(staging / PDF_PAGES_DIR):
            raise RuntimeError("Generated PDF page backup verification failed")
        if pages.is_dir() and not _pdf_page_dir_matches_pdf(staging, staging / PDF_PAGES_DIR):
            raise RuntimeError("Generated PDF page identity backup verification failed")
        os.replace(staging, backup)
        return backup
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def _restore_generated_pdf_backup(recipe_dir: Path, backup: Path) -> bool:
    """Restore from a verified staging copy; retain backup on any failure."""
    staging = recipe_dir / f".pdf-conversion-restore-{uuid.uuid4().hex}.tmp"
    old_pages = recipe_dir / f".{PDF_PAGES_DIR}-{uuid.uuid4().hex}.restore-old"
    try:
        shutil.copytree(backup, staging)
        if not _generated_manifest_matches_pdf(staging):
            raise RuntimeError("Generated PDF restore identity verification failed")
        expected_pages = _pdf_pages_signature(staging / PDF_PAGES_DIR)
        os.replace(staging / "recipe.pdf", recipe_dir / "recipe.pdf")
        os.replace(staging / GENERATED_PDF_MANIFEST, recipe_dir / GENERATED_PDF_MANIFEST)
        output_pages = recipe_dir / PDF_PAGES_DIR
        if output_pages.exists():
            os.replace(output_pages, old_pages)
        if (staging / PDF_PAGES_DIR).is_dir():
            os.replace(staging / PDF_PAGES_DIR, output_pages)
        if not _generated_manifest_matches_pdf(recipe_dir):
            raise RuntimeError("Restored generated PDF identity does not match")
        if expected_pages != _pdf_pages_signature(output_pages):
            raise RuntimeError("Restored generated PDF pages do not match")
        if output_pages.is_dir() and not _pdf_page_dir_matches_pdf(recipe_dir, output_pages):
            raise RuntimeError("Restored generated PDF page identity does not match")
        shutil.rmtree(old_pages, ignore_errors=True)
        shutil.rmtree(staging, ignore_errors=True)
        return True
    except Exception as exc:
        # A restore spans three filesystem entries and cannot be published as
        # one atomic rename. If any publication step fails, expose none of the
        # set rather than a PDF, manifest, and pages from different identities.
        (recipe_dir / "recipe.pdf").unlink(missing_ok=True)
        (recipe_dir / GENERATED_PDF_MANIFEST).unlink(missing_ok=True)
        shutil.rmtree(recipe_dir / PDF_PAGES_DIR, ignore_errors=True)
        shutil.rmtree(old_pages, ignore_errors=True)
        shutil.rmtree(staging, ignore_errors=True)
        print(f"Generated PDF rollback backup retained at {backup}: {exc}")
        return False


def _rollback_generated_pdf_conversion(recipe_dir: Path, backup: Optional[Path]) -> None:
    if backup is not None:
        if _restore_generated_pdf_backup(recipe_dir, backup):
            shutil.rmtree(backup, ignore_errors=True)
        return
    (recipe_dir / "recipe.pdf").unlink(missing_ok=True)
    (recipe_dir / GENERATED_PDF_MANIFEST).unlink(missing_ok=True)
    shutil.rmtree(recipe_dir / PDF_PAGES_DIR, ignore_errors=True)


def _cover_jpeg(img, side: int, quality: int) -> bytes:
    img = img.convert("RGB")             # strip alpha so JPEG save works
    img.thumbnail((side, side))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=quality)
    return out.getvalue()


def _draw_thumbnail(recipe_dir: Path, file_type: str) -> Optional[bytes]:
    """The cover drawn from the first page or picture, in memory; None when there is nothing to draw it from."""
    try:
        if file_type == "pdf":
            from pdf2image import convert_from_path
            pdf = next(recipe_dir.glob("*.pdf"), None)
            if pdf:
                pages = convert_from_path(str(pdf), first_page=1, last_page=1, dpi=150)
                if pages:
                    return _cover_jpeg(pages[0], 400, 85)
        else:
            # Use iterdir + suffix.lower() so files with uppercase extensions
            # (e.g. .JPG, .PNG from cameras/scanners) are found on Linux where
            # glob() is case-sensitive.
            all_images = sorted(
                f for f in recipe_dir.iterdir()
                if f.is_file() and f.suffix.lower() in IMAGE_EXTS and f.name != "thumbnail.jpg"
            )
            candidates = all_images[:1]
            if candidates:
                    from PIL import Image, ImageOps
                    img = Image.open(candidates[0])
                    img = ImageOps.exif_transpose(img)  # honour camera rotation metadata
                    return _cover_jpeg(img, 400, 85)
    except Exception as e:
        print(f"Thumbnail generation failed: {e}")
    return None


def _generate_thumbnail(recipe_dir: Path, file_type: str) -> str:
    """The cover of a pattern being made. Nobody has seen it yet, so there is no version to raise (see _store_cover).

    Its callers hold the source lock, not the library lock that assets.replace asks for: nobody else can reach a folder
    that was only just made."""
    picture = _draw_thumbnail(recipe_dir, file_type)
    if picture is None:
        return ""
    assets.replace(recipe_dir / "thumbnail.jpg", picture)
    return "thumbnail.jpg"


# ST-195: a changed cover gets its new version saved before its file is replaced, never after. A version that could not
# be saved leaves the old file, so no browser keeps an old picture under the current version; a file that could not be
# written leaves a version too many, which costs one download. Between the two, the new version is not kept by browsers
# (get_thumbnail), so the old picture is never kept under it. One server process (serve.py), so a set in memory is seen
# by every request, and the library lock lets one change of a pattern's files run at a time.
_COVERS_CHANGING: set[str] = set()


def _store_cover(conn, recipe_id: str, picture: Optional[bytes], must: bool = False) -> Optional[int]:
    """Make `picture` the cover, committing what `conn` has open with its new version. Without a picture, only commits.

    Returns the new version. A file that could not be written is only printed, as before, unless `must`."""
    if picture is None:
        conn.commit()
        return None
    thumb = DATA_DIR / recipe_id / "thumbnail.jpg"
    there = thumb.is_file()   # a cover recorded only once its file is there: else a card shows a broken picture
    _COVERS_CHANGING.add(recipe_id)
    try:
        recorded = ", thumbnail_path='thumbnail.jpg'" if there else ""
        conn.execute(f"UPDATE recipes SET thumbnail_version=thumbnail_version+1{recorded} WHERE id=?", (recipe_id,))
        row = conn.execute("SELECT thumbnail_version FROM recipes WHERE id=?", (recipe_id,)).fetchone()
        conn.commit()
        try:
            assets.replace(thumb, picture)
        except Exception as e:
            if must:
                raise
            print(f"Thumbnail generation failed: {e}")
        else:
            if not there:
                conn.execute("UPDATE recipes SET thumbnail_path='thumbnail.jpg' WHERE id=?", (recipe_id,))
                conn.commit()
    finally:
        _COVERS_CHANGING.discard(recipe_id)
    return row["thumbnail_version"] if row else None



def _image_file_for_recipe(recipe_id: str, filename: str) -> tuple[Path, str]:
    safe_name = Path(filename).name
    if not safe_name or Path(safe_name).suffix.lower() not in IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="Invalid image filename")
    path = DATA_DIR / recipe_id / safe_name
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="Image not found")
    return path, safe_name


def _ensure_image_recipe(recipe_id: str, conn) -> sqlite3.Row:
    recipe = conn.execute("SELECT * FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    if not recipe:
        raise HTTPException(status_code=404, detail="Recipe not found")
    if recipe["file_type"] != "images":
        raise HTTPException(status_code=400, detail="Recipe is not an image-type recipe")
    return recipe



# ST-193: a thumbnail asked for under its current version (?v=) is kept by the browser for a day without asking again.
# Every change of the picture raises the version, before the new file is put in place (_store_cover), so a changed
# picture has a new address. A day, not a year: a restored backup can bring an older version number back, and a day
# mends that.
THUMBNAIL_KEPT = "private, max-age=86400"


def get_thumbnail(recipe_id: str, request: Request, token: Optional[str] = None, v: Optional[str] = None):
    _verify_token_param(request, token)
    thumb = DATA_DIR / recipe_id / "thumbnail.jpg"
    if thumb.exists():
        # Otherwise no-cache: the browser revalidates first, and FileResponse's ETag/Last-Modified make that a fast 304
        # when the file has not changed, so a newly set cover is picked up at once.
        kept = False
        if v is not None and v.isdigit():
            conn = get_db()
            try:
                row = conn.execute("SELECT thumbnail_version FROM recipes WHERE id=?", (recipe_id,)).fetchone()
            finally:
                conn.close()
            # The version first, then whether it is still changing: a new version is only seen once it is marked.
            kept = bool(row) and str(row["thumbnail_version"]) == v and recipe_id not in _COVERS_CHANGING
        return FileResponse(
            str(thumb),
            media_type="image/jpeg",
            headers={"Cache-Control": THUMBNAIL_KEPT if kept else "no-cache"},
        )
    raise HTTPException(status_code=404, detail="Thumbnail not found")


def _pdf_snapshot_response(pdf_path: Path, media_type: str, headers: Optional[dict] = None) -> FileResponse:
    """Serve an immutable PDF copy so lazy response reads cannot race replacement."""
    snapshot_dir = None
    try:
        with IMAGE_PDF_CONVERSION_LOCK:
            if not pdf_path.is_file():
                raise HTTPException(status_code=404, detail="PDF not found")
            snapshot_dir = Path(tempfile.mkdtemp(prefix="knitting-pdf-download-"))
            snapshot = snapshot_dir / "recipe.pdf"
            shutil.copy2(pdf_path, snapshot)
        return FileResponse(
            str(snapshot),
            media_type=media_type,
            headers=headers,
            background=BackgroundTask(shutil.rmtree, snapshot_dir, ignore_errors=True),
        )
    except Exception:
        if snapshot_dir is not None:
            shutil.rmtree(snapshot_dir, ignore_errors=True)
        raise


def get_pdf(recipe_id: str, request: Request, token: Optional[str] = None):
    _verify_token_param(request, token)
    pdf = DATA_DIR / recipe_id / "recipe.pdf"
    return _pdf_snapshot_response(pdf, media_type="application/pdf")


def get_image(recipe_id: str, filename: str, request: Request, token: Optional[str] = None):
    _verify_token_param(request, token)
    safe = Path(filename).name          # strip any path traversal attempt
    path = DATA_DIR / recipe_id / safe
    if path.suffix.lower() in IMAGE_EXTS and path.is_file():   # nothing else in the folder is a picture
        return FileResponse(str(path))
    raise HTTPException(status_code=404, detail="Image not found")


def get_pdf_pages(recipe_id: str, current_user: dict = Depends(get_current_user)):
    pages = _discover_pdf_pages(DATA_DIR / recipe_id)
    return {"pages": [p.name for p in pages]}


def convert_pdf(recipe_id: str, current_user: dict = Depends(get_current_user)):
    """Manually trigger PDF-to-pages conversion (for recipes uploaded before this feature)."""
    recipe_dir = DATA_DIR / recipe_id
    if not (recipe_dir / "recipe.pdf").exists():
        raise HTTPException(status_code=404, detail="No PDF found for this recipe")
    _convert_pdf_to_pages(recipe_dir)
    pages = _discover_pdf_pages(recipe_dir)
    return {"pages": [p.name for p in pages]}


def convert_images_to_pdf(recipe_id: str, current_user: dict = Depends(get_current_user)):
    """Create a non-destructive PDF from an image recipe's saved page order."""
    conn = get_db()
    lock_acquired = False
    conversion_started = False
    backup_dir = None
    recipe_dir = DATA_DIR / recipe_id
    try:
        lock_acquired = IMAGE_PDF_CONVERSION_LOCK.acquire(blocking=False)
        if not lock_acquired:
            raise HTTPException(status_code=429, detail="Another image-to-PDF conversion is already running")

        row = conn.execute("SELECT * FROM recipes WHERE id=?", (recipe_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Recipe not found")
        if row["file_type"] != "images":
            raise HTTPException(status_code=400, detail="Recipe is not image-based")
        image_names = _source_image_names(recipe_dir, row["image_order"] or "")
        if not image_names:
            raise HTTPException(status_code=400, detail="No source images found")

        if (recipe_dir / "recipe.pdf").is_file() and not _pdf_is_app_generated(recipe_dir):
            raise HTTPException(status_code=409, detail="This recipe has a manually supplied PDF that will not be overwritten")
        backup_dir = _create_generated_pdf_backup(recipe_dir)

        conversion_started = True
        try:
            _convert_images_to_pdf(recipe_dir, image_names)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        pages = _convert_pdf_to_pages(recipe_dir)
        if len(pages) != len(image_names):
            raise RuntimeError("Could not render every generated PDF page")
        _write_generated_pdf_manifest(recipe_dir, image_names)
        from app.recipes.repository import _get_recipe_full
        recipe = _get_recipe_full(recipe_id, conn, current_user)
        if backup_dir is not None:
            shutil.rmtree(backup_dir, ignore_errors=True)
            backup_dir = None
        return {"status": "converted", "recipe": recipe, "pages": [p.name for p in pages]}
    except HTTPException:
        if conversion_started:
            _rollback_generated_pdf_conversion(recipe_dir, backup_dir)
            backup_dir = None
        raise
    except Exception as exc:
        if conversion_started:
            _rollback_generated_pdf_conversion(recipe_dir, backup_dir)
            backup_dir = None
        print(f"Image-to-PDF conversion failed for {recipe_id}: {exc}")
        raise HTTPException(status_code=500, detail="PDF conversion failed")
    finally:
        if lock_acquired:
            IMAGE_PDF_CONVERSION_LOCK.release()
        conn.close()


def _recipes_auto_convert_enabled(conn) -> bool:
    row = conn.execute("SELECT value FROM app_settings WHERE key='recipes_auto_convert_to_pdf'").fetchone()
    return bool(row) and (row["value"] or "").lower() == "true"


def _auto_convert_images_to_pdf(recipe_id: str, current_user: dict) -> None:
    """Best-effort background auto-conversion — must never raise into BackgroundTasks."""
    try:
        convert_images_to_pdf(recipe_id, current_user)
    except HTTPException as exc:
        print(f"Auto-convert skipped for {recipe_id}: {exc.detail}")
    except Exception as exc:
        print(f"Auto-convert failed for {recipe_id}: {exc}")


def finalize_recipe_upload(recipe_id: str, background_tasks: BackgroundTasks, current_user: dict = Depends(get_current_user)):
    """Called once the post-upload image review/edit step is done. If the
    admin-configured auto-convert setting is enabled, queues a best-effort
    image-to-PDF conversion; otherwise this is a cheap no-op."""
    conn = get_db()
    try:
        if not _recipes_auto_convert_enabled(conn):
            return {"queued": False}
        row = conn.execute("SELECT file_type FROM recipes WHERE id=?", (recipe_id,)).fetchone()
        if not row or row["file_type"] != "images":
            return {"queued": False}
        if (DATA_DIR / recipe_id / "recipe.pdf").is_file():
            return {"queued": False}
    finally:
        conn.close()
    background_tasks.add_task(_auto_convert_images_to_pdf, recipe_id, current_user)
    return {"queued": True}


def _read_pdf_page_bytes(recipe_dir: Path, filename: str) -> Optional[bytes]:
    safe = Path(filename).name
    if not (safe.startswith("page-") and safe.endswith(".jpg")):
        return None
    with IMAGE_PDF_CONVERSION_LOCK:
        pages_dir = recipe_dir / PDF_PAGES_DIR
        if pages_dir.is_dir():
            if not _pdf_page_dir_matches_pdf(recipe_dir, pages_dir):
                return None
            path = pages_dir / safe
        else:
            path = recipe_dir / safe
        return path.read_bytes() if path.is_file() else None


def get_pdf_page_image(recipe_id: str, filename: str, request: Request, token: Optional[str] = None):
    _verify_token_param(request, token)
    page_data = _read_pdf_page_bytes(DATA_DIR / recipe_id, filename)
    if page_data is not None:
        return Response(content=page_data, media_type="image/jpeg")
    raise HTTPException(status_code=404, detail="Page not found")


@_serialized_recipe_source_mutation
def set_thumbnail(recipe_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Set a custom thumbnail from a specific PDF page or image file."""
    conn = get_db()
    row = conn.execute("SELECT file_type FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Recipe not found")

    source   = data.get("source", "")   # "pdf_page" or "image"
    filename = Path(data.get("filename", "")).name  # sanitise — strip any path traversal

    recipe_dir = DATA_DIR / recipe_id
    src_path = recipe_dir / filename
    page_data = None
    if source == "pdf_page":
        page_data = _read_pdf_page_bytes(recipe_dir, filename)

    # Validate: file must exist in the recipe dir
    if source == "pdf_page" and page_data is None:
        raise HTTPException(status_code=400, detail="File not found in this recipe")
    if source != "pdf_page" and (not src_path.exists() or not src_path.is_file()):
        raise HTTPException(status_code=400, detail="File not found in this recipe")

    # For PDF pages, filename must match page-NNN.jpg pattern
    if source == "pdf_page" and not (filename.startswith("page-") and filename.endswith(".jpg")):
        raise HTTPException(status_code=400, detail="Invalid PDF page filename")

    # For images, extension must be an allowed image type
    if source == "image" and Path(filename).suffix.lower() not in IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="Invalid image file")

    try:
        from PIL import Image, ImageOps
        img = Image.open(io.BytesIO(page_data) if page_data is not None else str(src_path))
        img = ImageOps.exif_transpose(img)  # honour camera rotation metadata
        picture = _cover_jpeg(img, 600, 88)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Thumbnail generation failed: {e}")

    # A new version first, then the file, so clients with a cached old thumbnail see a different URL (_store_cover).
    conn2 = get_db()
    try:
        new_version = _store_cover(conn2, recipe_id, picture, must=True)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Thumbnail generation failed: {e}")
    finally:
        conn2.close()

    return {"message": "Thumbnail updated", "thumbnail_version": new_version}


@_serialized_recipe_source_mutation
def set_image_order(recipe_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Save a custom display order for image-type recipes."""
    order = data.get("order", [])
    if not isinstance(order, list) or not all(isinstance(n, str) for n in order):
        raise HTTPException(status_code=400, detail="order must be a list of strings")
    conn = get_db()
    if not conn.execute("SELECT id FROM recipes WHERE id=?", (recipe_id,)).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Recipe not found")
    order = [name for name in order if Path(name).name == name and (DATA_DIR / recipe_id / name).is_file()]   # records name only files that are there
    conn.execute("UPDATE recipes SET image_order=? WHERE id=?", (json.dumps(order), recipe_id))
    conn.commit()
    conn.close()
    pdf_invalidated = _invalidate_generated_pdf(DATA_DIR / recipe_id)
    return {"status": "ok", "order": order, "pdf_invalidated": pdf_invalidated}


@_serialized_recipe_source_mutation
def delete_recipe_image(recipe_id: str, filename: str, current_user: dict = Depends(get_current_user)):
    """Delete a single image from an image-type recipe, update order, clear annotations, regenerate thumbnail."""
    safe_name = Path(filename).name  # strip any path traversal
    if not safe_name or Path(safe_name).suffix.lower() not in IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="Invalid image filename")

    img_path = DATA_DIR / recipe_id / safe_name
    if not img_path.exists():
        raise HTTPException(status_code=404, detail="Image not found")

    conn = get_db()
    try:
        recipe = _ensure_image_recipe(recipe_id, conn)
        # First make sure that the file as it arrived is recorded for good. If that fails, nothing has been touched;
        # if the server stops afterwards, the original is still found.
        _keep_originals(conn, recipe_id)
        conn.commit()
        recipe_dir = DATA_DIR / recipe_id
        pdf_invalidated = _invalidate_generated_pdf(recipe_dir)
        img_path.unlink(missing_ok=True)

        # Remove from image_order if present
        if recipe["image_order"]:
            try:
                new_order = [n for n in json.loads(recipe["image_order"]) if n != safe_name]
                conn.execute("UPDATE recipes SET image_order=? WHERE id=?", (json.dumps(new_order), recipe_id))
            except (TypeError, ValueError):
                pass
        conn.execute("DELETE FROM annotations WHERE recipe_id=? AND page_key=?", (recipe_id, safe_name))

        # Regenerate thumbnail from whatever images remain
        new_version = _store_cover(conn, recipe_id, _draw_thumbnail(recipe_dir, "images"))
    finally:
        conn.close()
    return {"status": "deleted", "filename": safe_name, "thumbnail_version": new_version, "pdf_invalidated": pdf_invalidated}


IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


def safe_file_name(filename: str, taken: set[str]) -> str:
    """A name for the working copy that no other file of this pattern has or had. Adds it to `taken`."""
    path = Path(filename.replace("\\", "/"))
    extension = path.suffix.lower()
    stem = re.sub(r"[^\w .()-]", "_", path.stem.lower()).strip(" .")[:80] or "image"
    if stem.startswith(("thumbnail", "page-")):   # names the app uses for its own pictures
        stem = f"image-{stem}"
    name, number = f"{stem}{extension}", 1
    while name in taken:
        number += 1
        name = f"{stem}-{number}{extension}"
    taken.add(name)
    return name


def _keep_originals(conn, recipe_id: str) -> None:
    from app.recipes import originals

    originals.ensure(conn, recipe_id)


def _commit_added_images(recipe_id: str, uploads: list[tuple[str, bytes]], current_user: dict):
    """Commit validated uploads in a worker thread under the conversion lock."""
    with IMAGE_PDF_CONVERSION_LOCK:
        conn = get_db()
        try:
            row = conn.execute("SELECT * FROM recipes WHERE id=?", (recipe_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Recipe not found")
            recipe = dict(row)
            if recipe["file_type"] != "images":
                raise HTTPException(status_code=400, detail="Recipe is not an image-type recipe")

            recipe_dir = DATA_DIR / recipe_id
            # The order shown so far, also when nobody ever saved one: new pages go behind it.
            existing_order = _source_image_names(recipe_dir, recipe.get("image_order") or "")
            _keep_originals(conn, recipe_id)

            from app.recipes import originals, search

            taken = {path.name for path in recipe_dir.iterdir()} | {item["stored_as"] for item in originals.listed(conn, recipe_id)}
            added, arrived = [], []
            for filename, file_data in uploads:
                dest = safe_file_name(filename, taken)
                with open(recipe_dir / dest, "wb") as handle:
                    handle.write(file_data)
                added.append(dest)
                arrived.append({"kind": "image", "filename": Path(filename).name[:200], "stored_as": dest, "data": file_data,
                                "media_type": IMAGE_TYPES[Path(dest).suffix]})
            originals.add(conn, recipe_id, arrived, "upload", user_id=current_user["id"])
            search.update(conn, recipe_id)

            _remove_generated_pdf_unlocked(recipe_dir)
            new_order = existing_order + added
            picture = _draw_thumbnail(recipe_dir, "images")
            conn.execute("UPDATE recipes SET image_order=? WHERE id=?", (json.dumps(new_order), recipe_id))
            _store_cover(conn, recipe_id, picture)
            from app.recipes.repository import _get_recipe_full
            return _get_recipe_full(recipe_id, conn, current_user)
        finally:
            conn.close()


async def add_images_to_recipe(
    recipe_id: str,
    files: List[UploadFile] = File(...),
    current_user: dict = Depends(get_current_user)
):
    """Append a bounded batch of image files to an existing image recipe."""
    if len(files) > MAX_ADD_IMAGE_FILES:
        raise HTTPException(status_code=413, detail=f"Too many image files; maximum is {MAX_ADD_IMAGE_FILES}")

    uploads = []
    total_bytes = 0
    for upload in files:
        filename = upload.filename or ""
        ext = Path(filename).suffix.lower()
        if ext not in IMAGE_EXTS:
            continue
        file_data = await upload.read(MAX_IMAGE_BYTES + 1)
        if len(file_data) > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail=f"File too large: {filename}")
        total_bytes += len(file_data)
        if total_bytes > MAX_ADD_IMAGE_TOTAL_BYTES:
            raise HTTPException(status_code=413, detail="Combined image total upload size is too large")
        if not _validate_file_magic(file_data, ext):
            raise HTTPException(status_code=400, detail=f"File content does not match extension: {filename}")
        await asyncio.to_thread(pictures.check, file_data, filename)
        uploads.append((filename, file_data))

    if not uploads:
        raise HTTPException(status_code=400, detail="No valid image files were uploaded")

    # Lock acquisition and all synchronous filesystem/SQLite work run off-loop.
    return await asyncio.to_thread(_commit_added_images, recipe_id, uploads, current_user)


def _record_originals(recipe_id: str) -> None:
    """For routes that change a file first and open the database afterwards."""
    conn = get_db()
    try:
        _keep_originals(conn, recipe_id)
        conn.commit()
    finally:
        conn.close()


@_serialized_recipe_source_mutation
def rotate_image(recipe_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Rotate a single image 90° CW or CCW in place, then regenerate the thumbnail."""
    filename  = Path(data.get("filename", "")).name   # strip any path traversal
    direction = data.get("direction", "cw")           # "cw" or "ccw"

    if not filename or Path(filename).suffix.lower() not in IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="Invalid image filename")

    img_path = DATA_DIR / recipe_id / filename
    if not img_path.exists():
        raise HTTPException(status_code=404, detail="Image not found")
    _record_originals(recipe_id)

    try:
        from PIL import Image as PILImage, ImageOps
        img = PILImage.open(str(img_path))
        img = ImageOps.exif_transpose(img)   # normalise EXIF rotation first
        img = img.convert("RGB")
        # PIL rotate(): positive = CCW; use transpose for lossless 90° steps
        if direction == "cw":
            img = img.transpose(PILImage.ROTATE_270)
        else:
            img = img.transpose(PILImage.ROTATE_90)
        _save_jpeg(img, img_path)
        pdf_invalidated = _invalidate_generated_pdf(DATA_DIR / recipe_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Rotation failed: {e}")

    conn = get_db()
    try:
        # Annotations for this image will be misaligned after rotation — clear them
        conn.execute("DELETE FROM annotations WHERE recipe_id=? AND page_key=?", (recipe_id, filename))
        # Regenerate thumbnail (picks first image alphabetically; harmless if unchanged)
        new_version = _store_cover(conn, recipe_id, _draw_thumbnail(DATA_DIR / recipe_id, "images"))
    finally:
        conn.close()
    return {"status": "rotated", "filename": filename, "thumbnail_version": new_version, "pdf_invalidated": pdf_invalidated}


@_serialized_recipe_source_mutation
def crop_recipe_image(recipe_id: str, filename: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Perspective-correct crop a single image using 4 corner points, then regenerate the thumbnail.

    points: [[x0,y0],[x1,y1],[x2,y2],[x3,y3]] = TL, TR, BR, BL (in original image pixels).
    """
    import math
    filename = Path(filename).name  # strip any path traversal

    if not filename or Path(filename).suffix.lower() not in IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="Invalid image filename")

    img_path = DATA_DIR / recipe_id / filename
    if not img_path.exists():
        raise HTTPException(status_code=404, detail="Image not found")

    points = data.get("points", [])
    if len(points) != 4:
        raise HTTPException(status_code=400, detail="Exactly 4 points required")

    try:
        tl, tr, br, bl = [(float(p[0]), float(p[1])) for p in points]
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid point coordinates")
    _record_originals(recipe_id)

    try:
        from PIL import Image as PILImage, ImageOps

        img = PILImage.open(str(img_path))
        img = ImageOps.exif_transpose(img)  # normalise EXIF rotation first
        img = img.convert("RGB")

        # Compute output dimensions as average of opposite edge lengths
        def dist(a, b):
            return math.sqrt((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2)

        out_w = int((dist(tl, tr) + dist(bl, br)) / 2)
        out_h = int((dist(tl, bl) + dist(tr, br)) / 2)
        out_w = max(1, out_w)
        out_h = max(1, out_h)

        # PIL QUAD transform: maps src quadrilateral → rectangular output
        # data order for QUAD: upper-left, lower-left, lower-right, upper-right (src coords)
        quad_data = (tl[0], tl[1], bl[0], bl[1], br[0], br[1], tr[0], tr[1])
        result = img.transform((out_w, out_h), PILImage.QUAD, quad_data, PILImage.BICUBIC)
        _save_jpeg(result, img_path)
        pdf_invalidated = _invalidate_generated_pdf(DATA_DIR / recipe_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Crop failed: {e}")

    conn = get_db()
    try:
        # Annotations for this image will be misaligned after crop — clear them
        conn.execute("DELETE FROM annotations WHERE recipe_id=? AND page_key=?", (recipe_id, filename))
        # Regenerate thumbnail
        new_version = _store_cover(conn, recipe_id, _draw_thumbnail(DATA_DIR / recipe_id, "images"))
    finally:
        conn.close()
    return {"status": "cropped", "filename": filename, "thumbnail_version": new_version, "pdf_invalidated": pdf_invalidated}


@_serialized_recipe_source_mutation
def adjust_recipe_image(recipe_id: str, filename: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Apply non-geometric image quality adjustments and keep an original backup."""
    img_path, safe_name = _image_file_for_recipe(recipe_id, filename)
    conn = get_db()
    try:
        _ensure_image_recipe(recipe_id, conn)
    except HTTPException:
        conn.close()
        raise

    brightness = _clamped_float(data.get("brightness"), 0, -100, 100)
    contrast   = _clamped_float(data.get("contrast"), 0, -100, 100)
    gamma      = _clamped_float(data.get("gamma"), 1, 0.2, 3)
    saturation = _clamped_float(data.get("saturation"), 0, -100, 100)
    warmth     = _clamped_float(data.get("warmth"), 0, -100, 100)
    sharpness  = _clamped_float(data.get("sharpness"), 0, -100, 100)
    _keep_originals(conn, recipe_id)
    conn.commit()

    try:
        from PIL import Image as PILImage, ImageOps, ImageEnhance
        originals_dir = DATA_DIR / recipe_id / ".originals"
        originals_dir.mkdir(exist_ok=True)
        backup_path = originals_dir / safe_name
        if not backup_path.exists():
            shutil.copy2(img_path, backup_path)

        img = PILImage.open(str(img_path))
        img = ImageOps.exif_transpose(img).convert("RGB")
        if brightness:
            img = ImageEnhance.Brightness(img).enhance(1 + brightness / 100)
        if contrast:
            img = ImageEnhance.Contrast(img).enhance(1 + contrast / 100)
        if saturation:
            img = ImageEnhance.Color(img).enhance(max(0, 1 + saturation / 100))
        if sharpness:
            img = ImageEnhance.Sharpness(img).enhance(max(0, 1 + sharpness / 50))
        if warmth:
            r, g, b = img.split()
            factor = warmth / 100
            r = r.point(lambda i: max(0, min(255, i * (1 + 0.16 * factor))))
            b = b.point(lambda i: max(0, min(255, i * (1 - 0.16 * factor))))
            img = PILImage.merge("RGB", (r, g, b))
        if gamma != 1:
            inv = 1 / gamma
            table = [max(0, min(255, int(((i / 255) ** inv) * 255))) for i in range(256)]
            img = img.point(table * 3)
        _save_jpeg(img, img_path)
        pdf_invalidated = _invalidate_generated_pdf(DATA_DIR / recipe_id)
    except Exception as e:
        conn.close()
        raise HTTPException(status_code=500, detail=f"Image adjustment failed: {e}")

    try:
        new_version = _bump_recipe_thumbnail(conn, recipe_id)   # commits
    finally:
        conn.close()
    return {"status": "adjusted", "filename": safe_name, "thumbnail_version": new_version, "has_original": True, "pdf_invalidated": pdf_invalidated}


def _save_jpeg(img, path: Path) -> None:
    """An edited picture replaces the file: never written into it, which may be the stored original as well (ST-187)."""
    import io
    out = io.BytesIO()
    img.save(out, "JPEG", quality=95)
    assets.replace(path, out.getvalue())


@_serialized_recipe_source_mutation
def restore_original_recipe_image(recipe_id: str, filename: str, current_user: dict = Depends(get_current_user)):
    """Put back an image as it arrived, whatever was done to it since."""
    from app.recipes import originals

    img_path, safe_name = _image_file_for_recipe(recipe_id, filename)
    conn = get_db()
    try:
        _ensure_image_recipe(recipe_id, conn)
        original = originals.restore(conn, recipe_id, safe_name)
        if original is None:
            raise HTTPException(status_code=404, detail="Original backup not found")
        assets.replace(img_path, original)   # a new file in its place: never a write into one (ST-187)
        conn.execute("DELETE FROM annotations WHERE recipe_id=? AND page_key=?", (recipe_id, safe_name))
        pdf_invalidated = _invalidate_generated_pdf(DATA_DIR / recipe_id)
        new_version = _bump_recipe_thumbnail(conn, recipe_id)   # commits
    finally:
        conn.close()
    return {"status": "restored", "filename": safe_name, "thumbnail_version": new_version, "pdf_invalidated": pdf_invalidated}


def get_recipe_text_version(recipe_id: str, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    if not conn.execute("SELECT id FROM recipes WHERE id=?", (recipe_id,)).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Recipe not found")
    fingerprint = _source_fingerprint(recipe_id, conn)
    row = conn.execute("SELECT * FROM recipe_text_versions WHERE recipe_id=?", (recipe_id,)).fetchone()
    audit = conn.execute("SELECT * FROM recipe_text_generation_audits WHERE recipe_id=?", (recipe_id,)).fetchone()
    ai_setting = conn.execute("SELECT value FROM app_settings WHERE key='ai_enabled'").fetchone()
    provider_setting = conn.execute("SELECT value FROM app_settings WHERE key='ai_provider'").fetchone()
    from app.recipes import texts

    text = texts.current(conn, recipe_id) or {}
    text_state = texts.state(conn, recipe_id)
    assistance_enabled = features.ai_enabled(conn)
    conn.close()
    data = _text_version_dict(row, fingerprint)
    if not data["exists"] and text:   # what the PDF itself contains, told apart from saved text
        data.update(content_markdown=text["content"], format_version="plain")
    data.update(text_state=text_state, unreadable=text.get("unreadable", 0))
    data["ai_enabled"] = bool(assistance_enabled and ai_setting and ai_setting["value"].lower() == "true")
    data["requires_owner_approval"] = bool(provider_setting and provider_setting["value"] == "chatgpt_subscription"
                                           and cg_connection.status().get("owner_id") != current_user.get("id"))
    data["generation_audit"] = _audit_dict(audit)
    return data


def save_recipe_text_version(recipe_id: str, data: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Save edited text as a new revision of the pattern. The text before it stays in the history.

    base_updated_at names the version that was edited, so that two people cannot undo each other's work unseen.
    """
    from app.projects.revisions import fail
    from app.projects.service import _require_pattern, database
    from app.recipes import search, texts

    content = str(data.get("content_markdown", ""))
    if len(content.encode()) > MAX_TEXT_BYTES:
        fail(413, "text_too_large", "The text is too long (max 1 MB)")
    with IMAGE_PDF_CONVERSION_LOCK:
        with database() as conn:
            recipe_type = conn.execute("SELECT file_type FROM recipes WHERE id=?", (recipe_id,)).fetchone()
            _require_pattern(conn, recipe_id, current_user)
            row = conn.execute("SELECT * FROM recipe_text_versions WHERE recipe_id=?", (recipe_id,)).fetchone()
            fingerprint = _source_fingerprint(recipe_id, conn)
        if "base_updated_at" in data and (data["base_updated_at"] or "") != (row["updated_at"] if row else ""):
            fail(409, "stale", "Somebody else saved this text in the meantime", current=_text_version_dict(row, fingerprint))
        if recipe_type["file_type"] == "text" and not content.strip():
            fail(400, "text_empty", "A text pattern needs its text")
        format_version = data.get("format_version") or (row["format_version"] if row else "gfm-v1")
        if format_version not in texts.SUFFIX:
            fail(400, "invalid_request", "Unknown text format")
        texts.keep_revision(recipe_id, current_user)
        with database(write=True) as conn:
            texts.write(conn, recipe_id, content, format_version, "manual", current_user["username"],
                        str(data.get("language", "") or current_user.get("language", ""))[:10], fingerprint)
            conn.execute("DELETE FROM recipe_text_generation_audits WHERE recipe_id=?", (recipe_id,))
            search.update(conn, recipe_id)
        texts.keep_revision(recipe_id, current_user)
    return get_recipe_text_version(recipe_id, current_user)


def download_recipe(recipe_id: str, request: Request, token: Optional[str] = None):
    """Download the original recipe.
    PDF recipes → returns the PDF as a file attachment.
    Everything else → the files as they arrived, as a ZIP archive when there are several.
    """
    _verify_token_param(request, token)
    conn = get_db()
    row = conn.execute("SELECT title, file_type FROM recipes WHERE id=?", (recipe_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Recipe not found")

    title     = row["title"]
    file_type = row["file_type"]
    # Build a safe filename (strip special characters)
    safe_title = re.sub(r"[^\w\s-]", "", title).strip().replace(" ", "_") or "recipe"

    recipe_dir = DATA_DIR / recipe_id
    pdf_path = recipe_dir / "recipe.pdf"
    if pdf_path.is_file():
        return _pdf_snapshot_response(
            pdf_path,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{safe_title}.pdf"'},
        )
    from app.projects.service import database
    from app.recipes import exporting

    with database() as conn:
        return exporting.originals_answer(exporting.pattern(conn, recipe_id))


# ── Project sessions ──────────────────────────────────────────────────────────


__all__ = [name for name in globals() if not name.startswith("__")]
