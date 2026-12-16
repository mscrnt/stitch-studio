"""Yarn catalogue, colour variants, yarn images, and URL scraping workflows."""
from app.core.foundation import *
from app.auth.service import get_current_user, require_admin, _verify_token_param
from app.core import outbound
from app.inventory import products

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


async def create_yarn(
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
    yarn_id  = str(uuid.uuid4())
    img_path = ""
    if image and image.filename:
        ext = Path(image.filename).suffix.lower()
        if ext not in IMAGE_EXTS:
            raise HTTPException(status_code=400, detail="Only jpg, png, webp images are accepted")
        file_data = await image.read()
        if len(file_data) > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Image file too large (max 20 MB)")
        if not _validate_file_magic(file_data, ext):
            raise HTTPException(status_code=400, detail="File content does not match its extension")
        yarn_dir = YARN_DIR / yarn_id
        yarn_dir.mkdir(parents=True, exist_ok=True)
        dest = yarn_dir / f"yarn{ext}"
        with open(dest, "wb") as fh:
            fh.write(file_data)
        img_path = f"{yarn_id}/yarn{ext}"
    conn = get_db()
    conn.execute(
        "INSERT INTO yarns (id,name,colour,wool_type,yardage,needles,tension,origin,seller,price_per_skein,product_info,image_path,created_date) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (yarn_id, name, colour, wool_type, yardage, needles, tension, origin,
         seller, price_per_skein, product_info, img_path, datetime.utcnow().isoformat())
    )
    conn.commit()
    result = _yarn_to_dict(conn.execute("SELECT * FROM yarns WHERE id=?", (yarn_id,)).fetchone(), conn)
    conn.close()
    return result


async def update_yarn(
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
    conn = get_db()
    if not conn.execute("SELECT id FROM yarns WHERE id=?", (yarn_id,)).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Yarn not found")
    if image and image.filename:
        ext = Path(image.filename).suffix.lower()
        if ext not in IMAGE_EXTS:
            conn.close()
            raise HTTPException(status_code=400, detail="Only jpg, png, webp images are accepted")
        file_data = await image.read()
        if len(file_data) > MAX_IMAGE_BYTES:
            conn.close()
            raise HTTPException(status_code=413, detail="Image file too large (max 20 MB)")
        if not _validate_file_magic(file_data, ext):
            conn.close()
            raise HTTPException(status_code=400, detail="File content does not match its extension")
        yarn_dir = YARN_DIR / yarn_id
        yarn_dir.mkdir(parents=True, exist_ok=True)
        dest = yarn_dir / f"yarn{ext}"
        with open(dest, "wb") as fh:
            fh.write(file_data)
        img_path = f"{yarn_id}/yarn{ext}"
        conn.execute(
            "UPDATE yarns SET name=?,colour=?,wool_type=?,yardage=?,needles=?,tension=?,origin=?,seller=?,price_per_skein=?,product_info=?,image_path=? WHERE id=?",
            (name, colour, wool_type, yardage, needles, tension, origin, seller,
             price_per_skein, product_info, img_path, yarn_id)
        )
    else:
        conn.execute(
            "UPDATE yarns SET name=?,colour=?,wool_type=?,yardage=?,needles=?,tension=?,origin=?,seller=?,price_per_skein=?,product_info=? WHERE id=?",
            (name, colour, wool_type, yardage, needles, tension, origin, seller,
             price_per_skein, product_info, yarn_id)
        )
    conn.commit()
    result = _yarn_to_dict(conn.execute("SELECT * FROM yarns WHERE id=?", (yarn_id,)).fetchone(), conn)
    conn.close()
    return result


def _refuse_used_yarn(conn, column: str, value: str) -> None:
    """Stock and projects keep pointing at their yarn, so it stays while they do."""
    for table in ("inventory_items", "project_sessions"):
        if conn.execute(f"SELECT 1 FROM {table} WHERE {column}=?", (value,)).fetchone():
            conn.rollback()
            conn.close()
            raise HTTPException(status_code=409, detail={
                "code": "yarn_in_use", "message": "This is used by your stock or by a project, so it cannot be deleted"})


def delete_yarn(yarn_id: str, current_user: dict = Depends(get_current_user)):
    conn     = get_db()
    yarn_dir = YARN_DIR / yarn_id
    conn.execute("BEGIN IMMEDIATE")   # nothing can start using it in between
    _refuse_used_yarn(conn, "yarn_id", yarn_id)
    conn.execute("DELETE FROM yarn_colours WHERE yarn_id=?", (yarn_id,))
    conn.execute("DELETE FROM yarns        WHERE id=?",      (yarn_id,))
    conn.commit()
    conn.close()
    if yarn_dir.exists():
        shutil.rmtree(yarn_dir)
    return {"message": "Yarn deleted"}


def get_yarn_image(yarn_id: str, request: Request, token: Optional[str] = None):
    _verify_token_param(request, token)
    yarn_dir = YARN_DIR / yarn_id
    for name in ("thumbnail.jpg", "yarn.jpg", "yarn.jpeg", "yarn.png", "yarn.webp"):
        p = yarn_dir / name
        if p.exists():
            mt = "image/jpeg" if name.endswith((".jpg",".jpeg")) else "image/png" if name.endswith(".png") else "image/webp"
            return FileResponse(str(p), media_type=mt)
    raise HTTPException(status_code=404, detail="No image")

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
        (colour_id, yarn_id, name, body.get("image_path",""), body.get("price",""), datetime.utcnow().isoformat())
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
        "UPDATE yarn_colours SET name=?, image_path=?, price=? WHERE id=?",
        (body.get("name",""), body.get("image_path",""), body.get("price",""), colour_id)
    )
    conn.commit()
    result = dict(conn.execute("SELECT * FROM yarn_colours WHERE id=?", (colour_id,)).fetchone())
    conn.close()
    return result


def delete_yarn_colour(yarn_id: str, colour_id: str, current_user: dict = Depends(get_current_user)):
    conn   = get_db()
    conn.execute("BEGIN IMMEDIATE")
    colour = conn.execute("SELECT image_path FROM yarn_colours WHERE id=? AND yarn_id=?", (colour_id, yarn_id)).fetchone()
    if not colour:
        conn.close()
        raise HTTPException(status_code=404, detail="Colour not found")
    _refuse_used_yarn(conn, "yarn_colour_id", colour_id)
    image_path = colour["image_path"]
    conn.execute("DELETE FROM yarn_colours WHERE id=?", (colour_id,))
    conn.commit()
    conn.close()
    if image_path:
        p = Path(image_path) if Path(image_path).is_absolute() else YARN_DIR / image_path
        p.unlink(missing_ok=True)
    return {"message": "Colour deleted"}


async def upload_colour_image(
    yarn_id:   str,
    colour_id: str,
    file:      UploadFile = File(...),
    current_user: dict = Depends(get_current_user)
):
    conn = get_db()
    if not conn.execute("SELECT id FROM yarn_colours WHERE id=? AND yarn_id=?", (colour_id, yarn_id)).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Colour not found")
    colour_dir = YARN_DIR / yarn_id / "colours" / colour_id
    colour_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(file.filename).suffix.lower()
    if ext not in IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="Only jpg, png, webp images are accepted")
    file_data = await file.read()
    if len(file_data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image file too large (max 20 MB)")
    if not _validate_file_magic(file_data, ext):
        raise HTTPException(status_code=400, detail="File content does not match its extension")
    dest = colour_dir / f"colour{ext}"
    with open(dest, "wb") as f:
        f.write(file_data)
    rel_path = str(dest.relative_to(YARN_DIR))
    conn.execute("UPDATE yarn_colours SET image_path=? WHERE id=?", (rel_path, colour_id))
    conn.commit()
    conn.close()
    return {"image_path": rel_path}


def get_colour_image(yarn_id: str, colour_id: str, request: Request, token: Optional[str] = None):
    _verify_token_param(request, token)
    conn   = get_db()
    colour = conn.execute("SELECT image_path FROM yarn_colours WHERE id=? AND yarn_id=?", (colour_id, yarn_id)).fetchone()
    conn.close()
    if not colour or not colour["image_path"]:
        raise HTTPException(status_code=404, detail="No image")
    path = YARN_DIR / colour["image_path"]
    if not path.exists():
        raise HTTPException(status_code=404, detail="Image file not found")
    ext = path.suffix.lower()
    mt  = "image/jpeg" if ext in (".jpg",".jpeg") else "image/png" if ext == ".png" else "image/webp"
    return FileResponse(str(path), media_type=mt)


async def upload_yarn_image(
    yarn_id: str,
    file:    UploadFile = File(...),
    current_user: dict = Depends(get_current_user)
):
    conn = get_db()
    if not conn.execute("SELECT id FROM yarns WHERE id=?", (yarn_id,)).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Yarn not found")
    yarn_dir = YARN_DIR / yarn_id
    yarn_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(file.filename).suffix.lower()
    if ext not in IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="Only jpg, png, webp images are accepted")
    file_data = await file.read()
    if len(file_data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image file too large (max 20 MB)")
    if not _validate_file_magic(file_data, ext):
        raise HTTPException(status_code=400, detail="File content does not match its extension")
    dest = yarn_dir / f"yarn{ext}"
    with open(dest, "wb") as f:
        f.write(file_data)
    rel_path = f"{yarn_id}/yarn{ext}"
    conn.execute("UPDATE yarns SET image_path=? WHERE id=?", (rel_path, yarn_id))
    conn.commit()
    conn.close()
    return {"image_path": rel_path}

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
