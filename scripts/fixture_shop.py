"""A pretend shop for `smoke_compose.py --suite scan`. It runs in a container of its own, on an isolated
network whose addresses look public, so the app under test reaches it through its real checks.
Every request is written to the log with its headers: that is how the suite sees what a shop learns.
"""
import io
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image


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
