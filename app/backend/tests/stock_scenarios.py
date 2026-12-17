"""Household stock, project materials and shopping, run by test_stock.py in a fresh process with disposable storage.

assert_books() is the judge: it recomputes every balance from the immutable
movements and the holds, over a connection of its own.
"""
import csv
import io
import sqlite3
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from decimal import Decimal

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.paths import DB_PATH, YARN_DIR
from app.inventory import materials, service as inventory, shopping
from app.main import app
from project_scenarios import Household, new_id, picture


class StockScenarios(Household):
    def setUp(self):
        self.addCleanup(self.assert_books)

    # ── helpers ──
    def assert_books(self):
        for item, unit, on_hand, reserved, moved, held, last in self.rows("""
                SELECT i.id, i.unit, b.on_hand, b.reserved,
                       (SELECT COALESCE(SUM(delta), 0) FROM stock_movements WHERE item_id=i.id),
                       (SELECT COALESCE(SUM(quantity), 0) FROM stock_reservations WHERE item_id=i.id),
                       (SELECT on_hand_after FROM stock_movements WHERE item_id=i.id ORDER BY seq DESC LIMIT 1)
                FROM inventory_items i LEFT JOIN stock_balances b ON b.item_id=i.id"""):
            self.assertEqual((on_hand, reserved), (moved, held), item)
            self.assertEqual(last or 0, on_hand)
            self.assertTrue(0 <= reserved <= on_hand)
            self.assertFalse(unit == "each" and (on_hand % 1000 or reserved % 1000))
        self.assertEqual(self.rows("""SELECT r.project_id FROM stock_reservations r JOIN project_sessions p ON p.id=r.project_id
                                      WHERE p.status NOT IN ('planned', 'active', 'paused')"""), [])

    def lot(self, quantity="10", client=None, **fields):
        return self.ok((client or self.ana).post("/api/inventory", json={
            "type": "yarn", "unit": "g", "name": "Merino", "quantity": quantity, "operation_id": new_id(), **fields}))

    def own_project(self, client=None, recipe=None, **fields):
        return self.project(recipe or self.pattern(), client, **fields)["id"]

    def levels(self, item_id):
        item = self.ok(self.ana.get(f"/api/inventory/{item_id}"))
        return item["on_hand"], item["reserved"], item["available"]

    def movements(self, item_id):
        return [row for row in self.ok(self.ana.get(f"/api/inventory/{item_id}/log")) if row["kind"] != "legacy"]

    def reserve(self, project, item, quantity, expected="0", client=None, operation=None):
        return (client or self.ana).put(f"/api/projects/{project}/materials/{item}", json={
            "operation_id": operation or new_id(), "quantity": quantity, "expected": expected})

    def use(self, project, item, quantity, beyond="0", client=None, operation=None, **more):
        return (client or self.ana).post(f"/api/projects/{project}/materials/{item}/use", json={
            "operation_id": operation or new_id(), "quantity": quantity, "beyond_reservation": beyond, **more})

    def give_back(self, project, item, quantity, client=None, operation=None):
        return (client or self.ana).post(f"/api/projects/{project}/materials/{item}/return", json={
            "operation_id": operation or new_id(), "quantity": quantity})

    def buy(self, item, quantity, operation=None, client=None, **more):
        return (client or self.ana).post(f"/api/inventory/{item}/purchases", json={
            "operation_id": operation or new_id(), "quantity": quantity, **more})

    def adjust(self, item, change, operation=None, client=None):
        return (client or self.ana).post(f"/api/inventory/{item}/adjust", json={
            "operation_id": operation or new_id(), "change": change, "reason": "Counted again"})

    def undo(self, movement, client=None, operation=None):
        return (client or self.ana).post(f"/api/inventory/movements/{movement}/reverse", json={"operation_id": operation or new_id()})

    def entry(self, client=None, **fields):
        operation = fields.pop("operation_id", new_id())
        name = fields.pop("name", f"Entry {operation}")
        listed = self.ok((client or self.ana).post("/api/shopping", json={
            "operation_id": operation, "name": name, "unit": "skein", "quantity": "2", **fields}))["entries"]
        return next(item for item in listed if item["name"] == name)

    def receive(self, entry, item, quantity, operation=None):
        return self.ana.post(f"/api/shopping/{entry}/receipts", json={
            "operation_id": operation or new_id(), "item_id": item, "quantity": quantity})

    def at_once(self, *calls):
        """Run the calls on threads that start together, each with its own database connection."""
        barrier = threading.Barrier(len(calls))

        def run(call):
            barrier.wait()
            try:
                return call()
            except HTTPException as error:
                return error.detail["code"]
        with ThreadPoolExecutor(len(calls)) as pool:
            return list(pool.map(run, calls))

    # ── the everyday way ──
    def test_two_projects_of_one_pattern_share_a_lot(self):
        item, recipe = self.lot("250", dye_lot="A12")["id"], self.pattern()
        first, second = self.own_project(recipe=recipe), self.own_project(recipe=recipe)
        self.ok(self.reserve(first, item, "100.5"))
        self.ok(self.reserve(second, item, "50"))
        self.assertEqual(self.levels(item), ("250", "150.5", "99.5"))
        self.assertEqual(len(self.movements(item)), 1)   # holding is not using
        state = self.ok(self.use(first, item, "40.25"))
        self.assertEqual([(lot["reserved"], lot["used"]) for lot in state["lots"]], [("60.25", "40.25")])
        self.assertEqual(self.levels(item), ("209.75", "110.25", "99.5"))
        other = self.ok(self.ana.get(f"/api/projects/{second}/materials"))["lots"][0]
        self.assertEqual((other["reserved"], other["used"]), ("50", "0"))
        self.ok(self.reserve(first, item, "0", expected="60.25"))
        self.assertEqual(self.levels(item), ("209.75", "50", "159.75"))
        self.refused(self.reserve(first, item, "5", expected="60.25"), 409, "stale")
        self.ok(self.give_back(first, item, "10.25"))
        self.refused(self.give_back(first, item, "30.001"), 409, "more_than_used")
        self.assertEqual([(row["kind"], row["change"]) for row in self.movements(item)],
                         [("return", "10.25"), ("consumption", "-40.25"), ("opening", "250")])

    def test_hooks_are_lent_and_supplies_are_used_up(self):
        hook = self.lot("1", type="tool", category="hook", unit="each", name="Hook", hook_size="3.5", hook_type="standard")
        eyes = self.lot("6", type="supply", category="eyes", unit="each", name="Eyes")
        self.assertEqual((hook["hook_size"], hook["reusable"], eyes["reusable"]), ("3.5", True, False))
        project, other = self.own_project(), self.own_project()
        self.ok(self.reserve(project, hook["id"], "1"))
        self.refused(self.reserve(other, hook["id"], "1"), 409, "not_enough_stock")
        self.refused(self.use(project, hook["id"], "1"), 409, "reusable")
        self.ok(self.use(project, eyes["id"], "2", beyond="2"))
        version = self.read(project)["version"]
        self.ok(self.ana.put(f"/api/projects/{project}", json={"version": version, "status": "completed"}))
        self.assertEqual((self.levels(hook["id"]), self.levels(eyes["id"])), (("1", "0", "1"), ("4", "0", "4")))
        self.refused(self.use(project, eyes["id"], "0.5"), 400, "whole_pieces")
        self.refused(self.ana.post("/api/inventory", json={"type": "tool", "unit": "g", "name": "x"}), 400, "invalid_request")

    def test_lots_can_be_found(self):
        mark = new_id()
        wool = self.lot("5", name=f"Wool {mark}", brand="Nord", colour="Moss 50%", dye_lot="A_1", location="Blue box")["id"]
        self.lot("5", name=f"Wool {mark}", colour="Moss 500", dye_lot="AB1")
        empty = self.lot("0", name=f"Felt {mark}", type="supply", unit="each", category="other")["id"]

        def found(search, **more):
            return [row["id"] for row in self.ok(self.ana.get("/api/inventory", params={"search": f"{mark} {search}", **more}))]
        self.assertEqual(len(found("wool")), 2)
        self.assertEqual(found("nord BLUE"), [wool])
        self.assertEqual((found("50%"), found("A_1")), ([wool], [wool]))   # not wildcards
        self.assertEqual((found("", state="empty"), found("", type="supply"), found("", category="other")), ([empty],) * 3)
        self.assertNotIn(empty, found("", state="available"))
        self.ok(self.ana.post(f"/api/inventory/{empty}/archive", json={"archived": True}))
        self.assertEqual((found("felt"), found("felt", state="archived")), ([], [empty]))

    # ── numbers ──
    def test_quantities_are_exact_and_never_rounded_or_clamped(self):
        item = self.lot("0.1")["id"]
        self.ok(self.buy(item, "0.2"))
        self.assertEqual(self.levels(item)[0], "0.3")
        for _ in range(10):
            self.ok(self.adjust(item, "-0.03"))
        self.assertEqual(self.levels(item)[0], "0")
        self.refused(self.adjust(item, "-0.001"), 409, "not_enough_stock")
        for wrong in ("0", "-1", "0.0001", "1e3", "NaN", "Infinity", "", " 1", "1 ", "1,5", "1.", ".5", "+1", "1000000.001", "٣",
                      "9" * 400, 1, 1.5, True, None, [], {}):
            with self.subTest(wrong=wrong):
                self.refused(self.buy(item, wrong), 400, "invalid_quantity")
        self.refused(self.adjust(item, True), 400, "invalid_quantity")
        pieces = self.lot("3", type="supply", unit="each")["id"]
        for wrong in ("0.5", "1.001"):
            self.refused(self.buy(pieces, wrong), 400, "whole_pieces")
        self.assertEqual((self.levels(item)[0], self.levels(pieces)[0]), ("0", "3"))
        self.ok(self.buy(item, "1000000"))
        self.refused(self.buy(item, "0.001"), 409, "too_much_stock")

    def test_prices_need_a_currency_and_are_exact(self):
        item = self.lot("3", unit="skein", price="0.10", currency="NOK", purchase_price="about 30,-")
        self.assertEqual((item["price"], item["currency"], item["purchase_price"]), ("0.10", "NOK", "about 30,-"))
        for price, currency in (("1.005", "NOK"), ("5", None), ("5", "XXX"), (5, "NOK"), ("-5", "NOK")):
            self.refused(self.buy(item["id"], "1", price=price, currency=currency), 400, "invalid_price")
        before = {row["currency"]: Decimal(row["amount"]) for row in self.ok(self.ana.get("/api/stats"))["inventory_values"]}
        self.lot("100", unit="g", price="7.50", currency="HUF", skein_weight="50")
        self.lot("100", unit="g", price="7.50", currency="HUF")   # nobody said how heavy a skein is
        self.lot("5", unit="skein", purchase_price="100")
        stats = self.ok(self.ana.get("/api/stats"))
        after = {row["currency"]: Decimal(row["amount"]) for row in stats["inventory_values"]}
        self.assertEqual({key: after[key] - before.get(key, 0) for key in after}, {**dict.fromkeys(after, 0), "HUF": Decimal("15.00")})
        self.assertGreaterEqual(stats["inventory_without_value"], 2)
        self.lot("1", type="tool", unit="each", category="hook")
        self.lot("1", type="supply", unit="each", category="stuffing")
        later = self.ok(self.ana.get("/api/stats"))
        self.assertEqual({key: later["tool_categories"][key] - stats["tool_categories"][key] for key in later["tool_categories"]},
                         {"needle": 1, "tool": 0, "notion": 0, "other": 1})
        self.assertEqual(later["inventory_tool_items"] - stats["inventory_tool_items"], 2)

    # ── requests that arrive twice, or at the same time ──
    def test_a_repeated_request_counts_once(self):
        item, project, entry = self.lot("100")["id"], self.own_project(), self.entry(unit="g")["id"]
        self.ok(self.reserve(project, item, "20"))
        requests = [
            lambda body: self.ana.post(f"/api/inventory/{item}/purchases", json={"quantity": "5", **body}),
            lambda body: self.ana.post(f"/api/inventory/{item}/adjust", json={"change": "-3", "reason": "moths", **body}),
            lambda body: self.ana.put(f"/api/projects/{project}/materials/{item}", json={"quantity": "30", "expected": "20", **body}),
            lambda body: self.ana.post(f"/api/projects/{project}/materials/{item}/use", json={
                "quantity": "40", "beyond_reservation": "10", **body}),
            lambda body: self.ana.post(f"/api/projects/{project}/materials/{item}/return", json={"quantity": "1", **body}),
            lambda body: self.ana.post(f"/api/shopping/{entry}/receipts", json={"quantity": "7", "item_id": item, **body}),
            lambda body: self.ana.post("/api/inventory", json={"type": "yarn", "unit": "g", "name": "Once", "quantity": "1", **body}),
            lambda body: self.ana.post("/api/shopping", json={"name": "Once", "unit": "g", "quantity": "1", **body}),
            lambda body: self.ana.post(f"/api/projects/{project}/needs", json={"name": "Once", "unit": "g", "quantity": "1", **body}),
        ]
        def counts():
            return [self.rows(f"SELECT COUNT(*) FROM {table}")[0][0] for table in (
                "stock_movements", "stock_operations", "inventory_items", "shopping_items", "project_material_needs", "stock_reservations")]
        for number, request in enumerate(requests):
            with self.subTest(request=number):
                operation = {"operation_id": new_id()}
                first = self.ok(request(operation))
                before = counts(), self.levels(item)
                self.assertEqual(self.ok(request(operation)), first)
                for changed in ({"quantity": "2", "change": "2"}, {"note": "other"}):
                    body = {key: value for key, value in changed.items()
                            if key not in ("quantity", "change") or (key == "change") == (number == 1)}
                    if number in (2, 6) and "note" in body:
                        continue   # these have no note
                    self.refused(request({**operation, **body}), 409, "operation_reused")
                self.assertEqual((counts(), self.levels(item)), before)
        self.assertEqual(self.levels(item), ("70", "0", "70"))
        operation = new_id()
        self.ok(self.buy(item, "1", operation))
        bens = self.lot("0", self.ben)["id"]
        self.ok(self.buy(bens, "1", operation, client=self.ben))   # somebody else may happen to have the same id
        self.refused(self.buy(bens, "2", operation, client=self.ben), 409, "operation_reused")
        self.refused(self.buy(item, "1", operation, client=self.ben), 404, "item_not_found")
        self.refused(self.buy(self.lot()["id"], "1", operation), 409, "operation_reused")        # another lot

    def test_the_same_request_many_times_at_once(self):
        item, operation = self.lot("1")["id"], new_id()
        answers = self.at_once(*[lambda: inventory.add_purchase(item, {"operation_id": operation, "quantity": "2"}, self.ana_user)] * 8)
        self.assertEqual({answer["on_hand"] for answer in answers}, {"3"})
        entry = self.entry(unit="g")["id"]
        answers = self.at_once(*[lambda: shopping.receive(
            entry, {"operation_id": new_id(), "item_id": item, "quantity": "2"}, self.ana_user)] * 8)
        self.assertEqual(answers.count("already_received"), 7)
        self.assertEqual(self.levels(item)[0], "5")

    def test_projects_competing_for_one_lot_cannot_get_more_than_there_is(self):
        item, recipe = self.lot("10")["id"], self.pattern()
        projects = [self.own_project(recipe=recipe) for _ in range(8)]
        answers = self.at_once(*[lambda project=project: materials.reserve(
            project, item, {"operation_id": new_id(), "quantity": "3", "expected": "0"}, self.ana_user) for project in projects])
        self.assertEqual(answers.count("not_enough_stock"), 5)
        self.assertEqual(self.levels(item), ("10", "9", "1"))
        # Corrections and use beyond a hold compete for the one gram that is free.
        answers = self.at_once(*(
            [lambda: inventory.adjust_inventory(item, {"operation_id": new_id(), "change": "-1", "reason": "moths"}, self.ana_user)] * 3
            + [lambda project=project: materials.use(project, item, {"operation_id": new_id(), "quantity": "1", "beyond_reservation": "1"},
                                                     self.ana_user) for project in projects if answers[projects.index(project)] == "not_enough_stock"]))
        self.assertEqual(answers.count("not_enough_stock"), len(answers) - 1)
        self.assertEqual(self.levels(item), ("9", "9", "0"))

    def test_ending_a_project_while_it_uses_material(self):
        recipe, item = self.pattern(), self.lot("1000")["id"]
        endings = {
            "status": lambda project: lambda: self.ana.put(f"/api/projects/{project}", json={"version": 1, "status": "completed"}),
            "delete": lambda project: lambda: self.ana.delete(f"/api/recipes/{recipe}/sessions/{project}"),
        }
        for number in range(24):
            name = list(endings)[number % 2]
            project = self.own_project(recipe=recipe)
            self.ok(self.reserve(project, item, "5"))
            before = Decimal(self.levels(item)[0])
            ended, used = self.at_once(endings[name](project), lambda: materials.use(
                project, item, {"operation_id": new_id(), "quantity": "2"}, self.ana_user))
            self.assertEqual(ended.status_code, 200, ended.text)
            taken = isinstance(used, dict)
            if not taken:
                self.assertEqual(used, {"status": "confirm_beyond_reservation", "delete": "project_not_found"}[name])
            self.assertEqual(self.levels(item), (str(before - 2 * taken), "0", str(before - 2 * taken)))
            self.assertEqual(self.rows("SELECT COALESCE(SUM(delta), 0) FROM stock_movements WHERE project_id=?", project), [(-2000 * taken,)])
            self.assert_books()

    # ── limits ──
    def test_what_is_held_for_a_project_is_safe_from_every_other(self):
        item, mine, other = self.lot("10")["id"], self.own_project(), self.own_project()
        self.ok(self.reserve(mine, item, "8"))
        self.refused(self.reserve(other, item, "2.001"), 409, "not_enough_stock")
        self.refused(self.use(other, item, "3", beyond="3"), 409, "not_enough_stock")
        self.refused(self.adjust(item, "-2.001"), 409, "not_enough_stock")
        self.assertEqual(self.refused(self.use(mine, item, "9"), 409, "confirm_beyond_reservation")["beyond_reservation"], "1")
        self.refused(self.use(mine, item, "9", beyond="0.5"), 409, "confirm_beyond_reservation")
        self.assertEqual(self.levels(item), ("10", "8", "2"))
        self.ok(self.use(mine, item, "9", beyond="1"))
        self.assertEqual(self.levels(item), ("1", "0", "1"))
        self.assertEqual(self.rows("SELECT from_hold FROM stock_movements WHERE item_id=? AND kind='consumption'", item), [(8000,)])

    def test_undoing_works_once(self):
        item, project = self.lot("10")["id"], self.own_project()
        self.ok(self.buy(item, "5"))
        purchase = self.movements(item)[0]["id"]
        self.assertEqual(self.ok(self.undo(purchase))["on_hand"], "10")
        self.refused(self.undo(purchase), 409, "already_reversed")
        self.refused(self.undo(self.movements(item)[0]["id"]), 409, "not_reversible")
        answers = self.at_once(*[lambda: inventory.reverse_movement(
            self.rows("SELECT id FROM stock_movements WHERE item_id=? AND kind='opening'", item)[0][0],
            {"operation_id": new_id()}, self.ana_user)] * 4)
        self.assertEqual((answers.count("already_reversed"), self.levels(item)[0]), (3, "0"))

        self.ok(self.buy(item, "10"))
        self.ok(self.use(project, item, "6", beyond="6"))
        used = self.movements(item)[0]["id"]
        self.ok(self.give_back(project, item, "1"))
        returned = self.movements(item)[0]["id"]
        self.refused(self.undo(used), 409, "already_returned")
        self.ok(self.undo(returned))
        self.ok(self.undo(used))
        self.assertEqual(self.levels(item), ("10", "0", "10"))
        self.refused(self.give_back(project, item, "0.001"), 409, "more_than_used")
        self.ok(self.reserve(project, item, "9"))   # a purchase that is now promised cannot be undone
        self.refused(self.undo(self.rows("SELECT id FROM stock_movements WHERE item_id=? AND kind='purchase' ORDER BY seq DESC", item)[0][0]),
                     409, "not_enough_stock")

    def test_the_old_adjustment_route_cannot_hide_a_shortage(self):
        item = self.ok(self.ana.post("/api/inventory", json={"type": "yarn", "name": "Old client", "quantity": 2}))
        self.assertEqual((item["unit"], item["quantity"]), ("skein", "2"))
        url = f"/api/inventory/{item['id']}"
        self.refused(self.ana.post(f"{url}/adjust", json={"change": -5, "reason": "manual"}), 409, "not_enough_stock")
        self.assertEqual(len(self.movements(item["id"])), 1)
        self.assertEqual(self.ok(self.ana.post(f"{url}/adjust", json={"change": -2, "reason": "manual"}))["quantity"], "0")
        self.refused(self.ana.put(url, json={"quantity": 50}), 400, "invalid_request")
        self.refused(self.ana.post(f"{url}/adjust", json={"change": 1, "reason": "x", "session_id": "p"}), 400, "use_the_project")
        self.refused(self.ana.post(f"{url}/adjust", json={"change": 1, "reason": "migration"}), 400, "invalid_request")
        self.assertEqual(self.rows("SELECT legacy_quantity FROM inventory_items WHERE id=?", item["id"]), [(0,)])

    def test_the_database_itself_refuses_what_must_not_happen(self):
        item, project, ended = self.lot("10")["id"], self.own_project(), self.own_project()
        pieces = self.lot("10", type="supply", unit="each")["id"]
        self.ok(self.reserve(project, item, "4"))
        self.ok(self.ana.put(f"/api/projects/{ended}", json={"version": 1, "status": "frogged"}))
        movement = ("INSERT INTO stock_movements (id, item_id, kind, delta, unit, on_hand_after, created_at) "
                    "VALUES (hex(randomblob(8)), '%s', '%s', %s, '%s', %s, 'x')")
        hold = "INSERT INTO stock_reservations VALUES ('%s', '%s', %s, 'x')"
        free = "operation_id NOT IN (SELECT operation_id FROM stock_movements WHERE operation_id IS NOT NULL)"
        for sql in (   # rows that nothing refers to, so that no foreign key can stand in for the rule itself
            f"UPDATE stock_movements SET note='x' WHERE item_id='{item}'", f"DELETE FROM stock_movements WHERE item_id='{item}'",
            "UPDATE stock_operations SET actor_id='x'", f"DELETE FROM stock_operations WHERE {free}", f"UPDATE inventory_items SET unit='m' WHERE id='{item}'",
            f"UPDATE inventory_items SET legacy_quantity=5 WHERE id='{item}'", f"DELETE FROM inventory_items WHERE id='{item}'",
            movement % (item, "adjustment", -7000, "g", 3000), movement % (item, "adjustment", -11000, "g", -1000),
            movement % (item, "adjustment", 1000, "m", 11000), movement % (item, "adjustment", 1000, "g", 10000),
            movement % (item, "adjustment", 0, "g", 10000), movement % (item, "adjustment", 1.5, "g", 10001.5),
            movement % (item, "consumption", -1000, "g", 9000), movement % (item, "reversal", -1000, "g", 9000),
            movement % (pieces, "adjustment", 500, "each", 10500), hold % (project, pieces, 500), hold % (ended, item, 1000),
            f"UPDATE stock_reservations SET quantity=11000 WHERE item_id='{item}'",
            f"UPDATE stock_reservations SET quantity=0 WHERE item_id='{item}'",
        ):
            with self.subTest(sql=sql), closing(sqlite3.connect(DB_PATH)) as conn, self.assertRaises(sqlite3.IntegrityError):
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute(sql)

    # ── the end of a project ──
    def test_every_way_of_ending_a_project_frees_its_holds_and_keeps_its_use(self):
        recipe, item = self.pattern(), self.lot("100")["id"]
        status = lambda value: lambda project: self.ana.put(
            f"/api/projects/{project}", json={"version": self.read(project)["version"], "status": value})
        sessions = f"/api/recipes/{recipe}/sessions"
        stock_left = 100
        for name, end in {
            "completed": status("completed"), "abandoned": status("abandoned"), "frogged": status("frogged"),
            "old finish": lambda project: self.ana.post(f"/api/recipes/{recipe}/finish", json={"session_id": project}),
            "feedback": lambda project: self.ana.post(f"/api/recipes/{recipe}/feedback", json={
                "session_id": project, "finish_session": True, "rating_recipe": 5, "rating_difficulty": 2, "rating_result": 5}),
            "old delete": lambda project: self.ana.delete(f"{sessions}/{project}"),
            "clear": lambda project: self.ana.delete(sessions),
        }.items():
            with self.subTest(name):
                project = self.own_project(recipe=recipe)
                self.ok(self.reserve(project, item, "5"))
                self.ok(self.use(project, item, "2"))
                self.ok(status("paused")(project))
                self.assertEqual(self.levels(item)[1], "3")   # a pause keeps the hold
                self.assertEqual([   # nobody else ends it, an administrator neither
                    self.admin.post(f"/api/recipes/{recipe}/finish", json={"session_id": project}).status_code,
                    self.admin.delete(f"{sessions}/{project}").status_code, self.admin.delete(sessions).status_code], [404, 404, 404])
                self.assertEqual((self.levels(item)[1], self.read(project)["status"]), ("3", "paused"))
                self.ok(end(project))
                stock_left -= 2
                self.assertEqual(self.levels(item), (str(stock_left), "0", str(stock_left)))   # frogging gives nothing back by itself
                self.assertEqual(self.rows("SELECT delta FROM stock_movements WHERE project_id=?", project), [(-2000,)])
                self.assert_books()

    def test_an_ended_project_holds_nothing_but_can_still_give_back(self):
        item, project = self.lot("10")["id"], self.own_project()
        self.ok(self.use(project, item, "6", beyond="6"))
        self.ok(self.ana.put(f"/api/projects/{project}", json={"version": 1, "status": "frogged"}))
        self.refused(self.reserve(project, item, "1"), 409, "project_ended")
        self.assertEqual(self.ok(self.give_back(project, item, "5.5"))["lots"][0]["used"], "0.5")
        self.assertEqual(self.levels(item)[0], "9.5")

    # ── who may see and do what ──
    def test_other_people_see_nothing_of_it(self):
        secret = "Surprise for Ben"
        item = self.lot("20", barcode="4006381333931")["id"]
        project = self.ok(self.ana.post("/api/projects", json={"recipe_id": self.pattern(title="Secret bear"), "name": secret}))["id"]
        self.ok(self.reserve(project, item, "5"))
        self.ok(self.use(project, item, "2", note=secret))
        self.ok(self.ana.post(f"/api/projects/{project}/needs", json={
            "operation_id": new_id(), "name": secret, "unit": "g", "quantity": "5", "item_id": item}))
        entry = self.entry(project_id=project, item_id=item)
        self.assertEqual(entry["project"], {"id": project, "name": secret})
        movement = self.movements(item)[0]
        self.assertEqual((movement["project"]["name"], movement["note"]), (secret, secret))
        materials_url = f"/api/projects/{project}/materials"
        need = self.ok(self.ana.get(materials_url))["needs"][0]["id"]
        tables = ("inventory_items", "stock_balances", "stock_movements", "stock_operations", "stock_reservations", "project_material_needs", "shopping_items", "shopping_receipts")
        stored = lambda: [self.rows(f"SELECT * FROM {table}") for table in tables]
        before = stored()
        for client in (self.ben, self.admin):
            refused = [
                client.get(materials_url), client.get(f"{materials_url}.csv"), self.reserve(project, item, "1", "3", client),
                self.use(project, item, "1", client=client), self.give_back(project, item, "1", client=client),
                client.post(f"/api/projects/{project}/needs", json={"operation_id": new_id(), "name": "x", "unit": "g", "basis": "unknown"}),
                client.put(f"/api/projects/{project}/needs/{need}", json={"version": 1, "name": "x", "unit": "g", "basis": "unknown"}),
                client.delete(f"/api/projects/{project}/needs/{need}"),
                client.post("/api/shopping", json={"operation_id": new_id(), "name": "x", "unit": "g", "basis": "unknown", "project_id": project}),
            ]
            for response in refused:
                self.refused(response, 404, "project_not_found")
            edited = {"version": 1, "name": "x", "quantity": None, "unit": "g", "basis": "unknown", "checked": True}
            buying = {"operation_id": new_id(), "name": "x", "unit": "g", "basis": "unknown"}
            for code, ask in (   # each with the real id and with one that nobody has: the answers are the same
                    ("movement_not_found", lambda at: self.undo(movement["id"] if at else new_id(), client)),
                    ("item_not_found", lambda at: self.adjust(item if at else new_id(), "-1", client=client)),
                    ("item_not_found", lambda at: self.buy(item if at else new_id(), "1", client=client)),
                    ("item_not_found", lambda at: client.get(f"/api/inventory/{item if at else new_id()}")),
                    ("item_not_found", lambda at: client.get(f"/api/inventory/{item if at else new_id()}/log")),
                    ("item_not_found", lambda at: client.get(f"/api/inventory/{item if at else new_id()}/matches")),
                    ("item_not_found", lambda at: client.put(f"/api/inventory/{item if at else new_id()}", json={"location": "Attic"})),
                    ("item_not_found", lambda at: client.post(f"/api/inventory/{item if at else new_id()}/archive", json={"archived": True})),
                    ("item_not_found", lambda at: client.post(f"/api/inventory/{item if at else new_id()}/review")),
                    ("item_not_found", lambda at: client.delete(f"/api/inventory/{item if at else new_id()}")),
                    ("item_not_found", lambda at: client.post("/api/shopping", json={**buying, "item_id": item if at else new_id()})),
                    ("entry_not_found", lambda at: client.put(f"/api/shopping/{entry['id'] if at else new_id()}", json=edited)),
                    (None, lambda at: client.delete(f"/api/shopping/{entry['id'] if at else new_id()}")),   # gone is gone: deleting twice is no error
                    ("entry_not_found", lambda at: client.post(f"/api/shopping/{entry['id'] if at else new_id()}/receipts", json={"operation_id": new_id(), "item_id": item, "quantity": "1"}))):
                hidden, unknown = ask(True), ask(False)
                if code:
                    self.refused(hidden, 404, code)
                self.assertEqual((hidden.status_code, hidden.text), (unknown.status_code, unknown.text))
                refused.append(hidden)
            seen = [client.get(path) for path in ("/api/inventory", "/api/inventory/export.csv", "/api/shopping", "/api/shopping/export.csv", "/api/stats",
                                                  "/api/inventory/barcode?barcode=4006381333931")]
            for response in seen:
                self.assertEqual(response.status_code, 200, response.text)
            for response in refused + seen:
                for private in (secret, project, item, entry["id"], '"ana"'):
                    self.assertNotIn(private, response.text)
            self.assertEqual(stored(), before)
        mine = next(row for row in self.ok(self.ana.get("/api/shopping"))["entries"] if row["id"] == entry["id"])
        self.assertEqual(mine["project"]["id"], project)
        self.assertNotIn(secret, self.ana.get("/api/shopping/export.csv").text)
        self.assertIn(secret, self.ana.get(f"{materials_url}.csv").text)

    def test_strangers_are_refused_before_anything_else(self):
        item = self.lot("6")["id"]
        stranger, unprotected = TestClient(app), TestClient(app, cookies=self.ana.cookies)
        for client, status in ((stranger, 401), (unprotected, 403)):
            for method, path in (("POST", "/api/inventory"), ("PUT", f"/api/inventory/{item}"), ("DELETE", f"/api/inventory/{item}"),
                                 *(("POST", f"/api/inventory/{item}/{name}") for name in ("purchases", "adjust", "archive", "review")),
                                 ("POST", "/api/inventory/movements/x/reverse"), ("PUT", "/api/projects/p/materials/i"),
                                 ("POST", "/api/projects/p/materials/i/use"), ("POST", "/api/projects/p/materials/i/return"),
                                 ("POST", "/api/projects/p/needs"), ("POST", "/api/shopping"), ("PUT", "/api/shopping/e"),
                                 ("DELETE", "/api/shopping/e"), ("POST", "/api/shopping/e/receipts")):
                response = client.request(method, path, json=None if method == "DELETE" else {})
                self.assertEqual(response.status_code, status, f"{method} {path} {response.text}")
        for path in ("/api/inventory", "/api/inventory/export.csv", f"/api/inventory/{item}/log", "/api/shopping", "/api/projects/p/materials"):
            self.assertEqual(stranger.get(path).status_code, 401, path)
        self.assertEqual(self.levels(item)[0], "6")

    # ── descriptions ──
    def test_descriptions_are_versioned_and_units_stay(self):
        item = self.lot("5", fibre="Wool", weight_class="4", skein_weight="50", skein_length="112.5")
        url = f"/api/inventory/{item['id']}"
        changed = self.ok(self.ana.put(url, json={"version": 1, "skein_length": None, "colour": "Moss"}))
        self.assertEqual((changed["skein_length"], changed["skein_weight"], changed["colour"], changed["version"]), (None, "50", "Moss", 2))
        self.assertEqual(self.refused(self.ana.put(url, json={"version": 1, "colour": "Red"}), 409, "stale")["current"]["colour"], "Moss")
        self.refused(self.ana.put(url, json={"version": 2, "unit": "m"}), 409, "unit_in_use")
        for wrong in ({"weight_class": "9"}, {"skein_weight": "0"}, {"skein_weight": 5}, {"name": " "}, {"type": "tool"}, {"on_hand": "5"},
                      {"yarn_id": "nothing"}, {"category": "boat"}):
            self.assertEqual(self.ana.put(url, json={"version": 2, **wrong}).status_code, 400, wrong)
        fresh = self.lot("0")["id"]
        self.assertEqual(self.ok(self.ana.put(f"/api/inventory/{fresh}", json={"unit": "skein"}))["unit"], "skein")

    def test_nothing_with_a_history_is_deleted(self):
        yarn = self.ok(self.ana.post("/api/yarns", data={"name": "Merino"}, files={"image": ("y.png", picture("red"), "image/png")}))["id"]
        colours = [self.ok(self.ana.post(f"/api/yarns/{yarn}/colours", json={"name": name}))["id"] for name in ("Red", "Blue")]
        item = self.lot("5", yarn_id=yarn, yarn_colour_id=colours[0])
        self.assertEqual((item["yarn_name"], item["colour_name"], item["yarn_image"]), ("Merino", "Red", True))
        url = f"/api/inventory/{item['id']}"
        for _ in range(2):
            self.refused(self.ana.delete(f"/api/yarns/{yarn}"), 409, "yarn_in_use")
            self.refused(self.ana.delete(f"/api/yarns/{yarn}/colours/{colours[0]}"), 409, "yarn_in_use")
            self.refused(self.ana.delete(url), 409, "item_has_history")
            self.assertEqual(self.ana.get(f"/api/yarns/{yarn}/image").status_code, 200)
        self.assertTrue((YARN_DIR / yarn / "yarn.png").exists())
        self.ok(self.ana.delete(f"/api/yarns/{yarn}/colours/{colours[1]}"))   # nobody uses it
        self.refused(self.ana.post(f"{url}/archive", json={"archived": True}), 409, "stock_remaining")
        self.ok(self.adjust(item["id"], "-5"))
        self.assertIsNotNone(self.ok(self.ana.post(f"{url}/archive", json={"archived": True}))["archived_at"])
        self.refused(self.buy(item["id"], "1"), 409, "item_archived")
        self.refused(self.ana.delete(f"/api/yarns/{yarn}"), 409, "yarn_in_use")
        self.ok(self.ana.post(f"{url}/archive", json={"archived": False}))
        self.ok(self.buy(item["id"], "1"))
        mistake = self.lot("0")["id"]
        self.ok(self.ana.delete(f"/api/inventory/{mistake}"))
        unused = self.ok(self.ana.post("/api/yarns", data={"name": "Unused"}))["id"]
        self.ok(self.ana.delete(f"/api/yarns/{unused}"))

    # ── needs, shopping, suggestions ──
    def needs(self, project, *needs):
        for need in needs:
            state = self.ok(self.ana.post(f"/api/projects/{project}/needs", json={"operation_id": new_id(), "name": "Body", **need}))
        return [(need["shortage"], need["problem"]) for need in state["needs"]], state["needs"]

    def test_shortages_are_per_lot_and_rounded_up(self):
        measured = self.lot("1", unit="skein", skein_weight="50", skein_length="125", dye_lot="A")["id"]
        self.lot("9", unit="skein", skein_weight="50", skein_length="125", dye_lot="B")
        plain, project = self.lot("3", unit="skein")["id"], self.own_project()
        shown, needs = self.needs(
            project, {"unit": "g", "quantity": "30", "item_id": measured}, {"unit": "m", "quantity": "100", "item_id": measured},
            {"unit": "g", "quantity": "10", "item_id": plain}, {"unit": "g", "quantity": "10"},
            {"unit": "skein", "basis": "unknown", "item_id": plain}, {"unit": "skein", "quantity": "2.5", "item_id": plain})
        # 30 g leave 20 g, which is 50 m: the second need is 50 m short. The other dye lot does not help.
        self.assertEqual(shown, [("0", None), ("50", None), (None, "no_measurements"), (None, "no_lot"), (None, "unknown_quantity"), ("0", None)])
        self.assertEqual(needs[1]["to_buy"], {"quantity": "1", "unit": "skein"})
        third = self.lot("0", unit="skein", skein_weight="30", skein_length="100")["id"]
        shown, needs = self.needs(self.own_project(), {"unit": "skein", "quantity": "0.333", "item_id": third}, {"unit": "m", "quantity": "0.001", "item_id": third})
        self.assertEqual((shown, needs[1]["to_buy"]["quantity"]), ([("0.333", None), ("0.001", None)], "1"))
        # 1 g is 7/3 m, so 5 m are 8/3 m or 8/7 g short: both are rounded towards more.
        uneven = self.lot("1", skein_weight="3", skein_length="7")["id"]
        shown, needs = self.needs(self.own_project(), {"unit": "m", "quantity": "5", "item_id": uneven})
        self.assertEqual((shown, needs[0]["to_buy"]), ([("2.667", None)], {"quantity": "1.143", "unit": "g"}))
        # Somebody else's hold is not available here, the own one and what was already used are.
        shared, mine, other = self.lot("100")["id"], self.own_project(), self.own_project()
        self.ok(self.reserve(other, shared, "60"))
        self.ok(self.reserve(mine, shared, "30"))
        self.ok(self.use(mine, shared, "10"))
        self.assertEqual(self.needs(mine, {"unit": "g", "quantity": "50", "item_id": shared})[0], [("10", None)])

    def test_needs_can_be_changed_and_removed(self):
        project = self.own_project()
        _, [need] = self.needs(project, {"unit": "g", "quantity": "5"})
        url = f"/api/projects/{project}/needs/{need['id']}"
        body = {"name": "Body", "unit": "g", "quantity": "6", "basis": "measured"}
        changed = self.ok(self.ana.put(url, json={"version": 1, **body}))["needs"][0]
        self.assertEqual((changed["quantity"], changed["basis"], changed["version"]), ("6", "measured", 2))
        self.ok(self.ana.put(url, json={"version": 1, **body}))   # the answer was lost
        self.refused(self.ana.put(url, json={"version": 1, **body, "quantity": "7"}), 409, "stale")
        self.refused(self.ana.put(url, json={"version": 2, **body, "quantity": None}), 400, "invalid_request")
        for _ in range(2):
            self.assertEqual(self.ok(self.ana.delete(url))["needs"], [])

    def test_only_a_receipt_changes_stock(self):
        item = self.lot("1", unit="skein")["id"]
        entry = self.entry(item_id=item)
        body = {key: entry[key] for key in ("name", "quantity", "unit", "basis", "note")} | {"item_id": item}
        url = f"/api/shopping/{entry['id']}"
        self.ok(self.ana.put(url, json={**body, "version": 1, "checked": True}))
        self.refused(self.ana.put(url, json={**body, "version": 1, "checked": True, "note": "late"}), 409, "stale")
        self.assertEqual(self.levels(item)[0], "1")
        operation = new_id()
        for _ in range(2):
            answer = self.ok(self.receive(entry["id"], item, "2", operation))
            self.assertEqual(answer["item"]["on_hand"], "3")
        self.refused(self.receive(entry["id"], item, "2"), 409, "already_received")
        self.ok(self.undo(self.movements(item)[0]["id"]))   # it was the wrong lot
        self.assertIsNone(next(row for row in self.ok(self.ana.get("/api/shopping"))["entries"] if row["id"] == entry["id"])["received"])
        self.ok(self.receive(entry["id"], item, "1.5"))
        for _ in range(2):
            self.ok(self.ana.delete(url))
        self.assertEqual(self.levels(item)[0], "2.5")   # taken off the list, still in the box
        self.refused(self.receive(entry["id"], item, "2", operation), 404, "entry_not_found")

    def test_suggestions_say_why_and_what_is_missing(self):
        label = {"weight_class": "4", "fibre": "Wool", "skein_weight": "50", "skein_length": "100", "gauge_stitches": "18", "gauge_rows": "24"}
        wanted = self.lot("0", name="Wanted", **label)["id"]
        same = self.lot("5", name="Twice the skein", **{**label, "skein_weight": "100", "skein_length": "200"})["id"]
        partly = self.lot("5", name="Little known", weight_class="4")["id"]
        near = self.lot("5", name="Cotton", **{**label, "fibre": "Cotton", "skein_length": "109"})["id"]
        hidden = {self.lot("5", name="Thinner", **{**label, "skein_length": "112"})["id"], self.lot("5", name="Unknown")["id"],
                  self.lot("0", name="Empty", **label)["id"]}
        found = {row["item"]["id"]: row["checks"] for row in self.ok(self.ana.get(f"/api/inventory/{wanted}/matches"))["matches"]}
        self.assertEqual(set(found[same].values()), {"same"})
        self.assertEqual((found[near]["fibre"], found[near]["length_per_weight"]), ("different", "same"))
        self.assertEqual((found[partly]["weight_class"], found[partly]["fibre"], found[partly]["length_per_weight"]), ("same", "missing", "missing"))
        self.assertFalse(hidden & set(found))
        self.assertEqual(list(found)[0], same)

    def test_exports_are_safe_to_open(self):
        names = ['=HYPERLINK("x")', "+1", "-1", "@x", "\t=1", 'Plain "quoted", with comma\nand line', " =1"]
        ids = [self.lot("1.5", name=name.strip() if name[0] != "\t" else name, notes=name)["id"] for name in names]
        response = self.ana.get("/api/inventory/export.csv")
        self.assertEqual((response.headers["cache-control"], response.content[:3]), ("no-store", b"\xef\xbb\xbf"))
        rows = {row["id"]: row for row in csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"), newline=""))}
        for item, name in zip(ids, names):
            self.assertEqual(rows[item]["notes"].lstrip("'"), name.strip())
            self.assertFalse(rows[item]["notes"].lstrip()[:1] in tuple("=+-@"), name)
            self.assertEqual((rows[item]["on_hand"], rows[item]["unit"]), ("1.5", "g"))
        self.assertEqual(list(rows[ids[0]])[:6], ["id", "type", "category", "name", "brand", "colour"])
        self.entry(name="=2+2", note="-3")
        self.assertIn("'=2+2", self.ana.get("/api/shopping/export.csv").text)


if __name__ == "__main__":
    unittest.main()
