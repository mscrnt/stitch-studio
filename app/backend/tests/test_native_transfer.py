"""Passing on approved written patterns (ADR-032, ST-101C2): the transfer document and its one validator, on documents
the server derives, and the scenarios through the API in a fresh process. Invented patterns only."""
import copy
import hashlib
import json
import sqlite3
import unittest
from contextlib import closing

import native_fixtures as nf
import reading_examples as rx
from app.native import document, transfer
from app.extraction import manifest as extracted
from test_projects import BACKEND, NEWEST, REBUILT, StorageCase, as_upgraded
from test_reading import RELEASED as RELEASED_18

RELEASED = {**RELEASED_18, "v0019_reading": "7f86c67c9104f9a74b2d4df807492b4a8364e7f8da50e035790065128d7cb423"}   # as committed in f9b8a3f
ADDED = ("native_projections", "share_native", "pattern_revision_native_received", "submission_round_native", "community_version_native")
PRIVATE = ("PRIVATE reason", "PRIVATE classification note", "PRIVATE page note")


def approved(name="corrected", other_files=True):
    """A real approvable document, derived and validated as the server does, with private notes in its review."""
    text, craft, terms, fixes = rx.EXAMPLES_MADE[name]
    source = nf.manifest_of(text + "\nPrinted by Invented Press, page 1\n")
    info = nf.info_of(source, other_files=[{"role": "source", "media_type": "application/pdf", "sha256": "7" * 64}] if other_files else [])
    review = rx.review_of(source, craft, terms, fixes)
    for item in review["corrections"]:
        item["reason"] = f"{PRIVATE[0]} {item['id']}"
    region = next(r for p in source["pages"] for r in p["regions"] if "Invented Press" in r["text"])
    review["classifications"].append({"id": "k1", "target": "region:" + region["id"], "target_sha256": region["sha256"], "as": "excluded",
                                      "reason": "page_furniture", "note": PRIVATE[1]})
    review["pages"].append({"id": "p1", "page": 1, "decision": "order_reviewed", "note": PRIVATE[2]})
    doc = document.derive(source, info, review)
    document.validate(doc, source, info)
    assert doc["summary"]["approvable"], doc["diagnostics"]
    return doc, info


class TransferDocument(unittest.TestCase):

    def test_as_written_work_stays_explicit_in_copies_without_private_notes(self):
        import reading_examples
        approved_work=reading_examples.as_written()
        passed=transfer.from_approved(approved_work,{})
        transfer.validate(passed)
        self.assertEqual(passed['grammar']['profile'],'community-en/7')
        self.assertEqual((approved_work['version'],passed['version'],passed['grammar']['version']),(2,2,2))
        wrong=copy.deepcopy(passed);wrong['version']=1
        with self.assertRaises(document.Invalid):transfer.validate(wrong)
        self.assertEqual(passed['sections'],approved_work['sections'])
        self.assertIn('work_as_written',[d['code'] for d in passed['diagnostics']])
        self.assertNotIn('no count calculation',transfer.encode(passed).decode())
        self.assertEqual(transfer.encode(passed),transfer.encode(transfer.from_transfer(passed,{})))

    def test_parser_profile_survives_transfer_and_classic_transfer_bytes_stay_the_same(self):
        source = nf.manifest_of(nf.COMMUNITY)
        info = nf.info_of(source)
        review = document.empty_review('crochet', 'en', 'unknown', profile='community-en/1')
        doc = document.derive(source, info, review)
        document.validate(doc, source, info)
        self.assertTrue(doc['summary']['approvable'], doc['diagnostics'])
        passed = transfer.from_approved(doc, {})
        self.assertEqual(passed['grammar']['profile'], 'community-en/1')
        transfer.validate(passed)
        self.assertEqual(transfer.encode(passed), transfer.encode(transfer.from_transfer(passed, {})))
        # The newer source-layout profile also survives approval and onward transfer.
        newer = copy.deepcopy(source)
        newer['extractor'].update(version='1.1', settings=extracted.KNOWN_VERSIONS['1.1']['text'],
                                  settings_sha256=extracted.settings_sha256('text', '1.1'))
        extracted.validate(newer)
        newer_info = nf.info_of(newer)
        newer_doc = document.derive(newer, newer_info, review)
        document.validate(newer_doc, newer, newer_info)
        newer_transfer = transfer.from_approved(newer_doc, {})
        transfer.validate(newer_transfer)
        self.assertEqual(newer_transfer['source']['extractor_version'], '1.1')
        self.assertEqual(transfer.encode(newer_transfer), transfer.encode(transfer.from_transfer(newer_transfer, {})))
        wrong = copy.deepcopy(passed)
        wrong['grammar']['profile'] = 'future-profile'
        with self.assertRaises(document.Invalid):
            transfer.validate(wrong)
        self.assertEqual(hashlib.sha256(transfer.encode(transfer.from_approved(approved()[0], {}))).hexdigest(),
                         '3a89586d18ced4f0e370d08efbea9efbbade75803111e490b2d7e5b433f23009')
    @classmethod
    def setUpClass(cls):
        cls.doc, cls.info = approved()
        cls.sent = transfer.from_approved(cls.doc, {"c1": "The printed count was wrong."})
        cls.bytes = transfer.encode(cls.sent)

    def forged(self, change):
        forged = copy.deepcopy(self.sent)
        change(forged)
        with self.assertRaises(document.Invalid):
            transfer.validate(forged)

    def test_the_instructions_are_the_approved_ones_and_nothing_private_goes(self):
        for key in ("conventions", "settings", "sizes", "sections", "accounting"):
            self.assertEqual(self.sent[key], self.doc[key], key)
        text = self.bytes.decode()
        for secret in (*PRIVATE, "7" * 64, self.info["manifest_sha256"], hashlib.sha256(document.encode(self.doc)).hexdigest()):
            self.assertNotIn(secret, text)
        self.assertNotIn("review", self.sent)
        self.assertNotIn("other_files", self.sent["source"])
        self.assertEqual([d["code"] for d in self.doc["diagnostics"]], ["other_files_not_covered"])   # disclosed: about the owner's files
        self.assertEqual(self.sent["diagnostics"], [])
        self.assertEqual(self.sent["decisions"]["corrections"][0]["explanation"], "The printed count was wrong.")
        self.assertEqual({c["explanation"] for c in self.sent["decisions"]["corrections"][1:]}, {None})
        self.assertEqual(self.sent["source"]["regions"], self.doc["source"]["regions"])   # every word of the source: not anonymized

    def test_validation_derives_it_again_and_needs_the_same_bytes(self):
        transfer.validate(json.loads(self.bytes))
        self.assertEqual(transfer.encode(transfer.from_transfer(self.sent, {"c1": "The printed count was wrong."})), self.bytes)
        again = transfer.from_transfer(self.sent, {})
        self.assertEqual({c["explanation"] for c in again["decisions"]["corrections"]}, {None})   # earlier explanations do not go along
        for name in ("zero", "corrected-us", "corrected-uk", "placement-next", "placement-same"):
            made, _info = approved(name, other_files=False)
            sent = transfer.from_approved(made, {})
            transfer.validate(sent)
            self.assertEqual(sent["diagnostics"], made["diagnostics"], name)   # without the owner's other files, the same diagnostics

    def test_forged_shapes_references_counts_and_hashes_are_refused(self):
        row = lambda doc: next(i for s in doc["sections"] for i in s["items"] if i["type"] == "row")
        self.forged(lambda d: d.update(extra=1))
        self.forged(lambda d: d["decisions"]["corrections"][0].update(reason="smuggled"))
        self.forged(lambda d: d["decisions"]["classifications"][0].update(note="smuggled"))
        self.forged(lambda d: d.update(version=2))
        self.forged(lambda d: d.update(grammar={"schema": "stitch-native", "version": 2}))
        self.forged(lambda d: d.update(provenance={"conversion": "reviewed_by_owner"}))
        self.forged(lambda d: row(d)["clauses"][0].update(n={"n": 3}))
        self.forged(lambda d: row(d).update(computed=None))
        self.forged(lambda d: d["summary"].update(advisory=9))
        self.forged(lambda d: d["accounting"].pop())
        self.forged(lambda d: d["source"]["regions"][0].update(text=d["source"]["regions"][0]["text"] + "x"))
        self.forged(lambda d: d["source"]["regions"][0].update(sha256="0" * 64))
        self.forged(lambda d: d["decisions"]["corrections"][0].update(target_sha256="0" * 64))
        self.forged(lambda d: d["decisions"]["corrections"][0].update(text="Row 1: k99."))
        self.forged(lambda d: d["decisions"]["corrections"][0].update(explanation="x" * 501))
        self.forged(lambda d: d["decisions"]["corrections"][0].update(explanation="bad\x00"))
        self.forged(lambda d: d["decisions"]["corrections"].pop())
        self.forged(lambda d: d["decisions"]["settings"].update(terminology="uk"))
        self.forged(lambda d: d["diagnostics"].append({"id": "d1", "code": "unresolved_text", "severity": "blocking"}))
        self.forged(lambda d: d.update(sections="x"))
        with self.assertRaises(document.Invalid):
            transfer.from_transfer(self.sent, {"c99": "no such correction"})

    def test_every_portable_source_field_is_checked_before_anything_is_made(self):
        """Malformed values copied into the source alike would describe themselves: each is refused by its shape first."""
        refused = lambda path, value: self.refuse(path, value)
        for field, value in (("file_sha256", "x"), ("file_size", -1), ("file_size", True), ("file_size", 0), ("file_size", 1.5),
                             ("media_type", {"unexpected": "object"}), ("media_type", "application/pdf"), ("extractor_version", []),
                             ("extractor_version", "9.9"), ("settings_sha256", "x"), ("settings_sha256", "0" * 64), ("kind", "invented"),
                             ("kind", "pdf"), ("scope", "everything"), ("pages", []), ("regions", "x")):
            refused(("source", field), value)
        refused(("source", "pages", 0, "status"), "invented")
        refused(("source", "pages", 0, "status"), "needs_ocr")   # a text file has no such page
        refused(("source", "pages", 0, "number"), 2)
        refused(("source", "pages", 0, "number"), True)
        refused(("source", "pages", 0, "graphics"), 1)
        refused(("source", "pages", 0, "graphics"), True)   # only a PDF page has pictures
        refused(("source", "pages", 0, "regions"), [])
        refused(("source", "regions", 0, "kind"), "invented")
        refused(("source", "regions", 0, "page"), True)
        refused(("source", "regions", 0, "length"), True)
        refused(("source", "regions", 0, "id"), "not the page's")
        self.forged(lambda d: d["source"]["regions"].reverse())   # not in its page's order
        self.forged(lambda d: d["source"]["pages"][0]["regions"].append(d["source"]["pages"][0]["regions"][0]))
        self.forged(lambda d: d["source"]["pages"].append({**d["source"]["pages"][0], "number": 3, "regions": []}))   # numbered with a gap
        self.forged(lambda d: d["source"]["pages"][0].update(extra=1))
        self.forged(lambda d: d["source"]["regions"][0].update(extra=1))
        self.forged(lambda d: d["source"].update(pages=[{"number": n, "status": "ordered", "graphics": False, "regions": []} for n in range(1, 502)],
                                                regions=[]))   # more pages than any source has
        # Nested decisions, as review entries: ids, targets, hashes, kinds and limits.
        refused(("decisions", "corrections", 0, "id"), "bad id with spaces")
        refused(("decisions", "corrections", 0, "target_sha256"), "x")
        refused(("decisions", "corrections", 0, "text"), "")
        refused(("decisions", "corrections", 0, "text"), "x" * 2001)
        refused(("decisions", "corrections", 0, "explanation"), 5)
        refused(("decisions", "classifications", 0, "as"), "invented")
        refused(("decisions", "classifications", 0, "reason"), "invented")
        refused(("decisions", "pages", 0, "page"), True)
        refused(("decisions", "pages", 0, "decision"), "invented")
        refused(("decisions", "settings", "craft"), "invented")
        self.forged(lambda d: d["decisions"]["corrections"].append(dict(d["decisions"]["corrections"][0])))   # the same id twice
        self.forged(lambda d: d["decisions"].update(corrections={}))
        self.forged(lambda d: d["decisions"]["settings"].update(extra=1))

    def test_a_pdf_source_of_this_extraction_is_portable_too(self):
        from app.extraction import manifest as extracted
        source = {**copy.deepcopy(self.sent["source"]), "kind": "pdf", "media_type": "application/pdf", "settings_sha256": extracted.settings_sha256("pdf")}
        for region in source["regions"]:   # a PDF has no blank regions: its empty lines are not read at all
            region["kind"] = "body" if region["kind"] == "blank" else region["kind"]
        source["pages"][0]["graphics"] = True
        decisions = copy.deepcopy(self.sent["decisions"])
        decisions["pages"].append({"id": "p2", "page": 1, "decision": "graphics_decorative"})   # its pictures, decided on
        made = transfer.project(transfer._derive(source, decisions), {})
        transfer.validate(made)
        self.assertEqual(made["source"]["kind"], "pdf")
        for field, value in (("media_type", "text/plain"), ("settings_sha256", extracted.settings_sha256("text"))):
            forged = copy.deepcopy(made)
            forged["source"][field] = value
            with self.assertRaises(document.Invalid):
                transfer.validate(forged)

    def test_a_reviewed_transfer_is_approvable_not_a_blocked_draft(self):
        text, craft, terms, _fixes = rx.EXAMPLES_MADE["corrected"]
        source = nf.manifest_of(text)
        info = nf.info_of(source, other_files=[])
        draft = document.derive(source, info, rx.review_of(source, craft, terms, []))   # nothing corrected: it still blocks
        self.assertGreater(draft["summary"]["blocking"], 0)
        made = transfer.project(draft, {})
        with self.assertRaises(document.Invalid) as caught:
            transfer.validate(made)
        self.assertEqual(caught.exception.code, "not_approved")
        with self.assertRaises(document.Invalid):
            transfer.from_approved(draft, {})

    def refuse(self, path, value):
        forged = copy.deepcopy(self.sent)
        place = forged
        for step in path[:-1]:
            place = place[step]
        place[path[-1]] = value
        with self.assertRaises(document.Invalid, msg=f"{path} = {value!r}"):
            transfer.validate(forged)
        with self.assertRaises(document.Invalid):
            transfer.from_approved({**self.doc, "summary": {**self.doc["summary"], "blocking": 1}}, {})


class TransferScenarios(StorageCase):
    def test_native_transfer_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "native_transfer_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_released_upgrades_are_as_they_were(self):
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    def test_the_upgrade_keeps_every_row_and_passes_nothing_on(self):
        self.run_step(NINETEEN)
        before, files = self.everything(), self.library_files()
        for failure in ("migration", "crash"):
            self.fail_to_start(failure, "v0020_native_transfer")
            self.assertEqual(self.everything(), before, failure)
        self.start()
        after = self.upgraded(before[1])
        with closing(sqlite3.connect(self.db)) as conn:
            schema_after = {row[0]: row[1] for row in conn.execute("SELECT name, sql FROM sqlite_master")}
        later = ("new_account_has_a_profile", "chart_", "pattern_revision_chart", 'share_charts', 'submission_round_charts', 'community_version_charts',
                 'received_charts', 'submission_charts', 'community_charts', 'native_import_', 'ai_import_', 'image_readings', 'native_formats',
                 'import_assistance_preferences', 'native_assistance_', 'pattern_folder', 'social_post_patterns', 'pattern_authoring_',
                 'pattern_authored_versions', 'admin_previews', 'ravelry_', 'pattern_notes', 'project_pattern',
                 'pattern_provider', 'users_username_key',
                 'removed_mailbox_ends_gravatar', 'replaced_mailbox_ends_gravatar',
                 'share_folder_members')   # later additive sidecars (v0021-v0037, v0039-v0047, v0049)
        schema_before, kept = {row[1]: row[3] for row in before[0]}, {name: sql for name, sql in schema_after.items()
                                                                      if not name.removeprefix("sqlite_autoindex_").startswith((*ADDED, *later))}
        self.assertEqual((set(schema_before) - set(kept), set(kept) - set(schema_before)), (set(), set()))
        for name, sql in schema_before.items():   # every other table, index and trigger as it was
            if name not in ("project_positions", "project_cues", "project_bookmarks", *REBUILT):  # v22 chart places; v38
                self.assertEqual(kept[name], as_upgraded(name, sql), name)
        self.assertEqual({name for name in schema_after if name in ADDED}, set(ADDED))
        for table in set(before[1]) - {"schema_migrations", "sessions", "pattern_search"}:
            old_columns = before[1][table][0].keys() if before[1][table] else ()
            self.assertEqual([{key: row[key] for key in old_columns} for row in after[table]], before[1][table], table)
        for table in ADDED:
            self.assertEqual(after[table], [], table)   # nothing was passed on before; nothing is now without being chosen
        self.assertEqual(after['native_formats'],[])  # the real older approved bytes stay format 1
        self.assertTrue(before[1]["pattern_revision_native"] and before[1]["shares"] and before[1]["community_versions"])
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][19]["report_json"]),
                         {"approved_native_kept": 1, "community_versions_kept": len(before[1]["community_versions"]), "shares_kept": 1})
        [snapshot] = (self.data / "backups").glob("before-v0020-*.db")
        self.assertEqual(self.everything(snapshot), before)
        self.assertEqual(self.library_files(), files)
        self.assertIn("after-ok", self.start(AFTER))


# A database of version 19 made by the app: Ana's approved written pattern with private notes in its review, shared with
# Ben, who copied it; and the starter patterns of the Community.
NINETEEN = """
from app.db import upgrade
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:19]
upgrade.available = lambda: earlier
import native_scenarios
from project_scenarios import new_id
from app.projects import service as projects
from app.native import places
def old_position(conn, project_id):
    row = dict(conn.execute('SELECT source,page,page_offset,scroll_y,zoom,section,cue,native,revision FROM project_positions WHERE project_id=?', (project_id,)).fetchone())
    return {**row, 'native': places.read(row['native'])}
projects._position = old_position
native_scenarios.Native.setUpClass()
h = native_scenarios.Native()
recipe, _source, _extraction, draft = h.drafted(terminology='us')
review = h.resolved(draft)
review['corrections'][0]['reason'] = 'PRIVATE reason'
review['classifications'][0]['note'] = 'PRIVATE classification note'
h.approve(h.ok(h.save(draft, review)))
for client, name in ((h.ana, 'ana'), (h.ben, 'ben')):
    h.ok(client.put('/api/sharing/name', json={'name': name}))
body = {'kind': 'pattern', 'id': recipe, 'recipient': 'ben', 'basis': 'own_work', 'rights': {'copy': True}}
seen = h.ok(h.ana.post('/api/sharing/preview', json=body))
share = h.ok(h.ana.post('/api/shares', json={**body, 'operation_id': new_id(), 'expect': seen['expect']}))['share']
h.ok(h.ben.post(f"/api/shared/{share['id']}/copy", json={'operation_id': new_id()}))
"""

# After the upgrade, nothing that was shared carries a written pattern, and Ana can now choose to pass hers on.
AFTER = """
from app.core.database import database
from project_scenarios import new_id
ana, ben = sign_in(TestClient(app), 'ana'), sign_in(TestClient(app), 'ben')
[share] = ana.get('/api/shares').json()['shares']
assert share['native'] is False, share
assert 'native' not in ben.get(f"/api/shared/{share['id']}").json()   # as version 19 showed it
assert ben.get(f"/api/shared/{share['id']}/native").status_code == 404
with database() as conn:
    revision = conn.execute("SELECT revision_id FROM pattern_revision_native").fetchone()[0]
body = {'kind': 'pattern', 'id': share['recipe_id'], 'recipient': 'ben', 'basis': 'own_work', 'rights': {}, 'native': {'revision': revision}}
seen = ana.post('/api/sharing/preview', json=body).json()
kept = {key: value for key, value in body.items() if key not in ('kind', 'id', 'recipient')}
made = ana.post(f"/api/shares/{share['id']}/replace", json={**kept, 'operation_id': new_id(), 'expect': seen['expect']})
assert made.status_code == 200, made.text
sent = ben.get(f"/api/shared/{made.json()['share']['id']}/native")
assert sent.status_code == 200 and b'PRIVATE' not in sent.content and json.loads(sent.content)['schema'] == 'stitch-native-transfer', sent.text[:200]
print('after-ok')
"""


if __name__ == "__main__":
    unittest.main()
