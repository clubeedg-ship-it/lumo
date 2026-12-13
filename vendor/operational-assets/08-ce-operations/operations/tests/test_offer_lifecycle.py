"""Contract gap: offers are versioned and approved — status transitions
DRAFT→SENT→ACCEPTED, and an approved change after the offer invalidates
acceptance (contract s11/s16: client response/approval lifecycle, stale
offers must not be confirmable).

RED first: no `offer send` / `offer accept` / staleness gate exists in CLI.
"""
import json
import subprocess
import tempfile
import unittest
from datetime import datetime
from decimal import Decimal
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


class TestOfferLifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)
        run_cli(["project", "create", "proj-a", "--name", "A"], self.store)
        run_cli(["package", "create", "proj-a", "pk1",
                 "--name", "P1", "--scope", "s"], self.store)
        run_cli(["quantity", "l1", "pk1", "--desc", "d",
                 "--type", "MATERIAL", "--qty", "10", "--unit", "m2",
                 "--rate", "50", "--source", "drawing v2"], self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def _build(self, offer_id="o1"):
        p = run_cli(["offer", "build", offer_id, "--project", "proj-a",
                     "--margin", "0.30"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p

    def test_send_and_accept_transitions(self):
        self._build()
        out = json.loads(run_cli(["offer", "send", "o1"], self.store).stdout)
        self.assertEqual(out["status"], "SENT")
        out = json.loads(run_cli(["offer", "accept", "o1", "--by", "otto"],
                                 self.store).stdout)
        self.assertEqual(out["status"], "ACCEPTED")

    def test_accept_blocked_when_stale(self):
        self._build()
        run_cli(["offer", "send", "o1"], self.store)
        # approved change AFTER the offer was built -> offer stale
        run_cli(["change", "create", "ch1", "--project", "proj-a",
                 "--desc", "extra shelf", "--status", "APPROVED",
                 "--price", "250"], self.store)
        p = run_cli(["offer", "accept", "o1", "--by", "otto"], self.store)
        self.assertNotEqual(p.returncode, 0,
                            "stale offer must not be confirmable")
        self.assertIn("stale", p.stderr.lower())
        # offer stays SENT, not accepted
        out = json.loads(run_cli(["offer", "get", "o1"], self.store).stdout)
        self.assertEqual(out["status"], "SENT")

    def test_accept_fresh_offer_ok_after_rejected_change(self):
        self._build()
        run_cli(["offer", "send", "o1"], self.store)
        run_cli(["change", "create", "ch2", "--project", "proj-a",
                 "--desc", "gold trim", "--status", "REJECTED"], self.store)
        p = run_cli(["offer", "accept", "o1", "--by", "otto"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
