"""Yarn catalogue, colour variants, yarn images, and URL scraping workflows."""
from app.core.foundation import *
from app.auth.service import get_current_user, require_admin, _verify_token_param
from app.core import assets, outbound
from app.core.database import database
from app.inventory import pictures, products

PHOTO_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


def _photo(upload: UploadFile) -> tuple[str, bytes]:
    """The extension and content of a photo that can be kept."""
    ext = Path(upload.filename or "").suffix.lower()
    if ext not in IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="Only jpg, png, webp images are accepted")
    data = upload.file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image file too large (max 20 MB)")
    if not _validate_file_magic(data, ext):
        raise HTTPException(status_code=400, detail="File content does not match its extension")
    pictures.check(data, "photo")
    return ext, data


def _inside(yarn_id: str, recorded: str) -> Optional[Path]:
    """Where a recorded photo is. Records are only followed into the folder of their own yarn."""
    folder = (YARN_DIR / yarn_id).resolve()
    path = (YARN_DIR / recorded).resolve()
    return path if recorded and folder.parent == YARN_DIR.resolve() and path.is_relative_to(folder) and path != folder else None


def _remove_others(kept: Path) -> None:
    """A photo of another type that was there before. Hold PHOTOS, after the commit."""
    for ext in IMAGE_EXTS:
        if ext != kept.suffix:
            kept.with_suffix(ext).unlink(missing_ok=True)


def _yarn_to_dict(row, conn) -> dict:
    d = dict(row)
    d["colours"] = [dict(c) for c in conn.execute(
        "SELECT id, name, image_path, price FROM yarn_colours WHERE yarn_id=? ORDER BY created_date ASC",
        (d["id"],)
    ).fetchall()]
    return d


def list_yarns(
    search:           Optional[str] = None,
    field:            Optional[str] = None,
    filter_colour:    Optional[str] = None,
    filter_wool_type: Optional[str] = None,
    filter_seller:    Optional[str] = None,
    current_user:     dict = Depends(get_current_user)
):
    conn   = get_db()
    query  = "SELECT * FROM yarns WHERE 1=1"
    params = []
    if search:
        like = f"%{search}%"
        if field == "name":
            query += " AND name LIKE ?"; params.append(like)
        elif field == "colour":
            query += " AND colour LIKE ?"; params.append(like)
        elif field == "material":
            query += " AND (wool_type LIKE ? OR origin LIKE ?)"; params.extend([like, like])
        else:
            query += " AND (name LIKE ? OR colour LIKE ? OR wool_type LIKE ? OR origin LIKE ? OR product_info LIKE ? OR seller LIKE ?)"
            params.extend([like] * 6)
    if filter_colour:
        query += " AND colour=?"; params.append(filter_colour)
    if filter_wool_type:
        query += " AND wool_type=?"; params.append(filter_wool_type)
    if filter_seller:
        query += " AND seller=?"; params.append(filter_seller)
    query += " ORDER BY created_date DESC"
    result = [_yarn_to_dict(r, conn) for r in conn.execute(query, params).fetchall()]
    conn.close()
    return result


def yarn_autocomplete(field: str, current_user: dict = Depends(get_current_user)):
    allowed = {"name", "colour", "wool_type", "origin", "seller"}
    if field not in allowed:
        raise HTTPException(status_code=400, detail="Invalid field")
    conn = get_db()
    rows = conn.execute(
        f"SELECT DISTINCT {field} FROM yarns WHERE {field} != '' ORDER BY {field}"
    ).fetchall()
    conn.close()
    return {"values": [r[field] for r in rows]}


def get_yarn(yarn_id: str, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    row  = conn.execute("SELECT * FROM yarns WHERE id=?", (yarn_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Yarn not found")
    result = _yarn_to_dict(row, conn)
    conn.close()
    return result


_TEXTS = ("name", "colour", "wool_type", "yardage", "needles", "tension", "origin", "seller", "price_per_skein", "product_info")


def _save_yarn(yarn_id: Optional[str], values: dict, image: Optional[UploadFile]) -> dict:
    photo = _photo(image) if image and image.filename else None
    new, yarn_id = yarn_id is None, yarn_id or str(uuid.uuid4())
    with assets.PHOTOS:
        with database(write=True) as conn:
            if not new and not conn.execute("SELECT 1 FROM yarns WHERE id=?", (yarn_id,)).fetchone():
                raise HTTPException(status_code=404, detail="Yarn not found")
            if photo:
                dest = YARN_DIR / yarn_id / f"yarn{photo[0]}"
                assets.replace(dest, photo[1])
                values["image_path"] = f"{yarn_id}/{dest.name}"
            if new:
                values |= {"id": yarn_id, "created_date": datetime.utcnow().isoformat()}
                conn.execute(f"INSERT INTO yarns ({','.join(values)}) VALUES ({','.join('?' * len(values))})", tuple(values.values()))
            else:
                conn.execute(f"UPDATE yarns SET {','.join(f'{key}=?' for key in values)} WHERE id=?", (*values.values(), yarn_id))
            result = _yarn_to_dict(conn.execute("SELECT * FROM yarns WHERE id=?", (yarn_id,)).fetchone(), conn)
        if photo:
            _remove_others(dest)
    return result


def create_yarn(
    name:            str            = Form(...),
    colour:          str            = Form(""),
    wool_type:       str            = Form(""),
    yardage:         str            = Form(""),
    needles:         str            = Form(""),
    tension:         str            = Form(""),
    origin:          str            = Form(""),
    seller:          str            = Form(""),
    price_per_skein: str            = Form(""),
    product_info:    str            = Form(""),
    image:           Optional[UploadFile] = File(None),
    current_user:    dict           = Depends(get_current_user)
):
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="name is required")
    given = locals()
    return _save_yarn(None, {key: given[key] for key in _TEXTS}, image)


def update_yarn(
    yarn_id:         str,
    name:            str            = Form(""),
    colour:          str            = Form(""),
    wool_type:       str            = Form(""),
    yardage:         str            = Form(""),
    needles:         str            = Form(""),
    tension:         str            = Form(""),
    origin:          str            = Form(""),
    seller:          str            = Form(""),
    price_per_skein: str            = Form(""),
    product_info:    str            = Form(""),
    image:           Optional[UploadFile] = File(None),
    current_user:    dict           = Depends(get_current_user)
):
    given = locals()
    return _save_yarn(yarn_id, {key: given[key] for key in _TEXTS}, image)


def _refuse_used_yarn(conn, column: str, value: str) -> None:
    """Stock and projects keep pointing at their yarn, so it stays while they do."""
    for table in ("inventory_items", "project_sessions"):
        if conn.execute(f"SELECT 1 FROM {table} WHERE {column}=?", (value,)).fetchone():
            raise HTTPException(status_code=409, detail={
                "code": "yarn_in_use", "message": "This is used by your stock or by a project, so it cannot be deleted"})


def delete_yarn(yarn_id: str, current_user: dict = Depends(get_current_user)):
    with assets.PHOTOS:
        with database(write=True) as conn:   # nothing can start using it in between
            if not conn.execute("SELECT 1 FROM yarns WHERE id=?", (yarn_id,)).fetchone():
                raise HTTPException(status_code=404, detail="Yarn not found")
            _refuse_used_yarn(conn, "yarn_id", yarn_id)
            conn.execute("DELETE FROM yarn_colours WHERE yarn_id=?", (yarn_id,))
            conn.execute("DELETE FROM yarns        WHERE id=?",      (yarn_id,))
        shutil.rmtree(YARN_DIR / yarn_id, ignore_errors=True)
    return {"message": "Yarn deleted"}


def get_yarn_image(yarn_id: str, request: Request, token: Optional[str] = None):
    _verify_token_param(request, token)
    with database() as conn:
        row = conn.execute("SELECT image_path FROM yarns WHERE id=?", (yarn_id,)).fetchone()
    return _photo_answer(yarn_id, row)


def _photo_answer(yarn_id: str, row) -> FileResponse:
    path = _inside(yarn_id, row["image_path"]) if row else None
    if not path or not path.is_file():
        raise HTTPException(status_code=404, detail="No image")
    return FileResponse(str(path), media_type=PHOTO_TYPES.get(path.suffix.lower(), "application/octet-stream"))

# ── Yarn colours ──────────────────────────────────────────────────────────────

def list_yarn_colours(yarn_id: str, current_user: dict = Depends(get_current_user)):
    conn = get_db()
    rows = conn.execute("SELECT * FROM yarn_colours WHERE yarn_id=? ORDER BY created_date ASC", (yarn_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def add_yarn_colour(yarn_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    name = body.get("name", "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name is required")
    colour_id = str(uuid.uuid4())
    conn      = get_db()
    conn.execute(
        "INSERT INTO yarn_colours (id,yarn_id,name,image_path,price,created_date) VALUES (?,?,?,?,?,?)",
        (colour_id, yarn_id, name, "", body.get("price",""), datetime.utcnow().isoformat())   # its photo arrives by upload only
    )
    conn.commit()
    result = dict(conn.execute("SELECT * FROM yarn_colours WHERE id=?", (colour_id,)).fetchone())
    conn.close()
    return result


def update_yarn_colour(yarn_id: str, colour_id: str, body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    conn = get_db()
    if not conn.execute("SELECT id FROM yarn_colours WHERE id=? AND yarn_id=?", (colour_id, yarn_id)).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Colour not found")
    conn.execute(
        "UPDATE yarn_colours SET name=?, price=? WHERE id=?", (body.get("name",""), body.get("price",""), colour_id)
    )
    conn.commit()
    result = dict(conn.execute("SELECT * FROM yarn_colours WHERE id=?", (colour_id,)).fetchone())
    conn.close()
    return result


def delete_yarn_colour(yarn_id: str, colour_id: str, current_user: dict = Depends(get_current_user)):
    with assets.PHOTOS:
        with database(write=True) as conn:
            colour = conn.execute("SELECT image_path FROM yarn_colours WHERE id=? AND yarn_id=?", (colour_id, yarn_id)).fetchone()
            if not colour:
                raise HTTPException(status_code=404, detail="Colour not found")
            _refuse_used_yarn(conn, "yarn_colour_id", colour_id)
            conn.execute("DELETE FROM yarn_colours WHERE id=?", (colour_id,))
        if path := _inside(yarn_id, colour["image_path"]):
            path.unlink(missing_ok=True)
    return {"message": "Colour deleted"}


def _save_photo(table: str, row_id: str, dest: Path, photo: tuple[str, bytes], missing: str, where: str = "", *more) -> dict:
    with assets.PHOTOS:
        with database(write=True) as conn:
            if not conn.execute(f"SELECT 1 FROM {table} WHERE id=?{where}", (row_id, *more)).fetchone():
                raise HTTPException(status_code=404, detail=missing)
            assets.replace(dest, photo[1])
            rel_path = dest.relative_to(YARN_DIR).as_posix()
            conn.execute(f"UPDATE {table} SET image_path=? WHERE id=?", (rel_path, row_id))
        _remove_others(dest)
    return {"image_path": rel_path}


def upload_colour_image(
    yarn_id:   str,
    colour_id: str,
    file:      UploadFile = File(...),
    current_user: dict = Depends(get_current_user)
):
    photo = _photo(file)
    return _save_photo("yarn_colours", colour_id, YARN_DIR / yarn_id / "colours" / colour_id / f"colour{photo[0]}", photo,
                       "Colour not found", " AND yarn_id=?", yarn_id)


def get_colour_image(yarn_id: str, colour_id: str, request: Request, token: Optional[str] = None):
    _verify_token_param(request, token)
    with database() as conn:
        row = conn.execute("SELECT image_path FROM yarn_colours WHERE id=? AND yarn_id=?", (colour_id, yarn_id)).fetchone()
    return _photo_answer(yarn_id, row)


def upload_yarn_image(
    yarn_id: str,
    file:    UploadFile = File(...),
    current_user: dict = Depends(get_current_user)
):
    photo = _photo(file)
    return _save_photo("yarns", yarn_id, YARN_DIR / yarn_id / f"yarn{photo[0]}", photo, "Yarn not found")

# ── Inventory ─────────────────────────────────────────────────────────────────


def scrape_yarn_url(body: dict = Body(...), current_user: dict = Depends(get_current_user)):
    """Fetch a yarn product page and extract key fields.
    Strategy 1: Shopify JSON API  (fast, structured).
    Strategy 2: HTML scraping fallback."""
    url = (body.get("url") or "").strip()
    label_map = {
        "løpelengde": "yardage",  "run length": "yardage",  "meterage": "yardage",  "yardage": "yardage",
        "veiledende pinner": "needles", "anbefalt pinnestørrelse": "needles",
        "needle size": "needles", "pinner": "needles",
        "strikkefasthet": "tension", "gauge": "tension", "tension": "tension",
        "råvare kommer fra": "origin", "raw material": "origin", "opprinnelse": "origin",
        "sammensetning": "wool_type", "composition": "wool_type",
        "fiber content": "wool_type", "material": "wool_type",
    }

    def _clean(s: str) -> str:
        return re.sub(r"\s+", " ", s).strip() if s else ""

    def _parse_specs(soup, result: dict):
        for el in soup.find_all(["li", "dt", "dd", "p", "span", "td", "th"]):
            text = _clean(el.get_text())
            if ":" in text:
                k, _, v = text.partition(":")
                for label, field in label_map.items():
                    if label in k.strip().lower() and field not in result and v.strip():
                        result[field] = v.strip()
                        break

    def picture(address: str, base: str) -> dict:
        """A private copy on this server: the page may not load anything from a shop."""
        try:
            answer = products.fetch(urljoin(base, address), products.PICTURE_TYPES, products.pictures.MAX_BYTES)
            name = products.keep_picture(current_user, answer.body)
        except (outbound.OutboundError, HTTPException):
            return {}
        return {"image_url": f"/api/inventory/pictures/{name}"}

    # Strategy 1: Shopify JSON API
    parts = urlparse(url)
    handle = parts.path.strip("/").split("/")[-1]
    try:
        answer = products.fetch(f"{parts.scheme}://{parts.netloc}/products/{handle}.json", ("application/json", "text/json"), MAX_SCRAPE_BYTES)
        product = products.productpage.load_json(answer.body).get("product", {}) if answer.status == 200 else {}
        if product.get("title"):
            result: dict = {"name": product["title"]}
            if product.get("vendor"):
                result["seller"] = product["vendor"]
            if product.get("body_html"):
                soup = BeautifulSoup(product["body_html"], "html.parser")
                _parse_specs(soup, result)
                plain = _clean(soup.get_text(" "))
                if plain:
                    result["product_info"] = plain[:1000]
            src = re.sub(r"_\d+x\d+(\.[a-z]+)$", r"\1", (product.get("images") or [{}])[0].get("src") or "")
            return {**result, **(picture(src, answer.url) if src else {})}
    except outbound.OutboundError as exc:
        if exc.code in ("invalid_url", "not_allowed"):
            raise HTTPException(status_code=400, detail="URL not allowed")
    except (ValueError, TypeError, AttributeError):
        pass

    # Strategy 2: HTML scraping
    try:
        answer = products.fetch(url, products.PAGE_TYPES, MAX_SCRAPE_BYTES)
    except outbound.OutboundError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if answer.status != 200:
        raise HTTPException(status_code=422, detail="The shop did not let this page be read")
    soup   = BeautifulSoup(answer.body, "html.parser", from_encoding=answer.charset)
    result = {}
    h1     = soup.find("h1")
    if h1:
        result["name"] = _clean(h1.get_text())
    if not result.get("name"):
        raise HTTPException(status_code=422, detail="Could not extract product name from page")
    _parse_specs(soup, result)
    meta = soup.find("meta", {"property": "og:image"}) or soup.find("meta", {"name": "og:image"})
    return {**result, **(picture(meta["content"], answer.url) if meta and meta.get("content") else {})}

# ── Admin: live logs ──────────────────────────────────────────────────────────


__all__ = [name for name in globals() if not name.startswith("__")]
