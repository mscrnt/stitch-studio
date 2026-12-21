"""Reading approved written patterns in projects (ADR-031, ST-101C1): the rules of a place, the files and places of a
project in a fresh process, and the upgrade from version 18 with real rows, also when it fails or the process dies."""
import hashlib
import json
import re
import sqlite3
import unittest
from contextlib import closing

import native_fixtures as nf
import reading_examples
from app.native import document, grammar, places
from test_native import RELEASED as RELEASED_17
from test_projects import BACKEND, NEWEST, PRELUDE, REBUILT, StorageCase

RELEASED = {**RELEASED_17, "v0018_native": "7c7e6ddd4f055815c8ae5dd67ec1c59e96569c54ffa4393b6396d753f8dc4071"}   # as committed in 3f1f48b
PLACES = ("project_positions", "project_cues", "project_bookmarks")
EXAMPLES = BACKEND / "tests" / "fixtures" / "native"

TWO_SIZES = """# Invented Pebble Mitt

Sizes: S (M)
US terms.

## Cuff
Cast on 8 (12) sts.
Row 1: *k2, p2; rep from * to end.
Row 2: k1, [k2tog, k1] 2 (3) times, k to end (6 (9) sts).
Rows 3-4: Rep rows 1-2.
Rep rows 1-2 2 (3) more times.

## Finishing
Weave in the ends.
"""


def made(text=nf.KNIT, review=None):
    source = nf.manifest_of(text)
    known = nf.info_of(source)
    built = document.derive(source, known, review or document.empty_review("knitting", "en", "us"))
    data = json.dumps(built).encode()
    return places.Document(hashlib.sha256(data).hexdigest(), built), built


def example(name: str) -> places.Document:
    data = (EXAMPLES / f"{name}.stitch-native.json").read_bytes()
    return places.Document(hashlib.sha256(data).hexdigest(), json.loads(data))


def _repeats(clauses):
    for clause in clauses:
        if clause["type"] == "repeat":
            yield clause
            yield from _repeats(clause["body"])


def _shape(clauses):
    """Clauses as what they say: without ids, source spans, stated counts or the notes that a turning chain owns."""
    out = []
    for clause in clauses:
        if clause["type"] in ("stated", "note"):
            continue
        item = {key: value for key, value in clause.items() if key not in ("id", "source", "span")}
        if clause["type"] == "repeat":
            item["body"] = _shape(clause["body"])
        out.append(item)
    return out


def steps(doc: places.Document, kind: str) -> list[dict]:
    return [item for item in doc.steps if item["type"] == kind]


def place(doc, node, size=0, index=0, repeats=(), **more):
    return {"v": 1, "document": doc.sha256, "size": size, "node": node, "range": index, "repeats": list(repeats), **more}


class Places(unittest.TestCase):
    """What a place may be: only steps of this document, within their rows and repeats for the chosen size."""

    def test_as_written_steps_have_source_bound_places_without_invented_counts(self):
        built=reading_examples.as_written()
        self.assertEqual(json.loads((EXAMPLES/'as-written.stitch-native.json').read_text(encoding='utf-8')),built)
        doc=example('as-written');work,=steps(doc,'work')
        self.assertEqual(doc.length(work,1),(1,True))
        self.assertTrue(places.check(doc,place(doc,work['id'],size=1,quote='20 (24) cm'),'bookmark'))
        self.refused(doc,place(doc,work['id'],index=1))
        self.assertEqual(steps(doc,'row')[-1]['computed'],[None,None])
        references=reading_examples.reference_notes()
        self.assertEqual(json.loads((EXAMPLES/'reference-notes.stitch-native.json').read_text(encoding='utf-8')),references)
        doc=example('reference-notes')
        self.assertEqual([n['type'] for n in doc.steps],['setup','row','row'])
        note=next(i for s in references['sections'] for i in s['items'] if i['type']=='reference')
        self.refused(doc,place(doc,note['id']),kind='bookmark')
        headings=reading_examples.section_headings()
        self.assertEqual(json.loads((EXAMPLES/'section-headings.stitch-native.json').read_text(encoding='utf-8')),headings)
        doc=example('section-headings');rows=steps(doc,'row')
        self.assertEqual([n['from'] for n in rows],[1,1])
        self.assertEqual(rows[1]['computed'],[4])
        self.assertTrue(places.check(doc,place(doc,rows[1]['id']),'bookmark'))
        self.refused(doc,place(doc,headings['sections'][-1]['id']),kind='bookmark')
        excluded=[i for s in headings['sections'] for i in s['items'] if i.get('status')=='excluded']
        self.assertEqual(len(excluded),2)
        self.assertEqual(len(doc.steps),3)
        for item in excluded:self.refused(doc,place(doc,item['id']),kind='bookmark')
        figures=reading_examples.reference_figures()
        self.assertEqual(json.loads((EXAMPLES/'reference-figures.stitch-native.json').read_text(encoding='utf-8')),figures)
        doc=example('reference-figures')
        self.assertEqual([n['type'] for n in doc.steps],['setup','row'])
        for image in figures['figures']:self.refused(doc,place(doc,image['id']),kind='bookmark')
        roles=reading_examples.source_roles()
        self.assertEqual(json.loads((EXAMPLES/'source-roles.stitch-native.json').read_text(encoding='utf-8')),roles)
        doc=example('source-roles')
        self.assertEqual([n['type'] for n in doc.steps],['setup','row','work'])
        self.assertEqual(next(n for n in doc.steps if n['type']=='row')['computed'],[4])
        for item in (n for s in roles['sections'] for n in s['items'] if n['type']=='reference'):
            self.refused(doc,place(doc,item['id']),kind='bookmark')

    def refused(self, doc, value, code="anchor_unknown", kind="position"):
        with self.assertRaises(places.Invalid) as raised:
            places.check(doc, value, kind)
        self.assertEqual(raised.exception.code, code)

    def test_loop_work_fixture_keeps_placement_counts_and_repeat_places(self):
        built=reading_examples.loop_work()
        self.assertEqual(json.loads((EXAMPLES/'loop-work.stitch-native.json').read_text(encoding='utf-8')),built)
        doc=example('loop-work');rows=steps(doc,'row');group=rows[-1]['clauses'][0]
        self.assertEqual([r['computed'] for r in rows],[[8,12]]*4)
        self.assertEqual(doc.turns(group,1),(2,True))
        self.assertTrue(places.check(doc,place(doc,rows[-1]['id'],size=1,repeats=[{'node':group['id'],'turn':1}]),'position'))

    def test_corrected_foundation_fixture_keeps_starting_chain_and_each_stitch_places(self):
        built=reading_examples.foundations()
        self.assertEqual(json.loads((EXAMPLES/'foundations.stitch-native.json').read_text(encoding='utf-8')),built)
        doc=example('foundations');first,second=steps(doc,'row')
        self.assertEqual([first['computed'],second['computed']],[[6,8],[12,16]])
        self.assertTrue(places.check(doc,place(doc,first['id'],size=1),'bookmark'))
        self.assertTrue(places.check(doc,place(doc,second['id'],size=1),'position'))

    def test_each_space_group_is_source_linked_and_its_turn_count_stays_unknown(self):
        built=reading_examples.each_space()
        self.assertEqual(json.loads((EXAMPLES/'each-space.stitch-native.json').read_text(encoding='utf-8')),built)
        doc=example('each-space');row=steps(doc,'row')[0];group=row['clauses'][0]
        self.assertEqual(doc.turns(group,0),(places.MOST_TURNS,False))
        self.assertTrue(places.check(doc,place(doc,row['id'],repeats=[{'node':group['id'],'turn':places.MOST_TURNS-1}]),'position'))
        self.refused(doc,place(doc,row['id'],repeats=[{'node':group['id'],'turn':places.MOST_TURNS}]))

    def test_steps_rows_and_sizes(self):
        doc, _built = made()
        setup, row7 = steps(doc, "setup")[0], next(item for item in steps(doc, "row") if item["from"] == 7)
        self.assertEqual(json.loads(places.check(doc, place(doc, setup["id"], size=5), "position")),
                         {"v": 1, "document": doc.sha256, "size": 5, "node": setup["id"], "range": 0, "repeats": [], "view": "native"})
        self.refused(doc, place(doc, setup["id"], size=6))          # six sizes: 0 to 5
        self.refused(doc, place(doc, setup["id"], index=1))         # a cast-on is one step
        sizes = next(item for section in _built["sections"] for item in section["items"] if item["type"] == "meta")
        self.refused(doc, place(doc, sizes["id"]))                  # materials are shown, not stepped through
        self.refused(doc, place(doc, "row:p9r9:9"))                 # not in this document
        self.refused(doc, {**place(doc, row7["id"]), "extra": 1})
        self.refused(doc, place(doc, row7["id"], view="pictures"))
        self.refused(doc, place(doc, row7["id"], size=True))        # a boolean is not a size
        self.assertEqual(places.check(doc, "", "position"), "")

    def test_another_document_is_stale(self):
        doc, _built = made()
        other, _ = made(nf.ROUNDS)
        row = steps(doc, "row")[0]
        self.refused(other, place(doc, row["id"]), "anchor_stale")
        self.refused(None, place(doc, row["id"]), "anchor_stale")   # a project whose version has no written pattern

    def test_ranges_references_and_repeats(self):
        doc, _built = made()
        row1, row7 = (next(item for item in steps(doc, "row") if item["from"] == n) for n in (1, 7))
        labelled, more = steps(doc, "ref")
        self.assertEqual((doc.length(labelled, 0), doc.length(more, 0)), ((4, True), (2, True)))
        self.assertEqual(doc.shown(labelled, 1)["from"], 2)          # 'Rows 3-6: rep rows 1-2': its second row is row 2
        self.assertEqual(doc.shown(more, 0)["id"], row7["id"])       # 'Rep rows 7-8 1 more times': row 7, then 8
        self.refused(doc, place(doc, labelled["id"], index=4))
        [group] = [c for c in row7["clauses"] if c["type"] == "repeat"]
        self.assertEqual(doc.turns(group, 3), (3, True))
        places.check(doc, place(doc, more["id"], index=0, repeats=[{"node": group["id"], "turn": 2}]), "position")
        self.refused(doc, place(doc, more["id"], index=0, repeats=[{"node": group["id"], "turn": 3}]))
        self.refused(doc, place(doc, more["id"], index=1, repeats=[{"node": group["id"], "turn": 0}]))   # row 8 has no such repeat
        # 'rep from * to end': how often depends on the stitches, which the reader does not count. Bounded, and unknown.
        [to_end] = [c for c in row1["clauses"] if c["type"] == "repeat"]
        self.assertEqual(doc.turns(to_end, 0), (places.MOST_TURNS, False))
        places.check(doc, place(doc, labelled["id"], index=0, repeats=[{"node": to_end["id"], "turn": 500}]), "position")
        self.refused(doc, place(doc, row1["id"], repeats=[{"node": to_end["id"], "turn": places.MOST_TURNS}]))
        self.refused(doc, place(doc, row1["id"], repeats=[{"node": to_end["id"], "turn": 0}] * 7))

    def test_a_place_depends_on_the_size(self):
        doc, _built = made(TWO_SIZES)
        more = steps(doc, "ref")[1]
        self.assertEqual((doc.length(more, 0), doc.length(more, 1)), ((4, True), (6, True)))
        places.check(doc, place(doc, more["id"], size=1, index=5), "position")
        self.refused(doc, place(doc, more["id"], size=0, index=5))    # S works rows 1-2 twice more, M three times
        row2 = next(item for item in steps(doc, "row") if item["from"] == 2)
        [group] = [c for c in row2["clauses"] if c["type"] == "repeat"]
        places.check(doc, place(doc, row2["id"], size=1, repeats=[{"node": group["id"], "turn": 2}]), "position")
        self.refused(doc, place(doc, row2["id"], size=0, repeats=[{"node": group["id"], "turn": 2}]))
        unknown = json.loads(json.dumps(doc.steps[doc.at[more["id"]]]))
        unknown["times"] = {"per_size": [2, None]}
        self.assertEqual(doc.length(unknown, 1), (2 * places.MOST_PASSES, False))   # never computed: bounded and unknown

    def test_the_examples_for_the_app_are_what_the_server_makes(self):
        # app/frontend/src/projects/nativeNav.test.mjs reads these: the reader is tested on the documents the server derives.
        for name, text, craft, terms in (("knit", nf.KNIT, "knitting", "us"), ("mitt", TWO_SIZES, "knitting", "us"), ("coaster-uk", nf.CROCHET_UK, "crochet", "uk")):
            source = nf.manifest_of(text)
            built = document.derive(source, nf.info_of(source), document.empty_review(craft, "en", terms))
            self.assertEqual(json.loads((EXAMPLES / f"{name}.stitch-native.json").read_text(encoding="utf-8")), built, name)

    def test_a_step_or_repeat_that_a_size_works_no_times(self):
        # 'Rep row 1 0 more times' is known to be no rows, not an unknown number: no place is there, and the device
        # (nativeNav.test.mjs) is held to the same cases.
        doc = example("zero")
        cases = json.loads((EXAMPLES / "zero-places.json").read_text(encoding="utf-8"))
        for node, size, length, known in cases["lengths"]:
            self.assertEqual(doc.length(doc.steps[doc.at[node]], size), (length, known), (node, size))
        repeats = {clause["id"]: clause for item in doc.steps for clause in _repeats(item.get("clauses", []))}
        for node, size, turns, known in cases["turns"]:
            self.assertEqual(doc.turns(repeats[node], size), (turns, known), (node, size))
        for node, size, index, path, valid in cases["places"]:
            value = place(doc, node, size=size, index=index, repeats=path)
            if valid:
                places.check(doc, value, "position")
            else:
                self.refused(doc, value)
        # A number that is not given stays unknown and bounded.
        unknown = {**doc.steps[doc.at["ref:p1r6:34"]], "times": None}
        self.assertEqual(doc.length(unknown, 0), (places.MOST_PASSES, False))

    def test_the_examples_for_reading_are_what_the_server_makes(self):
        for name in reading_examples.EXAMPLES_MADE:
            self.assertEqual(json.loads((EXAMPLES / f"{name}.stitch-native.json").read_text(encoding="utf-8")), reading_examples.made(name), name)

    def test_the_words_said_for_corrected_clauses_read_back_as_the_same_clauses(self):
        # A corrected clause has no words in the source; the reader says it again (nativeNav.clauseText, pinned by
        # corrected-clauses.json). Read by the grammar, those words must be the very clauses that were approved.
        said = json.loads((EXAMPLES / "corrected-clauses.json").read_text(encoding="utf-8"))
        for name, words in said.items():
            built = json.loads((EXAMPLES / f"{name}.stitch-native.json").read_text(encoding="utf-8"))
            craft, terms = built["settings"]["craft"], built["settings"]["terminology"]
            rows = [item for section in built["sections"] for item in section["items"] if item.get("correction")]
            self.assertEqual(sorted(words), sorted(clause["id"] for row in rows for clause in row["clauses"]), name)
            for row in rows:
                # A clause that is not said (None: the reader defers to the corrected words) is left out on both sides.
                # The grammar reads a turning chain's note as a clause of its own: '(counts as a st)' after a comma.
                said_ = [clause for clause in row["clauses"] if words[clause["id"]] is not None]
                text = ", ".join(words[clause["id"]] for clause in said_).replace(" (counts as", ", (counts as").replace(" (does not", ", (does not")
                read = grammar.clauses(text, 0, len(text), craft)
                grammar.resolve(read, craft, terms)
                self.assertEqual(_shape(read), _shape(said_), (name, row["id"], text))

    def test_where_a_crochet_stitch_goes_is_never_said_when_it_was_not_kept(self):
        # 'next' and 'same' stitch read alike, so the approved clauses of the two corrections are the same: the words
        # that differ are only in the corrections, which the reader shows as they are. It says neither (corrected-clauses.json).
        documents = {word: json.loads((EXAMPLES / f"placement-{word}.stitch-native.json").read_text(encoding="utf-8")) for word in ("next", "same")}
        rows = {word: [item for section in doc["sections"] for item in section["items"] if item.get("correction")] for word, doc in documents.items()}
        self.assertEqual([_shape(row["clauses"]) for row in rows["next"]], [_shape(row["clauses"]) for row in rows["same"]])
        self.assertEqual([entry["text"] for entry in documents["same"]["review"]["corrections"]],
                         [text for _old, text in reading_examples.PLACEMENT_FIXES["same"]])
        said = json.loads((EXAMPLES / "corrected-clauses.json").read_text(encoding="utf-8"))
        self.assertEqual(said["placement-next"], said["placement-same"])
        for words in said.values():
            self.assertFalse([text for text in words.values() if text and re.search(r"\b(next|same)\b", text)])

    def test_chosen_words_are_from_the_step(self):
        doc, _built = made()
        row7 = next(item for item in steps(doc, "row") if item["from"] == 7)
        self.assertIn('"quote":"[k2tog, k2] 3 times"', places.check(doc, place(doc, row7["id"], quote="[k2tog, k2] 3 times"), "cue"))
        self.refused(doc, place(doc, row7["id"], quote="sew the side seams"), kind="cue")
        self.refused(doc, place(doc, row7["id"], quote="x" * 121), kind="bookmark")
        self.refused(doc, place(doc, row7["id"], view="native"), kind="bookmark")   # only a reading place says what is shown


class Sources(unittest.TestCase):
    """The file a written pattern was read from: by its hash, and pictures only if they are of that file."""

    def described(self, assets):
        from unittest import mock
        from app.projects import service

        row = {"kind": "approved", "native_sha256": "a" * 64, "native_size": 10, "file_sha256": "b" * 64, "advisory": 0, "approved_at": "2026-12-18T00:00:00Z",
               "received_at": None, "source_number": 1}   # the shape of transfers.native_of() (version 20)
        with mock.patch("app.native.service.native_of", return_value=row), mock.patch("app.projects.revisions.is_present", return_value=True), mock.patch('app.recipes.authoring.presentation',return_value={}):
            return service._native(None, "revision", assets, lambda asset: {"id": asset["id"]})

    def test_another_pdf_of_the_same_version_is_never_its_source(self):
        page = {"id": "page-1", "role": "page", "sha256": "d" * 64}
        other = self.described([{"id": "shown", "role": "pdf", "sha256": "c" * 64}, {"id": "upload", "role": "source", "sha256": "b" * 64}, page])
        self.assertEqual(other["source"], {"file": {"id": "upload"}, "role": "source", "sha256": "b" * 64, "previews": False})
        same = self.described([{"id": "shown", "role": "pdf", "sha256": "b" * 64}, {"id": "upload", "role": "source", "sha256": "b" * 64}, page])
        self.assertEqual(same["source"], {"file": {"id": "shown"}, "role": "pdf", "sha256": "b" * 64, "previews": True})
        gone = self.described([{"id": "shown", "role": "pdf", "sha256": "c" * 64}, page])
        self.assertEqual(gone["source"], {"file": None, "role": None, "sha256": "b" * 64, "previews": False})
        self.assertEqual(other["file"]["id"], "native-" + "a" * 64)


class ReadingTests(StorageCase):
    def test_reading_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "reading_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_released_upgrades_are_as_they_were(self):
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    def test_the_upgrade_keeps_every_place_record_and_count(self):
        self.run_step(EIGHTEEN)
        before, files = self.everything(), self.library_files()
        for failure in ("migration", "crash"):
            self.fail_to_start(failure, "v0019_reading")
            self.assertEqual(self.everything(), before, failure)
        self.start()
        after = self.upgraded(before[1])
        schema_before = {row[1]: row[3] for row in before[0]}
        with closing(sqlite3.connect(self.db)) as conn:
            schema_after = {row[0]: row[1] for row in conn.execute("SELECT name, sql FROM sqlite_master")}
        for name, sql in schema_before.items():   # every other table, index and trigger as it was
            if name not in PLACES and name not in REBUILT:
                if name=='user_preferences':   # the later v0032 adds the existing start-page choice
                    sql=sql[:-1]+", start_page TEXT NOT NULL DEFAULT 'resume'\nCHECK (start_page IN ('resume','home','projects','recipes','community','inventory','shared','timeline','stats','help')))"
                self.assertEqual(schema_after.get(name), sql, name)
        self.assertEqual({name for name in schema_after if name.startswith("project_bookmarks")}, {"project_bookmarks"})
        for table in set(before[1]) - {"schema_migrations", "sessions", "pattern_search"}:
            old = [{key: row[key] for key in before[1][table][0]} for row in after[table]] if before[1][table] else after[table]
            self.assertEqual(old, before[1][table], table)
        for table in PLACES:
            self.assertTrue(before[1][table], f"{table} had rows")
            self.assertEqual({row["native"] for row in after[table]}, {""}, table)
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual(json.loads(after["schema_migrations"][18]["report_json"]), {"bookmarks_kept": 2, "positions_kept": 1, "cues_kept": 2})
        [snapshot] = (self.data / "backups").glob("before-v0019-*.db")
        self.assertEqual(self.everything(snapshot), before)
        self.assertEqual(self.library_files(), files)
        self.assertIn("after-ok", self.start(AFTER))


# A database of version 18 made by the app: a member's project on a text pattern, with counts, notes, a reading place,
# working steps and bookmarks in its text, parts, a reminder and worked time. Steps and bookmarks are written as version 18 wrote them.
EIGHTEEN = """
from app.db import upgrade
earlier = [upgrade.Upgrade(path) for path in sorted(upgrade.VERSIONS.glob('v*.sql'))][:18]
upgrade.available = lambda: earlier
""" + PRELUDE + """
import json
from app.core.database import database
from app.projects import service as projects
projects._position = lambda conn, project_id: dict(conn.execute("SELECT source, page, page_offset, scroll_y, zoom, section, cue, revision "
                                                                "FROM project_positions WHERE project_id=?", (project_id,)).fetchone())
owner = setup()
assert owner.post('/api/admin/users', json={'username': 'ana', 'password': PASSWORD}).status_code == 200
ana = sign_in(TestClient(app), 'ana')
waiting = ana.post('/api/import/text', json={'text': 'Cast on 4 sts.\\n\\nRow 1: k4 (4 sts).\\n', 'title': 'Invented strip', 'format': 'plain'}).json()
recipe = ana.post(f"/api/import/confirm/{waiting['recipe_id']}", json={'title': 'Invented strip'}).json()['recipe_id']
project = ana.post('/api/projects', json={'recipe_id': recipe}).json()
pid = project['id']
[text] = [s['original'] for s in project['revision']['sources'] if s['source'] == 'text']
for n in range(3):
    assert ana.post(f'/api/projects/{pid}/counter-events', json={'event_id': f'upgrade-event-{n}', 'kind': 'delta', 'counter': 'row', 'delta': 1}).status_code == 200, n
assert ana.put(f'/api/projects/{pid}/notes', json={'base_revision': 0, 'body': 'invented note'}).status_code == 200
assert ana.put(f'/api/projects/{pid}/position', json={'base_revision': 0, 'source': 'text', 'page': 1, 'section': 'Row 1', 'cue': 'cue-upgrade-1'}).status_code == 200
for kind, rid, values in (('part', 'part-upgrade-1', {'name': 'Cuff', 'position': 1}),
                          ('reminder', 'rem-upgrade-1', {'note': 'Buy buttons', 'due_at': '2026-12-20T10:00:00.000Z'}),
                          ('work', 'work-upgrade-1', {'started_at': '2026-12-17T10:00:00.000Z', 'ended_at': '2026-12-17T10:30:00.000Z', 'source': 'typed'})):
    answer = ana.post(f'/api/projects/{pid}/records', json={'op_id': f'op-{rid}', 'kind': kind, 'id': rid, 'base_version': 0, 'set': values})
    assert answer.status_code == 200, answer.text
with database(write=True) as conn:   # as version 18 wrote them: no written places then
    for n, (source, asset, page, quote) in enumerate((('text', text['id'], 1, 'k4'), ('', '', 0, ''))):
        conn.execute("INSERT INTO project_cues (project_id, id, label, body, position, source, asset, page, quote, version, created_at, updated_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,1,'2026-12-17T10:00:00Z','2026-12-17T10:00:00Z')", (pid, f'cue-upgrade-{n + 1}', 'Step', 'Knit it', n, source, asset, page, quote))
    for n in range(2):
        conn.execute("INSERT INTO project_bookmarks (project_id, id, name, position, source, asset, page, quote, version, removed_at, created_at, updated_at) "
                     "VALUES (?,?,?,?,'text',?,?,'',1,?,'2026-12-17T10:00:00Z','2026-12-17T10:00:00Z')",
                     (pid, f'mark-upgrade-{n + 1}', f'Mark {n + 1}', n, text['id'], n, None if n == 0 else '2026-12-17T11:00:00Z'))
"""

# After the upgrade the app reads all of it, and a place in the text is still set like before.
AFTER = """
ana = sign_in(TestClient(app), 'ana')
[project] = ana.get('/api/projects').json()['projects']
detail = ana.get(f"/api/projects/{project['id']}").json()
assert detail['position']['native'] == '' and detail['position']['page'] == 1 and detail['position']['cue'] == 'cue-upgrade-1', detail['position']
assert detail['revision']['native'] is None
assert [c['native'] for c in detail['records']['cues']] == ['', ''] and [b['name'] for b in detail['records']['bookmarks']] == ['Mark 1']
[text] = [s['original'] for s in detail['revision']['sources'] if s['source'] == 'text']
moved = ana.post(f"/api/projects/{project['id']}/records", json={'op_id': 'op-after-1', 'kind': 'bookmark', 'id': 'mark-upgrade-1', 'base_version': 1,
                 'set': {'source': 'text', 'asset': text['id'], 'page': 0, 'page_offset': 0, 'zoom': 1, 'quote': ''}})
assert moved.status_code == 200 and moved.json()['record']['page'] == 0 and moved.json()['record']['native'] == '', moved.text
print('after-ok')
"""


if __name__ == "__main__":
    unittest.main()
