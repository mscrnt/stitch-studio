"""Parts, reminders, working time and photos: the rules, the upgrade, and a backup from before and after it."""
import hashlib
import json
import sqlite3
import unittest
from contextlib import closing

from test_community import BEFORE as EARLIER, RELEASED
from test_projects import BACKEND, NEWEST, StorageCase

RELEASED = {**RELEASED, "v0006_community": "e7c5f6590df7c992ce4ae8a1d5fe840ce6ccb9841c77b0a48e0c6fa95c893572"}
TABLES = ("project_parts", "project_reminders", "project_work", "project_photos", "project_record_ops")
# A real database of the version before this one. Its records name files that were never stored, so it makes no backup.
BEFORE = EARLIER.replace("upgrade.available()[:5]", "upgrade.available()[:6]").replace("== [1, 2, 3, 4, 5]", "== [1, 2, 3, 4, 5, 6]")
assert BEFORE != EARLIER


class RecordTests(StorageCase):
    def test_record_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "record_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def test_released_upgrades_are_as_they_were(self):
        for name, checksum in RELEASED.items():
            path = BACKEND / "app" / "db" / "versions" / name
            self.assertEqual(hashlib.sha256(path.with_suffix(".sql").read_bytes() + b"\0" + path.with_suffix(".py").read_bytes()).hexdigest(), checksum, name)

    def test_the_upgrade_only_adds_empty_tables(self):
        self.run_step(BEFORE)
        before, files = self.everything(), self.library_files()
        for failure in ("migration", "crash"):
            self.fail_to_start(failure, "v0007_records")
            self.assertEqual(self.everything(), before)
        self.start()
        after = self.dump()
        for table in set(before[1]) - {"schema_migrations", "sqlite_sequence", "pattern_search", "sessions", "community_entries", "community_versions", "pattern_owners", "label_owners"}:
            self.assert_kept(after, before[1], table)
        self.assertEqual(after["schema_migrations"][:6], before[1]["schema_migrations"])
        self.assertEqual([row["version"] for row in after["schema_migrations"]], list(range(1, NEWEST + 1)))
        self.assertEqual({table: after[table] for table in TABLES}, {table: [] for table in TABLES})
        [snapshot] = (self.data / "backups").glob("before-v0007-*.db")
        self.assertEqual(self.everything(snapshot), before)
        for _ in range(2):
            self.start()
            self.assertEqual((self.dump(), self.library_files()), (after, files))

    def test_a_database_from_before_is_still_accepted(self):
        self.run_step(BEFORE)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("DELETE FROM sessions")
        result = self.python("-c", f"""
from pathlib import Path
from app.backups import archive
facts, needed = archive._examine(Path({str(self.db)!r}))
assert (facts['schema_version'], facts['project_photos']) == (6, 0) and needed, facts""")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_backup_brings_back_records_and_photos(self):
        facts = json.loads(self.start("""
            from app.backups import service
            from record_scenarios import at, photo_with_place
            owner = setup()
            assert owner.post('/api/admin/users', json={'username': 'ana', 'password': PASSWORD}).status_code == 200
            ana = sign_in(TestClient(app), 'ana')
            def ok(answer):
                assert answer.status_code == 200, answer.text
                return answer.json()
            recipe = ok(ana.post('/api/recipes', data={'title': 'Ball'}, files=[('files', ('p.pdf', os.environ['PDF'].encode('latin-1'), 'application/pdf'))]))['id']
            project = ok(ana.post('/api/projects', json={'recipe_id': recipe}))['id']
            part = {'op_id': 'the-lost-answer', 'kind': 'part', 'id': 'part-00001', 'base_version': 0, 'set': {'name': 'Body', 'position': 1, 'done': True}}
            ok(ana.post(f'/api/projects/{project}/records', json=part))
            ok(ana.post(f'/api/projects/{project}/records', json={'op_id': 'reminder-op', 'kind': 'reminder', 'id': 'reminder-1', 'base_version': 0, 'set': {'note': 'Wash', 'due_at': at()}}))
            ok(ana.post(f'/api/projects/{project}/records', json={'op_id': 'work-op-01', 'kind': 'work', 'id': 'work-00001', 'base_version': 0, 'set': {'started_at': at(), 'ended_at': at(30), 'source': 'timer'}}))
            ok(ana.post(f'/api/projects/{project}/photos', data={'photo_id': 'photo-0001', 'caption': 'Mine'}, files={'file': ('a.jpg', photo_with_place(), 'image/jpeg')}))
            run = service._begin('manual', None)
            assert service._run(run) == 'succeeded'
            ok(ana.post(f'/api/projects/{project}/records', json={'op_id': 'after-backup', 'kind': 'work', 'id': 'work-00002', 'base_version': 0, 'set': {'started_at': at(60), 'ended_at': at(90), 'source': 'timer'}}))
            print(json.dumps({'archive': str(service.FOLDER / run['file_name']), 'project': project, 'part': part, 'records': ok(ana.get(f'/api/projects/{project}/records'))}))
        """).splitlines()[-1])
        rows = self.dump()
        target = self.root / "empty volume"
        for command in (("check-backup", facts["archive"]), ("restore-backup", facts["archive"], "--into", str(target))):
            result = self.python("-m", "app.cli", *command)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("1 progress photos", result.stdout)
        after = self.dump(target / "recipes.db")
        for table in ("project_parts", "project_reminders", "project_photos"):
            self.assertEqual(after[table], rows[table], table)
        self.assertEqual((len(after["project_work"]), len(rows["project_work"])), (1, 2))
        [photo] = after["project_photos"]
        for key in ("sha256", "thumb_sha256"):
            blob = target / "revisions" / "blobs" / photo[key][:2] / photo[key]
            self.assertEqual(hashlib.sha256(blob.read_bytes()).hexdigest(), photo[key])
        self.data, self.db = target, target / "recipes.db"
        # What a phone never got an answer to arrives again, in the restored library, and work from after the backup arrives for the first time there.
        self.start(f"""
            facts = {facts!r}
            ana, owner = sign_in(TestClient(app), 'ana'), sign_in(TestClient(app))
            address = '/api/projects/' + facts['project']
            assert ana.post(address + '/records', json=facts['part']).json()['replayed'] is True
            late = ana.post(address + '/records', json={{'op_id': 'after-backup', 'kind': 'work', 'id': 'work-00002', 'base_version': 0,
                'set': {{'started_at': facts['records']['work'][0]['started_at'], 'ended_at': facts['records']['work'][0]['ended_at'], 'source': 'timer'}}}}).json()
            assert (late['replayed'], late['records']['worked_seconds']) == (False, 3600), late
            assert {{key: late['records'][key] for key in ('parts', 'reminders', 'photos')}} == {{key: facts['records'][key] for key in ('parts', 'reminders', 'photos')}}
            photo = ana.get(address + '/photos/photo-0001/full')
            assert hashlib.sha256(photo.content).hexdigest() == late['records']['photos'][0]['sha256']
            assert owner.get(address + '/photos/photo-0001/full').status_code == 404
        """)

    def test_a_backup_whose_photo_is_missing_is_refused(self):
        self.start("""
            import zipfile
            from app.backups import archive, service
            from record_scenarios import picture
            owner = setup()
            recipe = owner.post('/api/recipes', data={'title': 'Ball'}, files=[('files', ('p.pdf', os.environ['PDF'].encode('latin-1'), 'application/pdf'))]).json()['id']
            project = owner.post('/api/projects', json={'recipe_id': recipe}).json()['id']
            sha = owner.post(f'/api/projects/{project}/photos', data={'photo_id': 'photo-0001'}, files={'file': ('a.jpg', picture('red', 'JPEG'), 'image/jpeg')}).json()['photos'][0]['sha256']
            run = service._begin('manual', None)
            assert service._run(run) == 'succeeded'
            import tempfile
            from pathlib import Path
            made, name = service.FOLDER / run['file_name'], f'files/revisions/blobs/{sha[:2]}/{sha}'
            with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(made) as source:
                copy = Path(folder) / 'copy.zip'
                with zipfile.ZipFile(copy, 'w') as target:
                    for item in source.namelist():
                        data = source.read(item)
                        if item == 'manifest.json':
                            manifest = json.loads(data)
                            manifest['files'] = [entry for entry in manifest['files'] if 'files/' + entry['path'] != name]
                            data = json.dumps(manifest).encode()
                        if item != name:
                            target.writestr(item, data)
                try:
                    archive.read(copy, Path(folder))
                except archive.Invalid as exc:
                    assert exc.code == 'inconsistent', exc
                else:
                    raise AssertionError('a backup without its photo was accepted')
        """)


if __name__ == "__main__":
    unittest.main()
