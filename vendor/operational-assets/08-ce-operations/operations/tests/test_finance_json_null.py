"""Contract regression: JSON finance output must encode unknown as JSON
null, never the string "None" (live output reported string None).
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path("/home/diorno/cuttingedge/operations")


def run_cli(args, store):
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(REPO)}
    env.update({k: v for k, v in os.environ.items()
                if k.startswith(("LC_", "LANG"))})
    return subprocess.run(
        [str(REPO / ".venv/bin/python"), "-m", "cuttingedge.cli"] + args
        + ["--store", str(store)],
        capture_output=True, text=True, env=env, cwd=str(REPO))


class TestFinanceJsonNull(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)
        p = run_cli(["project", "create", "proj-a", "--name", "A"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)

    def tearDown(self):
        self.tmp.cleanup()

    def test_project_finance_unknown_profit_is_null(self):
        p = run_cli(["finance", "project", "proj-a"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)
        raw = p.stdout
        self.assertNotIn('"None"', raw)
        self.assertNotIn('None', raw.replace('"None"', ""))
        fin = json.loads(raw)
        self.assertIsNone(fin["profit"])
        self.assertTrue(fin["partial"])

    def test_portfolio_with_entry_unknown_profit_is_null(self):
        p = run_cli(["entry", "add", "en-1", "--project", "proj-a",
                     "--direction", "INCURRED", "--amount", "10",
                     "--desc", "x", "--incomplete"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)
        p = run_cli(["finance", "portfolio"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn('"None"', p.stdout)
        fin = json.loads(p.stdout)["proj-a"]
        self.assertIsNone(fin["profit"])

    def test_next_work_finance_unknown_is_null(self):
        p = run_cli(["portfolio", "next-work"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn('"None"', p.stdout)
        self.assertNotIn('": None"', p.stdout)  # real nulls, not python repr


if __name__ == "__main__":
    unittest.main()
