"""Contract-gap regressions: service-only packages, provider evaluations
and defect/handover accessibility via CLI.

Contract world model: 'A package can be service-only: don't require
physical materials for design/PM.' s15: provider evaluation records;
s17: handover/defects. WORKSTATE claims CLI surface exposes these.
"""
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from cuttingedge.gates import package_readiness
from cuttingedge.models import WorkPackage
from cuttingedge.entities import Commitment, Evaluation


class TestServiceOnlyReadiness(unittest.TestCase):
    def test_design_package_ready_without_materials(self):
        """A design/PM package with approved commitments must be ready:
        no materials requirement exists for service-only packages."""
        pkg = WorkPackage("design", "proj", "Design", "design only",
                          "COSTED", service_only=True)
        com = Commitment("c1", "proj", "design", "cad-guy",
                         "technical drawings", Decimal("400.00"), "EUR",
                         "PROPOSED")
        blocked = package_readiness(pkg, [com], [])
        self.assertFalse(blocked.ready)  # commitment unapproved blocks
        com.approved_by = "otto"
        com.approved_at = com.approved_at or __import__(
            "datetime").datetime.now()
        com.status = "APPROVED"
        ready = package_readiness(pkg, [com], [])
        self.assertTrue(ready.ready)  # nothing else blocks a service pkg

    def test_readiness_reports_approved_change_blockers(self):
        pkg = WorkPackage("counter", "proj", "Counter", "s", "COSTED")
        from cuttingedge.entities import ChangeRequest
        ch = ChangeRequest("ch1", "proj", "extra shelf", "APPROVED",
                           approved_price=Decimal("250.00"))
        r = package_readiness(pkg, [], [ch])
        self.assertFalse(r.ready)


class TestCliAccessibility(unittest.TestCase):
    """s15/s17 surface: evaluation add/get and defect/handover evidence
    must be operable through the CLI, not only the Python API."""

    def _cli(self, *args):
        from cuttingedge.cli import main
        import io
        import contextlib
        outs = []
        with tempfile.TemporaryDirectory() as td:
            store = Path(td) / "store"
            def run(cmd):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    main(["--store", str(store)] + cmd)
                outs.append(buf.getvalue())
            run(["project", "create", "proj", "--name", "P"])
            run(list(args))
        return json.loads(outs[-1])

    def test_evaluation_add_via_cli(self):
        out = self._cli("evaluation", "add", "ev1", "--project", "proj",
                        "--provider", "cad-guy", "--package", "design",
                        "--quality", "good", "--rehire", "yes")
        self.assertEqual(out["evaluation_id"], "ev1")
        self.assertEqual(out["quality"], "good")

    def test_defect_and_handover_evidence_via_cli(self):
        out = self._cli("evidence", "add", "hd1", "--project", "proj",
                        "--kind", "CHECK", "--summary", "final walkthrough",
                        "--by", "otto", "--source", "site",
                        "--result", "PASS", "--reviewer", "otto")
        self.assertEqual(out["kind"], "CHECK")
        self.assertEqual(out["check_result"], "PASS")


if __name__ == "__main__":
    unittest.main()
