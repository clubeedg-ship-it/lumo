"""Contract gap: agent workflow — inspect (source) -> propose (evidence-
linked, NOT accepted) -> validate (gates run) -> commit (accepted record
with audit). Proposals are stored separately from accepted records and
never mutate business state until validated and committed by an
accountable actor (contract: 'proposals vs accepted records separate',
'candidate project ids never imply accepted routing').

RED first: no `proposal` command exists.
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


class TestProposalWorkflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)
        run_cli(["project", "create", "proj-a", "--name", "A"], self.store)
        run_cli(["package", "create", "proj-a", "pk1",
                 "--name", "P1", "--scope", "s"], self.store)
        # a real captured source for the proposal to link to
        run_cli(["source", "ingest", "--channel", "whatsapp",
                 "--originator", "keith", "--project", "proj-a",
                 "--text", "oak is 12mm thick per keith"], self.store)
        self.src = json.loads(run_cli(
            ["source", "list"], self.store).stdout)[0]["source_id"]

    def tearDown(self):
        self.tmp.cleanup()

    def _propose(self):
        return run_cli(
            ["proposal", "create", "pr-1", "--kind", "quantity",
             "--project", "proj-a", "--source", self.src,
             "--payload", json.dumps({
                 "line_id": "l1", "package_id": "pk1",
                 "desc": "oak 12mm", "type": "MATERIAL",
                 "qty": "1", "unit": "m2", "rate": "50"})], self.store)

    def test_propose_is_not_accepted(self):
        p = self._propose()
        self.assertEqual(p.returncode, 0, p.stderr)
        d = json.loads(p.stdout)
        self.assertEqual(d["status"], "PROPOSED")
        self.assertEqual(d["source_ids"], [self.src])
        # proposal directory is separate from accepted records
        self.assertTrue((self.store / "proposals" / "pr-1.json").exists())
        # the proposed quantity has NOT entered the accepted store
        self.assertFalse((self.store / "cost_lines" / "pk1" / "l1.json").exists())

    def test_proposal_requires_source_link(self):
        p = run_cli(
            ["proposal", "create", "pr-2", "--kind", "quantity",
             "--project", "proj-a",
             "--payload", json.dumps({"line_id": "l1",
                                      "package_id": "pk1"})], self.store)
        self.assertNotEqual(p.returncode, 0,
                            "a proposal without source evidence is invalid")

    def test_validate_and_commit_applies_and_audits(self):
        self._propose()
        vp = run_cli(["proposal", "validate", "pr-1"], self.store)
        self.assertEqual(vp.returncode, 0, vp.stderr)
        v = json.loads(vp.stdout)
        self.assertTrue(v["valid"], v)
        c = run_cli(["proposal", "commit", "pr-1", "--by", "otto"],
                    self.store)
        self.assertEqual(c.returncode, 0, c.stderr)
        # accepted record now exists in the store
        self.assertTrue(
            (self.store / "cost_lines" / "pk1" / "l1.json").exists())
        # audit trail records the commit actor
        a = json.loads(run_cli(["audit", "cost_line", "pk1/l1"],
                               self.store).stdout)
        self.assertTrue(any("otto" in e["actor"] for e in a), a)
        # proposal is marked committed
        d = json.loads(run_cli(["proposal", "get", "pr-1"], self.store).stdout)
        self.assertEqual(d["status"], "COMMITTED")

    def test_commit_invalid_proposal_refused(self):
        self._propose()
        # remove the linked source to make validation fail
        from cuttingedge.store import delete_entity
        delete_entity("source", self.src, self.store)
        p = run_cli(["proposal", "commit", "pr-1", "--by", "otto"],
                    self.store)
        self.assertNotEqual(p.returncode, 0,
                            "commit without valid evidence must refuse")
        self.assertFalse(
            (self.store / "cost_lines" / "pk1" / "l1.json").exists())


if __name__ == "__main__":
    unittest.main()
