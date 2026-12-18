"""Backups and restoring them, in fresh processes: the library, the command on the server, and the restored app."""
import hashlib
import json
import subprocess
import unittest
from pathlib import Path

from test_projects import BACKEND, StorageCase

LIBRARY = """
    import backup_scenarios, pyotp, time
    from app.backups import service
    from app.core.database import database
    backup_scenarios.Backups.setUpClass()
    case, made = backup_scenarios.Backups.case, backup_scenarios.Backups.made
    secret = case.ben.get('/api/auth/2fa/setup').json()['secret']
    assert case.ben.post('/api/auth/2fa/verify', json={'code': pyotp.TOTP(secret).now()}).status_code == 200
    temporary = case.ok(case.admin.post('/api/admin/users', json={'username': 'new'}))['temporary_password']
    run = service._begin('manual', None)
    assert service._run(run) == 'succeeded'
    print(json.dumps({**made, 'archive': str(service.FOLDER / run['file_name']), 'ana': case.ana.cookies['knitting_session'],
                      'secret': secret, 'temporary': temporary, 'project_facts': case.read(made['project']),
                      'lot_facts': case.ok(case.ana.get(f"/api/inventory/{made['lot']}"))}))
"""


class BackupTests(StorageCase):
    def test_backup_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "backup_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)

    def hashes(self, root):
        return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(root.rglob("*")) if path.is_file()}

    def command(self, *arguments):
        return self.python("-m", "app.cli", *map(str, arguments))

    def test_a_restored_library_goes_on_where_the_old_one_was(self):
        facts = json.loads(self.start(LIBRARY).splitlines()[-1])
        before, rows = self.hashes(self.data), self.dump()
        target = self.root / "new volume"
        checked = self.command("check-backup", facts["archive"])
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertFalse(target.exists())
        result = self.command("restore-backup", facts["archive"], "--into", target)
        self.assertEqual(result.returncode, 0, result.stderr)
        for secret in ("a-disposable-password", facts["temporary"], facts["secret"]):
            self.assertNotIn(secret, result.stdout + result.stderr)
        self.assertEqual(self.hashes(self.data), before)   # the old installation is the way back

        # The same files with the same content, and every record except what a backup leaves out.
        files = {name: value for name, value in before.items() if name.split("/")[0] in ("recipes", "revisions", "yarns", "stock", "branding")}
        restored = self.hashes(target)
        self.assertEqual({name: value for name, value in restored.items() if name != "recipes.db"}, files)
        self.assertGreater(len(files), 12)
        # The documented command, without --into: into the data folder of the app itself, a new volume. Nothing that the
        # command loads may make a folder there before the files of the backup arrive.
        volume = self.root / "empty volume"
        volume.mkdir()
        alone = self.python("-c", "import os, sys; os.environ['KNITTING_DATA_DIR'] = sys.argv[1]; from app import cli; sys.exit(cli.main(['restore-backup', sys.argv[2]]))",
                            str(volume), facts["archive"])
        self.assertEqual(alone.returncode, 0, alone.stdout + alone.stderr)
        self.assertEqual({name: value for name, value in self.hashes(volume).items() if name != "recipes.db"}, files)
        after = self.dump(target / "recipes.db")
        self.assertEqual(after.keys(), rows.keys())
        for table in rows.keys() - {"sessions", "product_drafts", "backup_runs", "app_settings", "users", "user_action_log"}:
            self.assertEqual(after[table], rows[table], table)
        self.assertEqual((after["sessions"], after["product_drafts"], after["backup_runs"]), ([], [], []))
        old, new = ({row["key"]: row["value"] for row in content["app_settings"]} for content in (rows, after))
        self.assertEqual({key: value for key, value in old.items() if new.get(key) != value}.keys(), {"mail_password", "ai_api_key", "library_id"})
        self.assertTrue(len(new["library_id"]) == 32 and "mail_password" not in new and "ai_api_key" not in new)
        for old, new in zip(rows["users"], after["users"], strict=True):
            self.assertEqual({**old, "temporary_until": None}, {**new, "temporary_until": None})
        self.assertEqual(after["user_action_log"][:-1], rows["user_action_log"])
        self.assertEqual(after["user_action_log"][-1]["action"], "backup_restored")

        self.data, self.db = target, target / "recipes.db"
        script = f"""
            import pyotp
            facts = json.loads({json.dumps(json.dumps(facts))})
            old = TestClient(app, cookies={{'knitting_session': facts['ana']}})
            assert old.get('/api/auth/me').status_code == 401
            answer = TestClient(app).post('/api/auth/login', json={{'username': 'new', 'password': facts['temporary']}})
            assert (answer.status_code, answer.json()['detail']['code']) == (403, 'temporary_password_expired'), answer.text
            ben = TestClient(app)
            challenge = ben.post('/api/auth/login', json={{'username': 'ben', 'password': PASSWORD}}).json()
            assert 'user' not in challenge and challenge['needs_2fa'], challenge
            answer = ben.post('/api/auth/2fa/challenge', json={{'challenge_token': challenge['challenge_token'], 'code': pyotp.TOTP(facts['secret']).now()}})
            assert answer.status_code == 200, answer.text
            ana = sign_in(TestClient(app), 'ana')
            assert ana.get('/api/projects/' + facts['project']).json() == facts['project_facts']
            assert ana.get('/api/inventory/' + facts['lot']).json() == facts['lot_facts']
            again = ana.post('/api/inventory', json=facts['operation'])   # somebody's phone sends it once more
            assert (again.status_code, again.json()['id']) == (200, facts['lot']), again.text
            assert ana.get('/api/inventory/' + facts['lot']).json()['on_hand'] == facts['lot_facts']['on_hand']
            assert ana.get(f"/api/recipes/{{facts['pdf']}}/pdf").status_code == 200
            assert ana.get(f"/api/yarns/{{facts['yarn']}}/image").status_code == 200
            admin = sign_in(TestClient(app), 'admin')
            seen = admin.get('/api/admin/backups').json()
            assert (seen['runs'], seen['schedule']) == ([], 'off')
        """
        self.start(script)
        self.start("assert sign_in(TestClient(app), 'ana').get('/api/auth/me').status_code == 200")   # and after a restart
        self.assertEqual({name: value for name, value in self.hashes(target).items() if name in files}, files)

    def test_a_browser_of_another_library_is_told_before_anything_happens(self):
        """However often the same backup is restored and whatever the clock says, and also on the way back to the old installation."""
        old = json.loads(self.start("""
            from app.backups import service
            import backup_scenarios
            backup_scenarios.Backups.setUpClass()
            case = backup_scenarios.Backups.case
            project = case.project(case.pattern())['id']
            url = f'/api/projects/{project}'
            case.ok(case.count(project, 'row', 5, event_id='in-the-backup-1'))
            case.ok(case.ana.put(url + '/notes', json={'base_revision': 0, 'body': 'in the backup'}))
            case.ok(case.ana.put(url + '/position', json={'base_revision': 0, 'section': 'in the backup'}))
            state = case.read(project)
            run = service._begin('manual', None)
            assert service._run(run) == 'succeeded'
            for number in range(20):   # what this browser saw afterwards
                case.ok(case.count(project, event_id=f'after-the-backup-{number}'))
                case.ok(case.ana.put(url + '/notes', json={'base_revision': number + 1, 'body': f'later {number}'}))
                case.ok(case.ana.put(url + '/position', json={'base_revision': number + 1, 'section': f'later {number}'}))
            ahead = case.read(project)
            assert ahead['counters']['revision'] == ahead['notes']['revision'] == ahead['position']['revision'] == 21
            print(json.dumps({'archive': str(service.FOLDER / run['file_name']), 'url': url, 'state': state, 'library': case.ana.get('/api/auth/me').json()['library']}))
        """).splitlines()[-1])
        seen = [old["library"]]
        for clock in (2_000_000_000, 2_000_000_000, 1_000_000_000):   # stopped, then back by thirty years
            target = self.root / f"restored {len(seen)}"
            result = self.python("-c", f"""
import sys, time
time.time = lambda: {clock}.0
from app import cli
sys.exit(cli.main(['restore-backup', {old['archive']!r}, '--into', {str(target)!r}]))""")
            self.assertEqual(result.returncode, 0, result.stderr)
            first, self.data, self.db = self.data, target, target / "recipes.db"
            before = self.dump(tables=["project_sessions", "project_counters", "project_counter_events", "project_notes", "project_positions"])
            seen.append(json.loads(self.start(f"""
                old, seen = json.loads({json.dumps(json.dumps(old))}), {seen!r}
                url, ana = old['url'], sign_in(TestClient(app), 'ana')
                here = ana.get('/api/auth/me').json()['library']
                assert here not in seen and len(here) == 32
                assert ana.get(url).json() == old['state']   # with the numbers of the backup, far below those that the browser saw
                for library in seen:
                    told = {{'X-Stitch-Library': library}}
                    for answer in (ana.get(url, headers=told), ana.get('/api/projects', headers=told),
                                   ana.put(url, json={{'version': 1, 'name': 'x'}}, headers=told),
                                   ana.put(url + '/notes', json={{'base_revision': 1, 'body': 'x'}}, headers=told),   # the same number, another text
                                   ana.put(url + '/position', json={{'base_revision': 1, 'section': 'x'}}, headers=told),
                                   ana.post(url + '/counter-events', json={{'event_id': 'not-sent-1', 'kind': 'delta', 'counter': 'row', 'delta': 1}}, headers=told)):
                        assert (answer.status_code, answer.json()['detail']['code']) == (409, 'library_restored'), answer.text
                assert TestClient(app, cookies={{'knitting_session': 'x'}}).get(url, headers={{'X-Stitch-Library': here}}).status_code == 401   # knowing the name opens nothing
                print(json.dumps(here))
            """).splitlines()[-1]))
            self.assertEqual(self.dump(tables=list(before)), before)
            self.start(f"""
                old = json.loads({json.dumps(json.dumps(old))})
                url, ana = old['url'], sign_in(TestClient(app), 'ana')
                ana.headers['X-Stitch-Library'] = {seen[-1]!r}
                def send(**change):
                    return ana.post(url + '/counter-events', json=change)
                new = {{'event_id': 'not-sent-1', 'kind': 'delta', 'counter': 'row', 'delta': 1}}
                for change, replayed, value in (({{**new, 'event_id': 'in-the-backup-1', 'delta': 5}}, True, 5), (new, False, 6), (new, True, 6)):
                    answer = send(**change).json()
                    assert (answer['replayed'], next(item['value'] for item in answer['counters']['items'] if item['key'] == 'row')) == (replayed, value), answer
                gone = send(event_id='not-sent-2', kind='undo', target_event_id='after-the-backup-3')
                assert (gone.status_code, gone.json()['detail']['code']) == (409, 'not_undoable'), gone.text
                assert send(event_id='not-sent-3', kind='undo', target_event_id='not-sent-1').status_code == 200
                assert send(event_id='not-sent-4', kind='redo', target_event_id='not-sent-1').status_code == 200
                for part, key in (('notes', 'body'), ('position', 'section')):
                    answer = ana.put(f'{{url}}/{{part}}', json={{'base_revision': None, key: 'written offline'}})
                    assert (answer.status_code, answer.json()['detail']['current'][key]) == (409, 'in the backup'), answer.text
            """)
            self.data, self.db = first, first / "recipes.db"
        self.assertEqual(len(set(seen)), 4)
        self.start(f"""
            ana = sign_in(TestClient(app), 'ana')
            assert ana.get({old['url']!r}, headers={{'X-Stitch-Library': {seen[-1]!r}}}).status_code == 409
            assert ana.get({old['url']!r}, headers={{'X-Stitch-Library': {old['library']!r}}}).json()['counters']['revision'] == 21
        """)

    def test_a_stopped_server_or_restore_is_never_taken_for_a_finished_one(self):
        self.start("""
            from app.backups import capture, service
            setup()
            assert service._run(service._begin('manual', None)) == 'succeeded'
            assert service.configure({'schedule': 'daily'}, {'id': 'x', 'username': 'x'})['schedule'] == 'daily'
            assert service.configure({'schedule': 'off', 'keep_days': 12}, {'id': 'x', 'username': 'x'})['schedule'] == 'off'
        """)
        [good] = (self.data / "backups" / "full").glob("*.zip")
        content = good.read_bytes()
        for step in ("_first_pass", "_second_pass", "_clean", "sync_folder"):
            result = self.python("-c", f"""
import os
from app.main import app
from app.backups import capture, service
capture.{step} = lambda *_: os._exit(9)
service._run(service._begin('manual', None))""")
            self.assertEqual(result.returncode, 9, result.stderr)
            self.assertEqual(self.dump()["backup_runs"][-1]["status"], "running")
            self.start("""
                from app.backups import service
                seen = service.overview({})
                assert [(run['status'], run['problem']) for run in seen['runs']][0] == ('failed', 'interrupted'), seen
                assert (seen['running'], seen['schedule'], seen['keep_days'], seen['last_success']['available']) == (False, 'off', 12, True)
            """)
            self.assertEqual([path.name for path in (self.data / "backups" / "full").iterdir()], [good.name], step)
        self.assertEqual(good.read_bytes(), content)

        target = self.root / "new"
        result = self.python("-c", f"""
import os
from pathlib import Path
from app.backups import restore
real = Path.rename
def stop(source, destination):
    real(source, destination)
    if source.name == 'recipes.db':   # even with the database in place
        os._exit(9)
Path.rename = stop
restore.restore(Path({str(good)!r}), Path({str(target)!r}))""")
        self.assertEqual(result.returncode, 9, result.stderr)
        result = self.command("restore-backup", good, "--into", target)
        self.assertEqual(result.returncode, 1)
        self.assertIn("not empty", result.stderr)
        self.data = target
        result = self.python("-c", "import app.main")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("did not finish", result.stderr)

    def test_the_commands_say_what_is_wrong(self):
        self.start("setup()")
        bad = self.root / "bad.zip"
        bad.write_bytes(b"no archive")
        for arguments, text in ((("check-backup", bad), "not a complete backup file"), (("restore-backup", bad, "--into", self.root / "x"), "Nothing was restored"),
                                (("restore-backup", self.root / "none.zip", "--into", self.root / "x"), "no backup file"), (("restore-backup", bad), "not empty"),
                                (("restore-backup", bad, "--into", self.root / "x" / "y"), "cannot be used")):
            result = self.command(*arguments)
            self.assertEqual(result.returncode, 1, arguments)
            self.assertIn(text, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
        self.assertFalse((self.root / "x").exists())
        result = self.python("-c", "import sys; from app import cli; from app.backups import restore; print([name for name in sys.modules if name in ('fastapi', 'app.main', 'app.core.foundation')])")
        self.assertEqual(result.stdout.strip(), "[]", result.stderr)   # it works without the app, and never starts it


if __name__ == "__main__":
    unittest.main()
