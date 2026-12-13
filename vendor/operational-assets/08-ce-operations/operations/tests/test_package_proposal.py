"""Contract regression: package/scope proposal kind.

A package proposal is evidence-linked (existing source ids), validated
against the store (dependencies must exist under the proposal's own
project; the proposed package must not already exist), stays separate
from accepted records until a human commits, and commit/reject are
idempotent (replay creates no duplicates).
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


class TestPackageProposal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)
        p = run_cli(["project", "create", "proj-a", "--name", "A"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)
        p = run_cli(["source", "ingest", "--channel", "note",
                     "--originator", "journal",
                     "--project", "proj-a",
                     "--text", "scope: build the counter, 5 segments"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.src = json.loads(run_cli(["source", "list"], self.store).stdout
                              )[0]["source_id"]
        self.pkg_payload = json.dumps({
            "package_id": "counter",
            "name": "Counter build",
            "scope": "Steel counter, 5 segments",
            "inclusions": ["frame", "cladding"],
            "exclusions": ["countertop stone"],
            "dependencies": [],
            "service_only": False})

    def tearDown(self):
        self.tmp.cleanup()

    def _json(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_package_proposal_create_validate(self):
        out = self._json(run_cli(
            ["proposal", "create", "pr-pkg-1", "--kind", "package",
             "--project", "proj-a", "--source", self.src,
             "--payload", self.pkg_payload, "--proposed-by", "kira-agent"],
            self.store))
        self.assertEqual(out["status"], "PROPOSED")
        self.assertEqual(out["proposed_by"], "kira-agent")
        # not accepted: no accepted package record exists
        self.assertFalse((self.store / "packages" / "proj-a" /
                          "counter.json").exists())
        v = self._json(run_cli(["proposal", "validate", "pr-pkg-1"],
                               self.store))
        self.assertTrue(v["valid"], v)
        self.assertEqual(v["status"], "VALIDATED")
        # still not accepted after validation
        self.assertFalse((self.store / "packages" / "proj-a" /
                          "counter.json").exists())

    def test_package_proposal_missing_source_refused(self):
        p = run_cli(
            ["proposal", "create", "pr-pkg-x", "--kind", "package",
             "--project", "proj-a", "--source", "no-such-source",
             "--payload", self.pkg_payload], self.store)
        self.assertNotEqual(p.returncode, 0)
        v = self._json(run_cli(
            ["proposal", "create", "pr-pkg-y", "--kind", "package",
             "--project", "proj-a", "--source", "no-such-source",
             "--payload", self.pkg_payload], self.store)) if False else None
        if v:
            self.assertFalse(v["valid"])

    def test_package_proposal_existing_package_refused(self):
        run_cli(["package", "create", "proj-a", "counter",
                 "--name", "C", "--scope", "s"], self.store)
        p = run_cli(
            ["proposal", "create", "pr-pkg-2", "--kind", "package",
             "--project", "proj-a", "--source", self.src,
             "--payload", self.pkg_payload], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)
        v = self._json(run_cli(["proposal", "validate", "pr-pkg-2"],
                               self.store))
        self.assertFalse(v["valid"])
        self.assertTrue(any("already exists" in e for e in v["errors"]), v)

    def test_package_proposal_cross_project_dependency_refused(self):
        # dependency must exist under the SAME project
        run_cli(["project", "create", "proj-b", "--name", "B"], self.store)
        run_cli(["package", "create", "proj-b", "design",
                 "--name", "D", "--scope", "d"], self.store)
        payload = json.dumps({
            "package_id": "counter", "name": "C", "scope": "s",
            "dependencies": ["design"]})
        p = run_cli(
            ["proposal", "create", "pr-pkg-3", "--kind", "package",
             "--project", "proj-a", "--source", self.src,
             "--payload", payload], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)
        v = self._json(run_cli(["proposal", "validate", "pr-pkg-3"],
                               self.store))
        self.assertFalse(v["valid"])
        self.assertTrue(any("does not exist under project 'proj-a'" in e
                            for e in v["errors"]), v)

    def test_commit_creates_package_and_is_idempotent(self):
        run_cli(
            ["proposal", "create", "pr-pkg-4", "--kind", "package",
             "--project", "proj-a", "--source", self.src,
             "--payload", self.pkg_payload, "--proposed-by", "kira-agent"],
            self.store)
        run_cli(["proposal", "validate", "pr-pkg-4"], self.store)
        out = self._json(run_cli(
            ["proposal", "commit", "pr-pkg-4", "--by", "otto"], self.store))
        self.assertEqual(out["status"], "COMMITTED")
        self.assertEqual(out["committed_by"], "otto")
        pkg = self._json(run_cli(
            ["package", "get", "proj-a", "counter"], self.store))
        self.assertEqual(pkg["status"], "INTENDED")
        self.assertEqual(pkg["inclusions"], ["frame", "cladding"])
        self.assertEqual(pkg["exclusions"], ["countertop stone"])
        # audit recorded with provenance
        audit = (self.store / "audit" / "package" /
                 "proj-a_counter.jsonl").read_text()
        self.assertIn("commit-by:otto", audit)
        self.assertIn("proposal:pr-pkg-4", audit)
        # replay commit refused (no duplicate application)
        p = run_cli(["proposal", "commit", "pr-pkg-4", "--by", "otto"],
                    self.store)
        self.assertNotEqual(p.returncode, 0)

    def test_reject_idempotent_and_cannot_reject_committed(self):
        run_cli(
            ["proposal", "create", "pr-pkg-5", "--kind", "package",
             "--project", "proj-a", "--source", self.src,
             "--payload", self.pkg_payload], self.store)
        out = self._json(run_cli(
            ["proposal", "reject", "pr-pkg-5", "--by", "otto"], self.store))
        self.assertEqual(out["status"], "REJECTED")
        # replay reject: idempotent, still REJECTED, no error
        out2 = self._json(run_cli(
            ["proposal", "reject", "pr-pkg-5", "--by", "otto"], self.store))
        self.assertEqual(out2["status"], "REJECTED")
        # rejected proposal cannot be committed
        p = run_cli(["proposal", "commit", "pr-pkg-5", "--by", "otto"],
                    self.store)
        self.assertNotEqual(p.returncode, 0)

        # a committed proposal can never be flipped to REJECTED
        run_cli(
            ["proposal", "create", "pr-pkg-6", "--kind", "package",
             "--project", "proj-a", "--source", self.src,
             "--payload", self.pkg_payload], self.store)
        run_cli(["proposal", "commit", "pr-pkg-6", "--by", "otto"],
                self.store)
        p = run_cli(["proposal", "reject", "pr-pkg-6", "--by", "otto"],
                    self.store)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(
            self._json(run_cli(["proposal", "get", "pr-pkg-6"],
                               self.store))["status"], "COMMITTED")

    def test_quantity_reject_idempotent(self):
        payload = json.dumps({
            "line_id": "l1", "package_id": "counter",
            "desc": "x", "type": "MATERIAL", "qty": "1", "unit": "m",
            "rate": "2"})
        # quantity proposals need an existing package; commit one first
        run_cli(
            ["proposal", "create", "pr-q0", "--kind", "package",
             "--project", "proj-a", "--source", self.src,
             "--payload", self.pkg_payload], self.store)
        run_cli(["proposal", "commit", "pr-q0", "--by", "otto"], self.store)
        run_cli(
            ["proposal", "create", "pr-q1", "--kind", "quantity",
             "--project", "proj-a", "--source", self.src,
             "--payload", payload], self.store)
        out = self._json(run_cli(
            ["proposal", "reject", "pr-q1", "--by", "otto"], self.store))
        self.assertEqual(out["status"], "REJECTED")
        out2 = self._json(run_cli(
            ["proposal", "reject", "pr-q1", "--by", "otto"], self.store))
        self.assertEqual(out2["status"], "REJECTED")

    def test_proposal_create_replay_no_duplicate(self):
        args = ["proposal", "create", "pr-dup", "--kind", "package",
                "--project", "proj-a", "--source", self.src,
                "--payload", self.pkg_payload]
        run_cli(args, self.store)
        p = run_cli(args, self.store)
        self.assertNotEqual(p.returncode, 0)
        listing = self._json(run_cli(["proposal", "list"], self.store))
        ids = [x["proposal_id"] for x in listing]
        self.assertEqual(ids.count("pr-dup"), 1)


if __name__ == "__main__":
    unittest.main()
