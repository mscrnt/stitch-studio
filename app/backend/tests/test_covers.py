"""ST-195: a changed cover never leaves the old picture under the current version (cover_scenarios.py, in a fresh process
with disposable storage)."""
import unittest

from test_projects import BACKEND, StorageCase


class CoverTests(StorageCase):
    def test_cover_scenarios(self):
        result = self.python(str(BACKEND / "tests" / "cover_scenarios.py"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Ran 0 tests", result.stderr)


if __name__ == "__main__":
    unittest.main()
