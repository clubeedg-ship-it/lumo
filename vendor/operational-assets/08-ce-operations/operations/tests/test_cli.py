"""Tests for the CLI."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path("/home/diorno/cuttingedge/operations")


def run_cli(args, store):
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(REPO)}
    import os
    env.update({k: v for k, v in os.environ.items()
                if k.startswith(("LC_", "LANG"))})
    return subprocess.run(
        [str(REPO / ".venv/bin/python"), "-m", "cuttingedge.cli"] + args
        + ["--store", str(store)],
        capture_output=True, text=True, env=env, cwd=str(REPO))


class TestCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _json(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_project_lifecycle(self):
        out = self._json(run_cli(["project", "create", "test-project",
                                  "--name", "Test Project"], self.store))
        self.assertEqual(out["slug"], "test-project")
        out = self._json(run_cli(["project", "get", "test-project"], self.store))
        self.assertEqual(out["name"], "Test Project")

    def test_full_scenario(self):
        proc = run_cli(["scenario"], self.store)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        for key in ("project", "packages", "offer_total", "commitments",
                    "financials", "readiness_ok_after_approval"):
            self.assertIn(key, out)
        # priced basis 1950 (materials 500 + install 600 + internal 800
        # + contingency 50), paid design excluded; internal recovered:
        # 1950 / 0.7 = 2785.71
        self.assertEqual(out["offer_total"], "2785.71")

    def test_negative_rejected_nonexistent(self):
        proc = run_cli(["project", "get", "does-not-exist"], self.store)
        self.assertNotEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
