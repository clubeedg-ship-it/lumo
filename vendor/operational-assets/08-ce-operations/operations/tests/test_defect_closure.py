"""Contract regressions: defect closure and change-apply evidence.

1. Defect closure: storing a ChangeRequest for a FAIL check and then
   closing the package is not defect closure. A package with an open
   defect cannot reach CLOSED unless a later PASS check names the defect
   or an applied change with applied-scope evidence closes it.
2. Change apply: `change apply` without applied-scope evidence is refused;
   unblocking readiness requires evidence the scope was actually applied.
"""
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from cuttingedge.gates import enforce_stage_gate, GateViolation
from cuttingedge.models import WorkPackage
from cuttingedge.entities import Evidence, ChangeRequest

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


class TestDefectClosureUnit(unittest.TestCase):
    def _pkg(self):
        return WorkPackage("counter", "proj", "C", "s", "INSPECTED")

    def test_open_fail_blocks_closed(self):
        fail = Evidence("e1", "proj", "CHECK", "scratch on frame", "otto",
                        "site", check_result="FAIL", reviewer="otto")
        with self.assertRaises(GateViolation):
            enforce_stage_gate(self._pkg(), "CLOSED", [fail], changes=[])

    def test_change_request_alone_does_not_close_defect(self):
        fail = Evidence("e1", "proj", "CHECK", "scratch on frame", "otto",
                        "site", check_result="FAIL", reviewer="otto")
        logged = ChangeRequest("ch1", "proj", "scratch on frame", "PROPOSED")
        with self.assertRaises(GateViolation):
            enforce_stage_gate(self._pkg(), "CLOSED", [fail],
                               changes=[logged])

    def test_later_pass_naming_defect_closes(self):
        fail = Evidence("e1", "proj", "CHECK", "scratch on frame", "otto",
                        "site", check_result="FAIL", reviewer="otto")
        fail.created_at = datetime(2026, 9, 15, 10, 0)
        repass = Evidence("e2", "proj", "CHECK",
                          "rework of scratch on frame verified", "otto",
                          "site", check_result="PASS", reviewer="otto")
        repass.created_at = datetime(2026, 9, 15, 12, 0)
        enforce_stage_gate(self._pkg(), "CLOSED", [fail, repass], changes=[])

    def test_applied_change_with_evidence_closes(self):
        fail = Evidence("e1", "proj", "CHECK", "scratch on frame", "otto",
                        "site", check_result="FAIL", reviewer="otto")
        ch = ChangeRequest("ch1", "proj", "scratch on frame rework",
                           "APPROVED", approved_price=Decimal("50"))
        ch.applied_at = datetime(2026, 9, 15, 12, 0)
        ch.applied_evidence = "panel refinished, photo ev-9"
        enforce_stage_gate(self._pkg(), "CLOSED", [fail], changes=[ch])

    def test_applied_change_without_evidence_does_not_close(self):
        fail = Evidence("e1", "proj", "CHECK", "scratch on frame", "otto",
                        "site", check_result="FAIL", reviewer="otto")
        ch = ChangeRequest("ch1", "proj", "scratch on frame rework",
                           "APPROVED", approved_price=Decimal("50"))
        ch.applied_at = datetime(2026, 9, 15, 12, 0)
        with self.assertRaises(GateViolation):
            enforce_stage_gate(self._pkg(), "CLOSED", [fail], changes=[ch])


class TestChangeApplyEvidenceCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)
        p = run_cli(["project", "create", "proj-a", "--name", "A"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)

    def tearDown(self):
        self.tmp.cleanup()

    def _json(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_apply_without_evidence_refused(self):
        self._json(run_cli(
            ["change", "create", "ch1", "--project", "proj-a",
             "--desc", "extra shelf", "--status", "APPROVED",
             "--price", "250"], self.store))
        p = run_cli(["change", "apply", "ch1"], self.store)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("applied-evidence", p.stderr)

    def test_apply_with_evidence_records_it(self):
        self._json(run_cli(
            ["evidence", "add", "ev-offer-v2-rebuilt", "--project", "proj-a",
             "--kind", "DOCUMENT", "--summary", "offer v2 rebuilt after rework",
             "--by", "otto", "--source", "workshop"], self.store))
        self._json(run_cli(
            ["change", "create", "ch1", "--project", "proj-a",
             "--desc", "extra shelf", "--status", "APPROVED",
             "--price", "250"], self.store))
        out = self._json(run_cli(
            ["change", "apply", "ch1", "--applied-evidence",
             "ev-offer-v2-rebuilt"], self.store))
        self.assertEqual(out["applied_evidence"], "ev-offer-v2-rebuilt")


if __name__ == "__main__":
    unittest.main()
