"""Contract-gap regression: stage gates must enforce evidence, not just
walk the enum.

Contract world model: 'Model branching and iteration safely, not
forward-only ceremonial enum changes; rejected/stale prerequisites block
action and evidence remains auditable' and s14: photo presence alone is
not proof of passing inspection — the recorded CHECK result and reviewer
are required evidence.
"""
import unittest
from decimal import Decimal

from cuttingedge.models import WorkPackage
from cuttingedge.entities import Evidence
from cuttingedge.gates import enforce_stage_gate, GateViolation


class TestStageGateEvidence(unittest.TestCase):
    def _pkg(self, status="QUANTIFIED"):
        return WorkPackage("counter", "proj", "Counter", "s", status)

    def test_quantified_requires_source_linked_lines(self):
        # no cost lines with source -> cannot claim QUANTIFIED->COSTED
        with self.assertRaises(GateViolation):
            enforce_stage_gate(self._pkg("QUANTIFIED"), "COSTED", [])

    def test_unsourced_line_does_not_satisfy_quantified(self):
        from cuttingedge.models import CostLine
        line = CostLine("m1", "counter", "oak", "MATERIAL",
                        quantity=Decimal("2"), rate=Decimal("10.00"),
                        source="")  # no source link
        with self.assertRaises(GateViolation):
            enforce_stage_gate(self._pkg("QUANTIFIED"), "COSTED", [line])

    def test_sourced_line_passes(self):
        from cuttingedge.models import CostLine
        line = CostLine("m1", "counter", "oak", "MATERIAL",
                        quantity=Decimal("2"), rate=Decimal("10.00"),
                        source="drawing v2")
        enforce_stage_gate(self._pkg("QUANTIFIED"), "COSTED", [line])

    def test_inspected_requires_passing_check(self):
        fail = Evidence("e1", "proj", "CHECK", "align", "otto", "site",
                        check_result="FAIL", reviewer="otto")
        with self.assertRaises(GateViolation):
            enforce_stage_gate(self._pkg("IN_PROGRESS"), "INSPECTED", [fail])

    def test_inspected_requires_reviewer_pass(self):
        ok = Evidence("e1", "proj", "CHECK", "align", "otto", "site",
                      check_result="PASS", reviewer="otto")
        enforce_stage_gate(self._pkg("IN_PROGRESS"), "INSPECTED", [ok])
        # photo alone is not inspection
        photo = Evidence("e2", "proj", "PHOTO", "looks fine", "keith", "cam")
        with self.assertRaises(GateViolation):
            enforce_stage_gate(self._pkg("IN_PROGRESS"), "INSPECTED", [photo])

    def test_skip_forward_still_blocked(self):
        with self.assertRaises(GateViolation):
            enforce_stage_gate(self._pkg("INTENDED"), "COSTED", [])

    def test_backward_iteration_allowed(self):
        enforce_stage_gate(self._pkg("COSTED"), "DRAWN", [])


if __name__ == "__main__":
    unittest.main()
