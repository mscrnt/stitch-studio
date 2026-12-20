"""A pretend shop for `smoke_compose.py --suite scan`, and a pretend pattern site for `--suite library`. It runs in a container of its own, on an isolated
network whose addresses look public, so the app under test reaches it through its real checks.
Every request is written to the log with its headers: that is how the suite sees what a shop learns.
"""
import io
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

ROUNDS = "".join(f"<li>Round {number}: *sc 1, inc* × 6, join with sl st.</li>" for number in range(1, 13))
SUNBURST = f"""<!doctype html><html><head><title>Sunburst square | Little Hooks</title><meta property="og:title" content="Sunburst square">
<meta property="og:site_name" content="Little Hooks"><meta name="author" content="Nora Lind"><script>window.stolen = 1</script></head>
<body><nav>Menu Shop Cart</nav><article><h1>&#129526; Sunburst square</h1><p>Hook size: 4 mm</p><img src="/one.png"><img src="http://img.shop.test/blue.png">
<h2>Instructions</h2><ul>{ROUNDS}</ul><h2>About this practice</h2><p>Background outside the instructions.</p>
<script>window.stolen = 2</script><div style="display:none">hidden words</div></article><aside>Newsletter</aside></body></html>"""


def picture(colour):
    buffer = io.BytesIO()
    Image.new("RGB", (900, 700), colour).save(buffer, "PNG")
    return buffer.getvalue()


def variant(number, colour, price, barcode):
    return {"@type": "Product", "name": f"Harbour Cotton - {colour}", "color": colour, "sku": f"HC-{number}", "gtin13": barcode,
            "url": f"/p/harbour?variant={number}", "image": f"http://img.shop.test/{colour.lower()}.png",
            "offers": {"@type": "Offer", "price": price, "priceCurrency": "USD"}}


def page(*data, title="Shop"):
    blocks = "".join(f'<script type="application/ld+json">{json.dumps(item)}</script>' for item in data)
    return (200, "text/html; charset=utf-8", f"<!doctype html><title>{title}</title>{blocks}<script>document.title = 'ran'</script>".encode())


HARBOUR = {"@context": "https://schema.org", "@type": "ProductGroup", "name": "Harbour Cotton", "brand": {"@type": "Brand", "name": "Harbour & Sons"},
           "material": "100% cotton", "additionalProperty": [{"name": "Net Weight", "value": "3.5 oz / 100 g"}, {"name": "Length", "value": "230 yards"}],
           "hasVariant": [variant(1, "Blue", "4.50", "0036000291452"), variant(2, "Red", "5.25", "4006381333931")]}
ANSWERS = {
    "shop.test/p/harbour": page(HARBOUR),
    "shop.test/p/robot": page(title="Robot Check"),
    "shop.test/p/denied": (403, "text/html", b"No"),
    "shop.test/p/empty": page(title="Harbour Cotton"),
    "img.shop.test/blue.png": (200, "image/png", picture("steelblue")),
    "patterns.test/sunburst": (200, "text/html; charset=utf-8", SUNBURST.encode()),
    "patterns.test/robot": page(title="Robot Check"),
    "patterns.test/members": (200, "text/html", b"<html><body><form><input type=password></form>Sign in to see this</body></html>"),
    "patterns.test/empty": (200, "text/html", b"<html><body><div id=root></div><script>render()</script></body></html>"),
    "patterns.test/film.mp4": (200, "video/mp4", b"\x00\x00\x00\x18ftypmp42" + bytes(2000)),
    "img.shop.test/red.png": (200, "image/png", picture("firebrick")),
}


class Shop(BaseHTTPRequestHandler):
    def do_GET(self):
        print(json.dumps({"host": self.headers["host"], "path": self.path, "headers": sorted(name.lower() for name in self.headers)}), flush=True)
        if self.path == "/go-inside":
            self.send_response(302)
            self.send_header("Location", "http://app/api/health")
            self.end_headers()
            return
        if self.headers["host"] == "patterns.test" and self.path == "/files/cowl.pdf":
            ANSWERS["patterns.test/files/cowl.pdf"] = (200, "application/pdf", open("/cowl.pdf", "rb").read())
        status, kind, body = ANSWERS.get(self.headers["host"] + self.path.partition("?")[0], (404, "text/html", b""))
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Set-Cookie", "visitor=1; Path=/")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *arguments):
        pass


ThreadingHTTPServer(("0.0.0.0", 80), Shop).serve_forever()
