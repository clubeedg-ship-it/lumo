"""Contract data-integrity gaps (RED first):

- quote create must reference an existing provider, project and package,
  and they must be mutually consistent (no cross-project costs).
- commitment create must reference existing provider/project/package.
- quantity set must refuse to silently overwrite an existing line id
  (duplicate / idempotency guard), update must be explicit.
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path("/home/diorno/cuttingedge/operations")


def run_cli(args, store):
    import os
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(REPO)}
    env.update({k: v for k, v in os.environ.items()
                if k.startswith(("LC_", "LANG"))})
    return subprocess.run(
        [str(REPO / ".venv/bin/python"), "-m", "cuttingedge.cli"] + args
        + ["--store", str(store)],
        capture_output=True, text=True, env=env, cwd=str(REPO))


class TestReferentialIntegrity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)
        run_cli(["project", "create", "proj-a", "--name", "A"], self.store)
        run_cli(["package", "create", "proj-a", "pk1",
                 "--name", "P1", "--scope", "s"], self.store)
        run_cli(["provider", "create", "prov-1", "--name", "Prov"],
                self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def test_quote_rejects_unknown_provider(self):
        p = run_cli(["quote", "q1", "--provider", "ghost",
                     "--project", "proj-a", "--package", "pk1",
                     "--desc", "d", "--price", "100"], self.store)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("ghost", p.stderr)

    def test_quote_rejects_unknown_project(self):
        p = run_cli(["quote", "q1", "--provider", "prov-1",
                     "--project", "nope", "--package", "pk1",
                     "--desc", "d", "--price", "100"], self.store)
        self.assertNotEqual(p.returncode, 0)

    def test_quote_rejects_unknown_package(self):
        p = run_cli(["quote", "q1", "--provider", "prov-1",
                     "--project", "proj-a", "--package", "ghost",
                     "--desc", "d", "--price", "100"], self.store)
        self.assertNotEqual(p.returncode, 0)

    def test_quote_rejects_package_of_other_project(self):
        run_cli(["project", "create", "proj-b", "--name", "B"], self.store)
        run_cli(["package", "create", "proj-b", "other-pkg",
                 "--name", "O", "--scope", "s"], self.store)
        p = run_cli(["quote", "q1", "--provider", "prov-1",
                     "--project", "proj-a", "--package", "other-pkg",
                     "--desc", "d", "--price", "100"], self.store)
        self.assertNotEqual(p.returncode, 0,
                            "cross-project package ref must be rejected")

    def test_commitment_rejects_unknown_refs(self):
        for refs in (["--provider", "ghost", "--project", "proj-a",
                      "--package", "pk1"],
                     ["--provider", "prov-1", "--project", "nope",
                      "--package", "pk1"],
                     ["--provider", "prov-1", "--project", "proj-a",
                      "--package", "ghost"]):
            p = run_cli(["commitment", "create", "c-x", "--desc", "d",
                         "--amount", "10"] + refs, self.store)
            self.assertNotEqual(p.returncode, 0, refs)
            # nothing partial written
            self.assertFalse((self.store / "commitments" / "c-x.json").exists())

    def test_quantity_overwrite_requires_explicit_flag(self):
        ok = run_cli(["quantity", "l1", "pk1", "--desc", "d",
                      "--type", "MATERIAL", "--qty", "1", "--unit", "m",
                      "--rate", "10", "--source", "s"], self.store)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        dup = run_cli(["quantity", "l1", "pk1", "--desc", "d2",
                       "--type", "MATERIAL", "--qty", "2", "--unit", "m",
                       "--rate", "20", "--source", "s2"], self.store)
        self.assertNotEqual(dup.returncode, 0,
                            "silent overwrite must be refused")
        # same id under another package is a separate file: fine
        run_cli(["package", "create", "proj-a", "pk2",
                 "--name", "P2", "--scope", "s"], self.store)
        other = run_cli(["quantity", "l1", "pk2", "--desc", "d",
                         "--type", "MATERIAL", "--qty", "1", "--unit", "m",
                         "--rate", "10", "--source", "s"], self.store)
        self.assertEqual(other.returncode, 0, other.stderr)


if __name__ == "__main__":
    unittest.main()
