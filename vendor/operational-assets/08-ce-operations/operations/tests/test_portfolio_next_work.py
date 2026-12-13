"""Contract gap: portfolio next-work — an agent must be able to ask
'what is actionable / what is missing' per project (contract s19: next
available work, dependencies/blockers/decisions/financial unknowns,
source retained). READ-ONLY: command must not mutate anything.

RED first: no `portfolio` command exists.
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


class TestPortfolioNextWork(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)
        run_cli(["project", "create", "proj-a", "--name", "A"], self.store)
        # package stuck before costing: no source-linked lines yet
        run_cli(["package", "create", "proj-a", "pk1",
                 "--name", "P1", "--scope", "s"], self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def test_portfolio_reports_missing_quantities(self):
        p = run_cli(["portfolio", "next-work"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)
        d = json.loads(p.stdout)
        proj = d["projects"]["proj-a"]
        pk = next(x for x in proj["packages"] if x["package_id"] == "pk1")
        self.assertEqual(pk["state"], "INTENDED")
        self.assertIsNotNone(pk["next_action"])
        self.assertTrue(any("DRAWN" in pk["next_action"] or "evidence" in pk["next_action"]
                            for _ in [0]), pk["next_action"])

    def test_portfolio_reports_actionable_once_ready(self):
        run_cli(["quantity", "l1", "pk1", "--desc", "d",
                 "--type", "MATERIAL", "--qty", "1", "--unit", "m",
                 "--rate", "10", "--source", "drawing v1"], self.store)
        for st in ("DRAWN", "QUANTIFIED", "COSTED"):
            run_cli(["package", "transition", "proj-a", "pk1", st], self.store)
        p = run_cli(["portfolio", "next-work"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)
        d = json.loads(p.stdout)
        pk = d["projects"]["proj-a"]["packages"][0]
        # at COSTED with sourced lines the next actionable step is OFFERED
        self.assertEqual(pk["next_action"].endswith("OFFERED"), True)

    def test_portfolio_is_read_only(self):
        before = sorted(str(f) for f in self.store.rglob("*"))
        run_cli(["portfolio", "next-work"], self.store)
        after = sorted(str(f) for f in self.store.rglob("*"))
        self.assertEqual(before, after, "next-work must not mutate the store")


if __name__ == "__main__":
    unittest.main()
