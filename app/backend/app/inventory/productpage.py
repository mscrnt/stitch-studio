"""What a shop's page says about a product, in the data that shops publish for other programs.

Read are schema.org products in JSON-LD and, failing that, the OpenGraph product
tags. Page scripts are never run and nothing is guessed from the visible text: what
the page does not state, or states in two ways, stays unknown.
"""
import html
import json
import re
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, urljoin, urlsplit

from bs4 import BeautifulSoup, SoupStrainer

from app.inventory import barcodes

PRODUCTS = {"Product", "ProductGroup", "ProductModel", "IndividualProduct", "SomeProducts"}
MOST_NODES, MOST_CHOICES, DEEPEST = 50_000, 200, 100
BLOCKED = (401, 403, 405, 407, 429, 503)
BLOCK_TITLES = ("robot check", "captcha", "access denied", "access to this page", "are you a human", "just a moment", "attention required",
                "pardon our interruption")
BLOCK_MARKS = (b"validatecaptcha", b"px-captcha", b"captcha-delivery.com", b"cf-chl")
GRAMS = {"g": 1, "gr": 1, "gram": 1, "grams": 1, "kg": 1000, "grm": 1, "kgm": 1000,
         "oz": Decimal("28.349523125"), "ounce": Decimal("28.349523125"), "ounces": Decimal("28.349523125"), "onz": Decimal("28.349523125")}
METRES = {"m": 1, "meter": 1, "meters": 1, "metre": 1, "metres": 1, "mtr": 1, "yd": Decimal("0.9144"), "yds": Decimal("0.9144"),
          "yard": Decimal("0.9144"), "yards": Decimal("0.9144"), "yrd": Decimal("0.9144")}
MILLIMETRES = {"mm": 1, "mmt": 1}
METRIC = {"g", "gr", "gram", "grams", "kg", "grm", "kgm", "m", "meter", "meters", "metre", "metres", "mtr", "mm", "mmt"}
# Names of properties, in the words that shops use for them.
PROPERTIES = {
    "skein_weight": (GRAMS, ("net weight", "skein weight", "ball weight", "weight per skein", "weight per ball")),
    "skein_length": (METRES, ("length", "skein length", "ball length", "yardage", "meterage", "length per skein", "length per ball")),
    "hook_size": (MILLIMETRES, ("hook size", "crochet hook size")),
}
FIBRE = ("fiber", "fibre", "fiber content", "fibre content", "material", "materials", "composition")
WEIGHT_CLASS = ("yarn weight", "weight class", "yarn weight category", "yarn weight class")


def load_json(source):
    """JSON from a stranger. Python's own reader can crash the whole server on thousands of nested lists."""
    source, depth = source.decode("utf-8") if isinstance(source, bytes) else source, 0
    for mark in re.finditer(r'"(?:[^"\\]|\\.)*"|[\[\]{}]', source, re.S):
        depth += {"[": 1, "{": 1, "]": -1, "}": -1}.get(mark[0], 0)
        if depth > DEEPEST:
            raise ValueError("Nested too deeply")
    return json.loads(source, strict=False)


# ── Single values ────────────────────────────────────────────────────────────

def text(value, limit: int = 200) -> str:
    """Plain text of a value. Markup, control characters and invisible direction marks are left out."""
    for _ in range(3):
        if isinstance(value, list):
            value = value[0] if value else ""
        elif isinstance(value, dict):
            value = value.get("name") or value.get("@value") or value.get("value") or ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        return ""
    plain = re.sub(r"<[^<>]{0,1000}>", " ", html.unescape(value[:20_000]))
    plain = "".join(char if unicodedata.category(char)[0] != "C" else " " if char in "\t\r\n" else "" for char in plain)
    return " ".join(plain.split())[:limit].strip()


def price(value) -> str | None:
    """An exact amount, or None. "1,299" can be two different prices, so it is none."""
    raw = re.sub(r"\s", "", text(value, 40))
    if re.fullmatch(r"\d{1,3}(,\d{3})+\.\d{1,2}", raw):
        raw = raw.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+,\d{1,2}", raw):
        raw = raw.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d+,\d{1,2}", raw):
        raw = raw.replace(",", ".")
    if not re.fullmatch(r"\d{1,9}(\.\d{1,2}0{0,6})?", raw):
        return None
    return f"{Decimal(raw):.2f}"


def currency(value) -> str:
    code = text(value, 10).upper()
    return code if re.fullmatch(r"[A-Z]{3}", code) else ""


def measure(value, units: dict) -> str | None:
    """One amount in our unit. Metric numbers come first, because they are the ones that need no conversion."""
    if isinstance(value, dict) and "value" in value:
        value = f"{text(value['value'])} {text(value.get('unitCode') or value.get('unitText'))}"
    found = {True: set(), False: set()}
    for amount, unit in re.findall(r"(?<![\d.,/-])(\d{1,6}(?:[.,]\d{1,3})?)\s*([a-z]+)\b", text(value).lower()):
        if unit in units:
            found[unit in METRIC].add(round(Decimal(amount.replace(",", ".")) * units[unit], 3))
    amounts = found[True] or found[False]
    if len(amounts) != 1 or not 0 < (amount := amounts.pop()) <= 100_000:
        return None
    return f"{amount.normalize():f}"


def picture_address(value, base: str) -> str:
    for item in value if isinstance(value, list) else [value]:
        address = item.get("url") or item.get("contentUrl") if isinstance(item, dict) else item
        address = address[0] if isinstance(address, list) and address else address
        if isinstance(address, str) and address.strip():
            try:
                full = urljoin(base, address.strip())
                if urlsplit(full).scheme in ("http", "https") and len(full) <= 2000:
                    return full
            except ValueError:
                pass
    return ""


# ── schema.org products ──────────────────────────────────────────────────────

def _types(node) -> set[str]:
    kinds = node.get("@type")
    return {re.split(r"[/#:]", kind)[-1] for kind in (kinds if isinstance(kinds, list) else [kinds]) if isinstance(kind, str)}


class _Graph:
    """All blocks of a page. An object can refer to another one by its @id, also in another block."""

    def __init__(self, blocks):
        self.blocks, self.named, todo, seen = blocks, {}, list(blocks), 0
        while todo and seen < MOST_NODES:
            node, seen = todo.pop(), seen + 1
            if isinstance(node, dict):
                if isinstance(node.get("@id"), str) and len(node) > 1:
                    self.named.setdefault(node["@id"], node)
                todo.extend(node.values())
            elif isinstance(node, list):
                todo.extend(node)

    def full(self, node):
        return self.named.get(node["@id"], node) if isinstance(node, dict) and isinstance(node.get("@id"), str) else node

    def many(self, value) -> list[dict]:
        return [node for item in (value if isinstance(value, list) else [value]) if isinstance(node := self.full(item), dict)]

    def products(self) -> list[dict]:
        """The products that the page is about. Those it merely recommends sit deeper, and stay out."""
        found, todo, seen = [], list(reversed(self.blocks)), 0
        while todo and seen < MOST_NODES:
            node, seen = self.full(todo.pop()), seen + 1
            if isinstance(node, list):
                todo.extend(reversed(node))
            elif isinstance(node, dict):
                if _types(node) & PRODUCTS:
                    if not any(node is other for other in found):
                        found.append(node)
                else:
                    todo.extend(node[key] for key in ("mainEntity", "@graph") if key in node)
        return found


def _prices(offer: dict) -> set[tuple[str, str]]:
    """Price and currency of one offer. A price per 100 g or an old price is not the price."""
    sources = [offer] if offer.get("price") not in (None, "") else []
    if not sources:
        for item in offer.get("priceSpecification") if isinstance(offer.get("priceSpecification"), list) else [offer.get("priceSpecification")]:
            if isinstance(item, dict) and "referenceQuantity" not in item and not re.search("List|Strikethrough|MSRP|SRP", str(item.get("priceType", ""))):
                sources.append({"priceCurrency": offer.get("priceCurrency"), **item})
    found = {(price(item.get("price")), currency(item.get("priceCurrency"))) for item in sources}
    return {(amount, code) for amount, code in found if amount and code}


def _barcode(node: dict) -> dict:
    for key in ("gtin13", "gtin12", "gtin8", "gtin", "gtin14"):
        digits = text(node.get(key), 20)
        if len(digits) == 14 and digits[0] == "0":   # the same number, padded
            digits = digits[1:]
        if len(found := barcodes.readings(digits, "ean8" if key == "gtin8" else "")) == 1:
            return {"barcode": found[0].digits, "barcode_type": found[0].type}
    return {}


def _facts(graph: _Graph, node: dict, base: str) -> dict:
    """Everything one product or offer states about itself."""
    facts = {"name": text(node.get("name")), "brand": text(graph.full(node.get("brand") or node.get("manufacturer"))), "colour": text(node.get("color")),
             "fibre": text(node.get("material")), "size": text(node.get("size"), 100), "sku": text(node.get("sku"), 100),
             "image_url": picture_address(graph.full(node.get("image")), base), **_barcode(node)}
    for item in graph.many(node.get("additionalProperty")):
        label, value = text(item.get("name")).lower().strip(" :"), {"value": item.get("value"), "unitCode": item.get("unitCode") or item.get("unitText")}
        for key, (units, labels) in PROPERTIES.items():
            if label in labels and (amount := measure(value if value["unitCode"] else item.get("value"), units)):
                facts.setdefault(key, amount)
        if label in FIBRE and not facts["fibre"]:
            facts["fibre"] = text(item.get("value"))
        if label in WEIGHT_CLASS and (number := re.match(r"\(?([0-7])\b", text(item.get("value")))):
            facts.setdefault("weight_class", number[1])
    for key, (units, _) in PROPERTIES.items():
        if key not in facts and (amount := measure(facts["size"], units)):
            facts[key] = amount
    return {key: value for key, value in facts.items() if value}


def _offers(graph: _Graph, node: dict) -> list[dict]:
    offers = []
    for offer in graph.many(node.get("offers")):
        inner = graph.many(offer.get("offers")) if "AggregateOffer" in _types(offer) else []
        if not inner and "AggregateOffer" in _types(offer):
            low, high = offer.get("lowPrice"), offer.get("highPrice", offer.get("lowPrice"))
            offer = {**offer, "price": low} if price(low) and price(low) == price(high) and text(offer.get("offerCount")) in ("", "1") else {}
        offers += inner or [offer]
    return offers


def _choices(graph: _Graph, product: dict, base: str) -> list[dict]:
    variants = [item for item in graph.many(product.get("hasVariant")) if _types(item) & PRODUCTS or not _types(item)]
    if variants:
        shared = {key: value for key, value in _facts(graph, product, base).items() if key not in ("sku", "barcode", "barcode_type")}
        found = []
        for variant in variants[:MOST_CHOICES]:
            for choice in _choices(graph, {key: value for key, value in variant.items() if key != "hasVariant"}, base):
                label = choice.get("variant") or " / ".join(filter(None, (choice.get("colour"), choice.get("size"))))
                if not label and choice.get("name") != shared.get("name"):
                    label = choice.get("name")
                found.append({**shared, **choice, **({"name": shared["name"]} if shared.get("name") else {}), "variant": label or choice.get("sku", "")})
        return found
    facts, address = _facts(graph, product, base), product.get("url")
    offers = _offers(graph, product)
    own = [(text(offer.get("sku"), 100), text(offer.get("url"), 2000), text(offer.get("name"))) for offer in offers]
    if len(offers) > 1 and len(set(own)) == len(own) and all(sku or (name and link) for sku, link, name in own):
        found = []   # one product whose variants are told apart by their offers only
        for offer, (sku, link, name) in zip(offers[:MOST_CHOICES], own):
            item = _facts(graph, offer, base)
            item.pop("name", None)
            choice = {**{key: value for key, value in facts.items() if key not in ("sku", "barcode", "barcode_type")}, **item, "variant": name or sku, "url": link or address}
            found.append(_priced(choice, _prices(offer)))
        return found
    return [_priced({**facts, "url": address}, set().union(*(_prices(offer) for offer in offers)) if offers else set())]


def _priced(choice: dict, prices: set) -> dict:
    if len(prices) == 1:   # two sellers with two prices: the page does not state one
        [(choice["price"], choice["currency"])] = prices
    return choice


# ── Which variant the address means ──────────────────────────────────────────

def _address(url) -> tuple[str, set]:
    try:
        parts = urlsplit(url if isinstance(url, str) else "")
    except ValueError:
        return "", set()
    return (parts.hostname or "").removeprefix("www.") + parts.path.rstrip("/"), set(parse_qsl(parts.query))


def _chosen(choices: list[dict], addresses: list[str], base: str) -> int | None:
    """Which choice the address names. None when it does not say, so that a person has to."""
    if len(choices) == 1:
        return 0
    for address in addresses:
        path, query = _address(address)
        same = [(index, wanted) for index, choice in enumerate(choices)
                if choice.get("url") and (_address(urljoin(base, str(choice["url"]))))[0] == path
                for wanted in [_address(urljoin(base, str(choice["url"])))[1]] if wanted <= query]
        exact = [index for index, wanted in same if wanted] or [index for index, _ in same]
        if len(exact) == 1:
            return exact[0]
    return None


# ── The page ─────────────────────────────────────────────────────────────────

def _open_graph(soup, base: str) -> list[dict]:
    tags = {}
    for tag in soup.find_all("meta"):
        key, value = tag.get("property") or tag.get("name"), tag.get("content")
        if isinstance(key, str) and isinstance(value, str):
            tags.setdefault(key.lower(), value)
    amount, code = price(tags.get("product:price:amount") or tags.get("og:price:amount")), currency(tags.get("product:price:currency") or tags.get("og:price:currency"))
    if not text(tags.get("og:title")) or not (amount or "product" in tags.get("og:type", "").lower()):
        return []
    facts = {"name": text(tags["og:title"]), "brand": text(tags.get("product:brand") or tags.get("og:brand")), "colour": text(tags.get("product:color")),
             "fibre": text(tags.get("product:material")), "size": text(tags.get("product:size"), 100), "sku": text(tags.get("product:retailer_item_id"), 100),
             "image_url": picture_address(tags.get("og:image:secure_url") or tags.get("og:image"), base)}
    return [_priced({key: value for key, value in facts.items() if value}, {(amount, code)} if amount and code else set())]


def read(body: bytes, url: str, asked: str = "", charset: str | None = None) -> dict:
    """outcome "found" with choices, or "blocked" or "nothing" without any."""
    soup = BeautifulSoup(body, "html.parser", from_encoding=charset, parse_only=SoupStrainer(["script", "meta", "title"]))
    blocks = []
    for script in soup.find_all("script", type=re.compile(r"^\s*application/ld\+json", re.I)):
        try:
            blocks.append(load_json(re.sub(r"^\s*(<!--|//\s*<!\[CDATA\[)|(-->|//\s*\]\]>)\s*$", "", script.get_text()).strip().rstrip(";")))
        except ValueError:
            continue   # one broken block does not spoil the others
    graph, source = _Graph(blocks), "json-ld"
    products = graph.products()
    grouped = [item for product in products for item in graph.many(product.get("hasVariant"))]
    choices = [choice for product in products if not any(product is item for item in grouped)
               for choice in _choices(graph, product, url) if choice.get("name")][:MOST_CHOICES]
    tags = _open_graph(soup, url)
    if not choices:
        choices, source = tags, "opengraph"
    elif len(choices) == 1 and tags and "image_url" not in choices[0] and "image_url" in tags[0]:
        choices[0]["image_url"] = tags[0]["image_url"]
    result = {"url": url, "site": (urlsplit(url).hostname or "").removeprefix("www."), "read_at": datetime.now(timezone.utc).isoformat()}
    if not choices:
        title = text(soup.title.get_text() if soup.title else "")
        stopped = any(words in title.lower() for words in BLOCK_TITLES) or any(mark in body[:300_000].lower() for mark in BLOCK_MARKS)
        # The title is no product data, so it is told apart from a suggestion: a person can still take it as a name.
        return {**result, "outcome": "blocked" if stopped else "nothing", "choices": [], "chosen": None, "title": "" if stopped else title}
    chosen = _chosen(choices, [address for address in (asked, url) if address], url)
    for choice in choices:
        link = choice.pop("url", None)
        if isinstance(link, str) and (full := picture_address(link, url)):   # the same rules as for a picture: web addresses only
            choice["url"] = full
    return {**result, "outcome": "found", "source": source, "choices": choices, "chosen": chosen}


def refused(status: int) -> str:
    return "blocked" if status in BLOCKED else "missing" if status in (404, 410) else "unavailable"
