"""Barcodes, shop pages and pictures, run by test_products.py in a fresh process with disposable storage.

The shop is a table of answers behind the real fetcher: names resolve to what a test
says, and every connection is recorded with the address it went to. The books of
StockScenarios are checked after every test: reading and looking must not change stock.
"""
import asyncio
import csv
import gzip
import io
import json
import os
import sqlite3
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest import mock

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from app.core import outbound
from app.core.paths import DB_PATH
from app.inventory import barcodes, pictures, productpage, stock
from app.main import app
from project_scenarios import new_id, picture
from stock_scenarios import StockScenarios

PUBLIC = "93.184.215.14"
HTML = {"content-type": "text/html; charset=utf-8"}
PNG = {"content-type": "image/png"}


def page(*data, head="", title="Shop"):
    blocks = "".join(f'<script type="application/ld+json">{json.dumps(item)}</script>' for item in data)
    return f"<!doctype html><html><head><title>{title}</title>{head}{blocks}</head><body><h1>Visible</h1></body></html>".encode()


def product(**more):
    return {"@context": "https://schema.org", "@type": "Product", "name": "Harbour Cotton", "brand": {"@type": "Brand", "name": "Harbour"}, **more}


def offer(price="4.99", code="USD", **more):
    return {"@type": "Offer", "price": price, "priceCurrency": code, **more}


VARIANTS = {"@type": "ProductGroup", "name": "Sea &amp; Sky", "brand": "Harbour", "material": "100% cotton", "hasVariant": [
    {"@type": "Product", "name": "Sea & Sky - Blue", "color": "Blue", "size": "100 g / 3.5 oz", "sku": "B1", "gtin12": "036000291452",
     "url": "/p/sea?variant=1", "image": "//img.shop.test/blue.png", "offers": offer("4.50")},
    {"@type": "Product", "name": "Sea & Sky - Red", "color": "Red", "size": "100 g / 3.5 oz", "sku": "R1", "gtin13": "4006381333931",
     "url": "/p/sea?variant=2", "image": "//img.shop.test/red.png", "offers": offer("5.25")}]}


class Shop:
    """Answers for outbound.fetch. routes: "host/path" -> (status, headers, body), a coroutine function or an exception."""

    def __init__(self, test):
        self.hosts, self.routes, self.asked = {"shop.test": [PUBLIC], "img.shop.test": [PUBLIC]}, {}, []
        real = httpx.AsyncClient
        for patch in (mock.patch.object(outbound, "resolve", self.resolve),
                      mock.patch.object(outbound.httpx, "AsyncClient", lambda **options: real(transport=httpx.MockTransport(self.answer), **options))):
            patch.start()
            test.addCleanup(patch.stop)

    def resolve(self, host, port):
        found = self.hosts.get(host) or OSError("unknown host")
        if callable(found):
            found = found()
        if isinstance(found, Exception):
            raise found
        return found

    async def answer(self, request):
        self.asked.append(request)
        found = self.routes.get(request.headers["host"] + request.url.raw_path.decode(), (404, HTML, b""))
        if callable(found):
            found = await found()
        if isinstance(found, Exception):
            raise found
        status, headers, body = found
        return httpx.Response(status, headers=headers, stream=httpx.ByteStream(body))   # raw bytes, as a network sends them


class ProductScenarios(StockScenarios):
    def setUp(self):
        super().setUp()
        self.change("DELETE FROM product_drafts")
        self.shop = Shop(self)

    # ── helpers ──
    def change(self, sql, *values):
        with closing(sqlite3.connect(DB_PATH)) as conn:
            conn.execute(sql, values)
            conn.commit()

    def ask(self, url, client=None):
        return (client or self.ana).post("/api/inventory/pages", json={"url": url})

    def read_page(self, body, url="https://shop.test/p/sea", client=None, status=200, headers=HTML):
        address = httpx.URL(url)
        self.shop.routes[address.host + address.raw_path.decode()] = (status, headers, body)
        return self.ok(self.ask(url, client))

    def parsed(self, *data, url="https://shop.test/p/sea", **more):
        return productpage.read(page(*data, **more), url, url)

    def find(self, barcode, type="", client=None):
        return self.ok((client or self.ana).get("/api/inventory/barcode", params={"barcode": barcode, "type": type}))

    def accept(self, found, choice, quantity="0", operation=None, client=None, **more):
        return (client or self.ana).post("/api/inventory", json={
            "type": "yarn", "unit": "skein", "name": found["choices"][choice]["name"], "quantity": quantity, "operation_id": operation or new_id(),
            "product": {"url": found["asked"], "draft_id": found["draft_id"], "choice": choice}, **more})

    def upload(self, data, client=None):
        return (client or self.ana).post("/api/inventory/pictures", files={"file": ("photo.jpg", data, "image/jpeg")})

    # ── barcodes ──
    def test_digits_are_checked_and_every_spelling_of_a_number_is_the_same_product(self):
        def number(text, type=""):
            return [tuple(item) for item in barcodes.readings(text, type)]
        self.assertEqual(number("036000291452"), [("upca", "036000291452", "0036000291452")])
        self.assertEqual(number("0036000291452"), [("ean13", "0036000291452", "0036000291452")])
        self.assertEqual(number("4 006381-333931"), [("ean13", "4006381333931", "4006381333931")])
        self.assertEqual(number("96385074"), [("ean8", "96385074", "0000096385074")])
        # The four ways in which UPC-E leaves out zeros.
        for short, long in (("04252614", "042100005264"), ("01234531", "012300000451"), ("01234543", "012340000053"), ("01234565", "012345000065")):
            self.assertEqual(number(short, "upce"), [("upce", short, "0" + long)])
            self.assertEqual(number(long), [("upca", long, "0" + long)])
        for wrong in ("036000291453", "4006381333932", "96385075", "12345", "", "٠٣٦٠٠٠٢٩١٤٥٢", "https://shop.test", "4006381333931x", "0" * 40):
            self.assertEqual(number(wrong), [], wrong)
        self.assertEqual(number("036000291452", "ean13"), [])
        # Eight digits can be two products. Both are offered, nothing is picked.
        double = next(text for value in range(10**6) if len(barcodes.readings(text := f"0{value:07d}")) == 2)
        self.assertEqual([item.type for item in barcodes.readings(double)], ["ean8", "upce"])

    def test_a_lot_is_found_by_any_spelling_and_looking_changes_nothing(self):
        blue = self.lot("2", unit="skein", name="Blue", dye_lot="A", barcode="036000291452", barcode_type="upca")
        other = self.lot("1", unit="skein", name="Blue", dye_lot="B", barcode="0036000291452")
        self.assertEqual((blue["barcode"], blue["barcode_type"], other["barcode_type"]), ("036000291452", "upca", "ean13"))
        empty = self.lot("0", name="Gone", barcode=" 0360-0029-1452 ")
        self.ok(self.ana.post(f"/api/inventory/{empty['id']}/archive", json={"archived": True}))
        self.lot(name="Free text", barcode="shelf 036000291452")
        count = "SELECT (SELECT COUNT(*) FROM stock_movements), (SELECT COUNT(*) FROM stock_operations)"
        before = self.rows(count)
        for text, type in (("036000291452", ""), ("0036000291452", "ean13"), ("0 36000 29145 2", "upca")):
            found = [item["id"] for item in self.find(text, type)["matches"]]
            self.assertTrue({blue["id"], other["id"], empty["id"]} <= set(found))
            self.assertEqual(found[-1], empty["id"])   # put away: last
            self.assertFalse(any(item["name"] == "Free text" for item in self.find(text, type)["matches"]))
            for client in (self.ben, self.admin):   # what somebody else has at home is not their business
                self.assertEqual(self.find(text, type, client)["matches"], [])
        self.assertEqual(self.find("5901234123457")["matches"], [])
        for text, type in (("036000291453", ""), ("036000291452", "qr"), ("", "")):
            self.refused(self.ana.get("/api/inventory/barcode", params={"barcode": text, "type": type}), 400, "invalid_barcode")
        self.assertEqual(self.rows(count), before)

    def test_the_type_of_a_barcode_is_kept_and_never_guessed(self):
        for type in ("ean13", "qr"):
            self.refused(self.ana.post("/api/inventory", json={
                "name": "x", "barcode": "036000291452", "barcode_type": type, "operation_id": new_id()}), 400, "invalid_barcode")
        lot = self.lot(barcode="04252614", barcode_type="upce")
        self.assertEqual(lot["barcode_type"], "upce")
        put = lambda **body: self.ok(self.ana.put(f"/api/inventory/{lot['id']}", json=body))
        changed = put(barcode="my own label", version=lot["version"])
        self.assertEqual((changed["barcode"], changed["barcode_type"]), ("my own label", ""))
        self.assertEqual(put(notes="n")["barcode"], "my own label")
        double = next(text for value in range(10**6) if len(barcodes.readings(text := f"0{value:07d}")) == 2)
        self.assertEqual(put(barcode=double)["barcode_type"], "")

    # ── pages ──
    def test_variants_are_offered_and_the_address_says_which_one(self):
        found = self.read_page(page(VARIANTS), "https://shop.test/p/sea?variant=2&ref=mail")
        self.assertEqual((found["outcome"], found["source"], found["site"], found["chosen"]), ("found", "json-ld", "shop.test", 1))
        blue, red = found["choices"]
        self.assertEqual({key: value for key, value in blue.items() if key not in ("size", "sku", "url", "image_url")}, {
            "name": "Sea & Sky", "brand": "Harbour", "variant": "Blue / 100 g / 3.5 oz", "colour": "Blue", "fibre": "100% cotton", "price": "4.50",
            "currency": "USD", "barcode": "036000291452", "barcode_type": "upca", "skein_weight": "100"})   # and nothing that is not stated
        self.assertEqual((red["price"], red["barcode_type"], red["image_url"]), ("5.25", "ean13", "https://img.shop.test/red.png"))
        self.assertIsNone(self.read_page(page(VARIANTS))["chosen"])   # the address does not say: a person has to choose

    def test_the_ways_in_which_shops_write_variants(self):
        by_offer = product(sku="X", offers=[offer("4.00", sku="S1", url="https://shop.test/p/sea?variant=7"), offer("6.00", sku="S2", url="https://shop.test/p/sea?variant=8")])
        found = self.parsed(by_offer, url="https://www.shop.test/p/sea/?variant=8")
        self.assertEqual([(choice["variant"], choice["price"]) for choice in found["choices"]], [("S1", "4.00"), ("S2", "6.00")])
        self.assertEqual(found["chosen"], 1)
        graph = {"@graph": [{"@type": "WebSite", "name": "Shop"}, {"@type": "WebPage", "mainEntity": {"@id": "#p"}},
                            {"@id": "#p", "@type": ["Product", "Thing"], "name": "By reference", "brand": {"@id": "#b"}, "offers": {"@id": "#o"}},
                            {"@id": "#b", "@type": "Brand", "name": "Linked brand"}, {"@id": "#o", **offer("3.00", "EUR")}]}
        [choice] = self.parsed(graph)["choices"]
        self.assertEqual((choice["name"], choice["brand"], choice["price"], choice["currency"]), ("By reference", "Linked brand", "3.00", "EUR"))
        # What a page recommends, lists or reviews is not the product.
        self.assertEqual(len(self.parsed(product(isRelatedTo=product(name="Other"), review={"itemReviewed": product(name="Third")}))["choices"]), 1)
        self.assertEqual(self.parsed({"@type": "ItemList", "itemListElement": [{"item": product()}]})["outcome"], "nothing")
        two = self.parsed(product(name="One"), product(name="Two"))
        self.assertEqual(([choice["name"] for choice in two["choices"]], two["chosen"]), (["One", "Two"], None))

    def test_prices_are_exact_or_unknown(self):
        for value, expected in (("4.99", "4.99"), (4.5, "4.50"), (1299, "1299.00"), ("4,99", "4.99"), ("1,299.50", "1299.50"), ("1.299,50", "1299.50"), ("4.990", "4.99"),
                                ("1,299", None), ("1.299", None), ("$4.99", None), ("from 3", None), ("-1", None), ("", None), (True, None), ("1e3", None), ("4.999", None)):
            self.assertEqual(productpage.price(value), expected, value)

        def stated(**more):
            [choice] = self.parsed(product(**more))["choices"]
            return choice.get("price"), choice.get("currency")
        self.assertEqual(stated(offers=offer("49.90", "nok")), ("49.90", "NOK"))
        for code in ("", "$"):   # a number without a currency is no price
            self.assertEqual(stated(offers=offer("49.90", code)), (None, None))
        self.assertEqual(stated(offers=[offer("4.00"), offer("5.00")]), (None, None))
        self.assertEqual(stated(offers=[offer("4.00"), offer("4.00")]), ("4.00", "USD"))
        self.assertEqual(stated(offers={"@type": "AggregateOffer", "lowPrice": "4.00", "highPrice": "9.00", "priceCurrency": "USD"}), (None, None))
        self.assertEqual(stated(offers={"@type": "AggregateOffer", "lowPrice": "4.00", "priceCurrency": "USD", "offerCount": 3}), (None, None))
        per_100 = {"@type": "UnitPriceSpecification", "price": "8.00", "priceCurrency": "EUR", "referenceQuantity": {"value": 100, "unitCode": "GRM"}}
        old = {"price": "6.00", "priceCurrency": "EUR", "priceType": "https://schema.org/StrikethroughPrice"}
        self.assertEqual(stated(offers={"@type": "Offer", "priceSpecification": [per_100, old, {"price": "4.00", "priceCurrency": "EUR"}]}), ("4.00", "EUR"))
        self.assertEqual(stated(), (None, None))

    def test_measurements_need_a_clear_statement(self):
        def stated(*properties, **more):
            [choice] = self.parsed(product(additionalProperty=[{"name": name, "value": value} for name, value in properties], **more))["choices"]
            return {key: choice[key] for key in ("skein_weight", "skein_length", "weight_class", "hook_size", "fibre") if key in choice}
        self.assertEqual(stated(("Net Weight", "3.5 oz / 100 g"), ("Yardage", "170 yds"), ("Yarn Weight", "4 - Medium"), ("Fiber Content", "Wool")),
                         {"skein_weight": "100", "skein_length": "155.448", "weight_class": "4", "fibre": "Wool"})
        self.assertEqual(stated(("Net weight", "1,5 oz")), {"skein_weight": "42.524"})
        self.assertEqual(stated(("Hook size", "H-8 / 5.0 mm")), {"hook_size": "5"})
        self.assertEqual(stated(("Net weight", "50 g or 100 g"), ("Length", "6 in"), ("Yarn weight", "Worsted")), {})
        self.assertEqual(stated(weight={"value": 0.3, "unitCode": "KGM"}), {})   # usually the weight of the parcel
        self.assertEqual(stated(size="50 g"), {"skein_weight": "50"})

    def test_pages_without_usable_data_say_why(self):
        for body, outcome in ((page(title="Harbour Cotton"), "nothing"), (b"", "nothing"), (page(title="Robot Check"), "blocked"),
                              (b"<html><form action='/errors/validateCaptcha'></form></html>", "blocked"),
                              (b'<script type="application/ld+json">{"@type": "Product", "name": </script>', "nothing"),
                              (page({"@type": "Product"}), "nothing"), (page([[], None, 3, "x"], {"@type": 7, "@graph": "no"}), "nothing"),
                              (b'<script type="application/ld+json">' + b"[" * 100_000 + b"</script>", "nothing"),
                              (b'<meta property="og:title" content="Our shop"><meta property="og:type" content="website">', "nothing")):
            found = self.read_page(body)
            self.assertEqual((found["outcome"], found["choices"], found["chosen"], found["site"]), (outcome, [], None, "shop.test"), body[:80])
        self.change("DELETE FROM product_drafts")
        # A title is shown for what it is, and never becomes a product.
        self.assertEqual(self.read_page(page(title="Sea &amp; <b>Sky</b>\n 100 g"))["title"], "Sea & Sky 100 g")
        self.assertEqual(self.read_page(page(title="Robot Check"))["title"], "")
        self.assertNotIn("title", self.read_page(page(product(), title="Our shop")))
        self.change("DELETE FROM product_drafts")
        for status, outcome in ((403, "blocked"), (429, "blocked"), (503, "blocked"), (404, "missing"), (410, "missing"), (500, "unavailable")):
            self.assertEqual(self.read_page(page(product()), status=status)["outcome"], outcome, status)
        self.assertEqual(self.read_page(b"%PDF", headers={"content-type": "application/pdf"})["outcome"], "nothing")
        # A broken block or one that contains itself does not spoil the good one.
        loop = {"@id": "#a", "@type": "ProductGroup", "name": "Loop", "hasVariant": {"@id": "#a"}}
        good = b'<script type="application/ld+json">{bad</script>' + page(loop, product())
        self.assertIn("Harbour Cotton", [choice["name"] for choice in productpage.read(good, "https://shop.test/")["choices"]])

    def test_open_graph_products_and_hostile_text(self):
        head = ('<meta property="og:type" content="product"><meta property="og:title" content="Tagged &amp; plain"><meta property="og:image" content="/a.png">'
                '<meta property="product:price:amount" content="3,50"><meta property="product:price:currency" content="EUR">')
        found = self.read_page(page(head=head))
        self.assertEqual(found["source"], "opengraph")
        self.assertEqual(found["choices"], [{"name": "Tagged & plain", "image_url": "https://shop.test/a.png", "price": "3.50", "currency": "EUR"}])
        [choice] = self.parsed(product(name="<img src=x onerror=alert(1)>Wool‮\x00 &lt;b&gt;", url="javascript:alert(1)",
                                       image=["javascript:alert(1)", {"url": "data:text/html,x"}], color="c" * 999))["choices"]
        self.assertEqual((choice["name"], choice.get("url"), choice.get("image_url"), len(choice["colour"])), ("Wool", None, None, 200))

    def test_text_in_another_character_set(self):
        body = '<html><head><script type="application/ld+json">{"@type":"Product","name":"Blåbær"}</script></head></html>'.encode("iso-8859-1")
        self.assertEqual(self.read_page(body, headers={"content-type": "text/html; charset=iso-8859-1"})["choices"][0]["name"], "Blåbær")

    # ── what may be reached ──
    def test_private_destinations_are_refused_wherever_they_appear(self):
        hosts = {"inside.test": ["10.0.0.5"], "mixed.test": [PUBLIC, "127.0.0.1"], "six.test": ["::1"], "mapped.test": ["::ffff:192.168.1.1"], "nat.test": ["64:ff9b::a00:5"],
                 "to4.test": ["2002:a00:5::1"], "cloud.test": ["169.254.169.254"], "shared.test": ["100.64.0.1"], "nowhere.test": ["0.0.0.0"], "cast.test": ["224.0.0.1"],
                 "link.test": ["fe80::1%eth0"]}
        self.shop.hosts.update(hosts)
        for host in hosts:
            self.refused(self.ask(f"https://{host}/x"), 400, "not_allowed")
            self.shop.routes["shop.test/go"] = (302, {"location": f"https://{host}/x"}, b"")
            self.refused(self.ask("https://shop.test/go"), 400, "not_allowed")
        self.assertEqual({request.headers["host"] for request in self.shop.asked}, {"shop.test"})   # nothing else was connected to
        for url, code in (("file:///etc/passwd", "invalid_url"), ("ftp://shop.test/", "invalid_url"), ("javascript:alert(1)", "invalid_url"), ("shop.test/p", "invalid_url"),
                          ("https://user:secret@shop.test/", "invalid_url"), ("https://shop.test:8080/", "not_allowed"), ("https:///x", "invalid_url"),
                          ("https://shop.test/" + "a" * 1983, "invalid_request")):
            self.refused(self.ask(url), 400, code)
        for target, code in (("http://shop.test/plain", "not_allowed"), ("file:///etc/passwd", "invalid_url"), ("https://a:b@shop.test/", "invalid_url")):
            self.shop.routes["shop.test/go"] = (302, {"location": target}, b"")
            self.refused(self.ask("https://shop.test/go"), 400, code)

    def test_the_checked_address_is_the_one_that_is_used(self):
        answers = iter([[PUBLIC], ["127.0.0.1"]])   # a name that changes its mind after it was checked
        self.shop.hosts["turncoat.test"] = lambda: next(answers)
        self.assertEqual(self.read_page(page(product()), "https://turncoat.test/p")["outcome"], "found")
        [request] = self.shop.asked
        self.assertEqual((request.url.host, request.headers["host"], request.extensions["sni_hostname"]), (PUBLIC, "turncoat.test", "turncoat.test"))

    def test_the_shop_learns_nothing_about_the_person(self):
        self.shop.routes["shop.test/one"] = (302, {"location": "/two", "set-cookie": "track=1; Path=/"}, b"")
        self.shop.routes["shop.test/two"] = (200, {**HTML, "set-cookie": "track=2"}, page(product(image="/i.png")))
        self.shop.routes["shop.test/i.png"] = (200, PNG, picture("red"))
        found = self.ok(self.ask("https://shop.test/one#private"))
        self.ok(self.ana.post(f"/api/inventory/pages/{found['draft_id']}/picture", json={"choice": 0}))
        self.assertEqual(len(self.shop.asked), 3)
        for request in self.shop.asked:
            self.assertEqual(set(request.headers), {"host", "user-agent", "accept", "accept-encoding", "accept-language", "connection"})
            self.assertNotIn("private", str(request.url))
            self.assertIn("StitchStudio", request.headers["user-agent"])

    def test_an_answer_has_limits(self):
        def fetch(limit=1000, path="/big"):
            return asyncio.run(outbound.fetch(f"https://shop.test{path}", ("text/html",), limit))

        def refused(code, *arguments, **more):
            with self.assertRaises(outbound.OutboundError) as caught:
                fetch(*arguments, **more)
            self.assertEqual(caught.exception.code, code)
        self.shop.routes["shop.test/big"] = (200, HTML, b"x" * 1001)
        refused("too_large")
        self.assertEqual(len(fetch(1001).body), 1001)
        packed = {**HTML, "content-encoding": "gzip"}
        self.shop.routes["shop.test/big"] = (200, packed, gzip.compress(b"x" * 50_000_000))
        refused("too_large", 100_000)
        self.shop.routes["shop.test/big"] = (200, packed, gzip.compress(b"small"))
        self.assertEqual(fetch().body, b"small")
        for headers in ({"content-type": "application/zip"}, {}, {**HTML, "content-encoding": "br"}):
            self.shop.routes["shop.test/big"] = (200, headers, b"x")
            refused("wrong_type")
        self.shop.routes["shop.test/loop"] = (302, {"location": "/loop"}, b"")
        before = len(self.shop.asked)
        refused("unavailable", path="/loop")
        self.assertEqual(len(self.shop.asked) - before, 6)

        async def forever():
            await asyncio.sleep(30)
        self.shop.routes["shop.test/slow"] = forever
        started = time.monotonic()
        with mock.patch.object(outbound, "SECONDS", 0.2):
            self.assertEqual(self.ok(self.ask("https://shop.test/slow"))["outcome"], "unavailable")
        self.assertLess(time.monotonic() - started, 5)
        self.shop.routes["shop.test/down"] = httpx.ConnectError("refused")
        for url in ("https://shop.test/down", "https://unknown.test/"):
            self.assertEqual(self.ok(self.ask(url))["outcome"], "unavailable")

    def test_one_person_cannot_keep_the_server_busy(self):
        answers = [self.ask("https://shop.test/none") for _ in range(11)]
        self.assertEqual([answer.status_code for answer in answers], [200] * 10 + [429])
        self.assertEqual(answers[-1].json()["detail"]["code"], "too_many")
        self.assertEqual(self.ask("https://shop.test/none", self.ben).status_code, 200)

    # ── confirming ──
    def test_reading_a_page_changes_nothing_and_confirming_keeps_what_it_said(self):
        self.shop.routes["img.shop.test/red.png"] = (200, PNG, picture("red"))
        count = "SELECT (SELECT COUNT(*) FROM inventory_items), (SELECT COUNT(*) FROM stock_movements), (SELECT COUNT(*) FROM stock_operations)"
        before, url = self.rows(count), "https://shop.test/p/sea?variant=2"
        found = self.read_page(page(VARIANTS), url)
        copy = self.ok(self.ana.post(f"/api/inventory/pages/{found['draft_id']}/picture", json={"choice": 1}))["picture"]
        self.assertEqual(self.rows(count), before)

        request = {"operation": new_id(), "name": "My red", "picture": copy, "barcode": "4006381333931"}
        lot = self.ok(self.accept(found, 1, **request))
        self.assertEqual((lot["on_hand"], lot["name"], lot["price"], lot["dye_lot"], lot["picture"]), ("0", "My red", None, "", copy))
        self.assertEqual(self.movements(lot["id"]), [])
        said = lot["product"]["page"]
        self.assertEqual((lot["product"]["url"], lot["product"]["read_at"]), (url, found["read_at"]))
        self.assertEqual([said[key] for key in ("name", "variant", "price", "currency", "sku", "source", "site")],
                         ["Sea & Sky", "Red / 100 g / 3.5 oz", "5.25", "USD", "R1", "json-ld", "shop.test"])
        # The same request again, also after the draft is gone, is the same lot.
        self.change("DELETE FROM product_drafts")
        self.assertEqual(self.ok(self.accept(found, 1, **request))["id"], lot["id"])
        self.refused(self.accept(found, 0, **request), 409, "operation_reused")
        self.refused(self.accept(found, 1), 410, "draft_expired")
        # Nobody else sees the picture. The page's price is in the export, and is not the price paid.
        for client in (self.ben, self.admin):
            self.refused(client.get(f"/api/inventory/pictures/{copy}"), 404, "picture_not_found")
        image = self.ana.get(f"/api/inventory/pictures/{copy}")
        self.assertEqual((image.status_code, image.headers["content-type"], image.headers["cache-control"]), (200, "image/jpeg", "no-store"))
        [row] = [row for row in csv.DictReader(io.StringIO(self.ana.get("/api/inventory/export.csv").text.lstrip("﻿"))) if row["id"] == lot["id"]]
        self.assertEqual([row[key] for key in ("barcode_type", "price_per_skein_or_piece", "product_page_price", "product_page_currency", "product_url")],
                         ["ean13", "", "5.25", "USD", url])
        # The next look at this product starts with the lot that is already there: by its barcode, and by its address.
        self.assertIn(lot["id"], [item["id"] for item in self.read_page(page(VARIANTS))["matches"]])
        self.assertIn(lot["id"], [item["id"] for item in self.read_page(b"", url)["matches"]])

    def test_repeated_receipts_of_a_scanned_product_count_once(self):
        lot = self.lot("1", unit="skein", barcode="5012345678900")
        operation = new_id()
        for _ in range(5):
            self.assertEqual(self.find("5012345678900")["matches"][0]["id"], lot["id"])
        with ThreadPoolExecutor(6) as pool:
            answers = list(pool.map(lambda _: self.buy(lot["id"], "2", operation).status_code, range(6)))
        self.assertEqual(answers, [200] * 6)
        self.assertEqual(self.levels(lot["id"])[0], "3")
        self.assertEqual([row["kind"] for row in self.movements(lot["id"])], ["purchase", "opening"])

    def test_a_request_from_before_this_version_is_still_recognised(self):
        """Sent before an upgrade and repeated after it: the fingerprint below was made by the version before this one."""
        body = {"operation_id": "from-the-version-before", "type": "yarn", "unit": "skein", "name": "Old request", "barcode": "036000291452", "quantity": "2"}
        with mock.patch.object(stock, "_key", lambda user, request_id: request_id):   # what it was then
            first = self.ok(self.ana.post("/api/inventory", json=body))
        [[known]] = self.rows("SELECT fingerprint FROM stock_operations WHERE operation_id=?", body["operation_id"])
        self.assertEqual(known, "ae008bc14f21ebf03d2c39154b6be895ee01ee055ab651e197b23128bde16c2c")
        again = self.ok(self.ana.post("/api/inventory", json=body))
        self.assertEqual((again["id"], again["on_hand"], again["barcode_type"]), (first["id"], "2", "upca"))
        self.assertNotEqual(self.ok(self.ben.post("/api/inventory", json=body))["id"], first["id"])   # the same id from somebody else is another request

    def test_links_can_be_kept_changed_and_removed(self):
        found = self.read_page(page(title="Robot Check"))
        lot = self.lot(product={"url": found["asked"]})   # the page could not be read, the link is kept
        self.assertEqual(lot["product"], {"url": "https://shop.test/p/sea", "read_at": None, "page": {}})
        put = lambda **body: self.ana.put(f"/api/inventory/{lot['id']}", json=body)
        read = self.read_page(page(product(offers=offer())))
        confirmed = {"url": read["asked"], "draft_id": read["draft_id"], "choice": 0}
        changed = self.ok(put(product=confirmed, version=lot["version"]))
        self.assertEqual((changed["product"]["page"]["price"], changed["version"]), ("4.99", lot["version"] + 1))
        self.assertEqual(self.ok(put(product={"url": read["asked"]}, notes="n"))["product"], changed["product"])   # saved again as it is
        self.assertEqual(self.ok(put(notes="m"))["product"], changed["product"])
        other = {"url": "https://other.test/x"}
        self.assertEqual(self.ok(put(product=other))["product"], {**other, "read_at": None, "page": {}})
        for wrong in ({**confirmed, **other}, {**confirmed, "choice": 5}, {**confirmed, "price": "0.01"}):
            self.refused(put(product=wrong), 400, "invalid_request")
        for url in ("javascript:alert(1)", "https://a:b@shop.test/", "notes"):
            self.refused(put(product={"url": url}), 400, "invalid_url")
        self.assertIsNone(self.ok(put(product=None))["product"])
        empty = self.lot("0", product=other)
        self.assertEqual(self.ana.delete(f"/api/inventory/{empty['id']}").status_code, 200)
        self.assertEqual(self.rows("SELECT * FROM product_links WHERE item_id=?", empty["id"]), [])

    def test_drafts_are_private(self):
        self.shop.routes["shop.test/i.png"] = (200, PNG, picture("orange"))
        found = self.read_page(page(product(image="/i.png")))
        copy = self.ok(self.ana.post(f"/api/inventory/pages/{found['draft_id']}/picture", json={"choice": 0}))["picture"]
        self.assertEqual(self.ana.get(f"/api/inventory/pictures/{copy}").status_code, 200)
        self.refused(self.ben.get(f"/api/inventory/pictures/{copy}"), 404, "picture_not_found")
        self.refused(self.ben.post(f"/api/inventory/pages/{found['draft_id']}/picture", json={"choice": 0}), 410, "draft_expired")
        self.refused(self.accept(found, 0, client=self.ben), 410, "draft_expired")
        self.refused(self.ben.post("/api/inventory", json={"name": "x", "picture": copy, "operation_id": new_id()}), 410, "draft_expired")
        stranger = TestClient(app)
        for method, path in (("GET", "/barcode?barcode=036000291452"), ("POST", "/pages"), ("POST", f"/pages/{found['draft_id']}/picture"), ("POST", "/pictures"),
                             ("GET", f"/pictures/{copy}")):
            self.assertIn(stranger.request(method, "/api/inventory" + path, json={} if method == "POST" else None).status_code, (401, 403), path)
        without_token = TestClient(app, cookies=dict(self.ana.cookies))
        self.assertEqual(self.ask("https://shop.test/", without_token).status_code, 403)

    # ── pictures ──
    def test_a_photo_is_drawn_again_without_its_records(self):
        records = Image.Exif()
        records[0x0112] = 6   # turned by 90 degrees
        records[0x010F] = "Secret camera"
        buffer = io.BytesIO()
        Image.effect_noise((2400, 1200), 40).convert("RGB").save(buffer, "JPEG", exif=records, comment=b"secret comment")
        self.assertIn(b"Secret camera", buffer.getvalue())
        name = self.ok(self.upload(buffer.getvalue()))["picture"]
        stored = (pictures.FOLDER / name).read_bytes()
        with Image.open(io.BytesIO(stored)) as image:
            self.assertEqual((image.format, image.size, len(image.getexif())), ("JPEG", (800, 1600), 0))
            self.assertNotIn("comment", image.info)
        self.assertNotIn(b"Secret camera", stored)
        lot = self.lot(picture=name)
        self.assertEqual(lot["picture"], name)
        put = lambda client, **body: client.put(f"/api/inventory/{lot['id']}", json=body)
        self.assertEqual(self.ok(put(self.ana, notes="n"))["picture"], name)
        self.change("DELETE FROM product_drafts")
        self.assertEqual(self.ok(put(self.ana, picture=name))["picture"], name)   # unchanged
        self.refused(put(self.ben, picture=name), 404, "item_not_found")
        self.assertEqual(self.ok(put(self.ana, picture=""))["picture"], "")
        for wrong in (name, "../recipes.db", 7):
            self.refused(put(self.ana, picture=wrong), 410, "draft_expired")
        see_through = io.BytesIO()
        Image.new("RGBA", (40, 40), (0, 0, 0, 0)).save(see_through, "PNG")
        with Image.open(pictures.FOLDER / self.ok(self.upload(see_through.getvalue()))["picture"]) as image:
            self.assertGreater(min(image.getpixel((20, 20))), 250)   # white paper, not black

    def test_files_that_are_no_pictures_are_refused(self):
        gif, huge = io.BytesIO(), io.BytesIO()
        Image.new("RGB", (40, 40)).save(gif, "GIF")
        Image.new("1", (9000, 9000)).save(huge, "PNG")   # a small file with 81 million pixels
        for data in (b"<svg onload=alert(1)>", b"\xff\xd8\xff nonsense", gif.getvalue(), huge.getvalue(), picture("red")[:60]):
            self.refused(self.upload(data), 400, "invalid_picture")
        with mock.patch.object(pictures, "MAX_BYTES", 50):
            self.refused(self.upload(picture("red")), 413, "picture_too_large")
        found = self.read_page(page(product(image="/i.png")))
        self.shop.hosts["inside.test"] = ["192.168.0.1"]
        for answer in ((200, PNG, b"<html>"), (200, {"content-type": "image/svg+xml"}, b"<svg/>"), (302, {"location": "https://inside.test/i.png"}, b""), (404, PNG, b"")):
            self.shop.routes["shop.test/i.png"] = answer
            self.refused(self.ana.post(f"/api/inventory/pages/{found['draft_id']}/picture", json={"choice": 0}), 422, "picture_unavailable")
        self.assertNotIn("inside.test", {request.headers["host"] for request in self.shop.asked})

    def test_old_drafts_and_unused_files_are_cleaned_up(self):
        kept, dropped = (self.ok(self.upload(picture(colour)))["picture"] for colour in ("navy", "teal"))
        self.lot(picture=kept)
        self.change("UPDATE product_drafts SET created_at='2020-01-01'")
        for name in (kept, dropped):
            os.utime(pictures.FOLDER / name, (1, 1))
        self.ok(self.upload(picture("pink")))   # forgets the old drafts
        self.assertEqual(self.rows("SELECT COUNT(*) FROM product_drafts"), [(1,)])
        self.ok(self.upload(picture("plum")))
        self.assertEqual([(pictures.FOLDER / name).exists() for name in (kept, dropped)], [True, False])

    # ── the yarn form of the earlier version ──
    def test_the_older_import_uses_the_same_way_out(self):
        self.shop.hosts["inside.test"] = ["10.0.0.5"]
        scrape = lambda url: self.ana.post("/api/yarns/scrape", json={"url": url})
        for url in ("https://inside.test/products/wool", "file:///etc/passwd", ""):
            self.assertEqual(scrape(url).status_code, 400)
        self.assertEqual(self.shop.asked, [])
        self.shop.routes["img.shop.test/w.png"] = (200, PNG, picture("green"))
        self.shop.routes["shop.test/products/wool.json"] = (200, {"content-type": "application/json"}, json.dumps({"product": {
            "title": "Wool", "vendor": "Farm", "body_html": "<li>Yardage: 200 m</li>", "images": [{"src": "https://img.shop.test/w.png"}]}}).encode())
        found = self.ok(scrape("https://shop.test/collections/all/products/wool?x=1"))
        self.assertEqual((found["name"], found["seller"], found["yardage"]), ("Wool", "Farm", "200 m"))
        self.assertEqual(self.ana.get(found["image_url"]).headers["content-type"], "image/jpeg")
        self.shop.routes["shop.test/p/plain"] = (200, HTML, b"<h1>Plain wool</h1><li>Composition: wool</li>")
        self.assertEqual(self.ok(scrape("https://shop.test/p/plain")), {"name": "Plain wool", "wool_type": "wool"})
        self.assertEqual(scrape("https://shop.test/p/none").status_code, 422)


# The rules of the parent class have their own run in test_stock.py.
for inherited in [name for name in dir(StockScenarios) if name.startswith("test_")]:
    setattr(ProductScenarios, inherited, None)
del StockScenarios

if __name__ == "__main__":
    unittest.main()
