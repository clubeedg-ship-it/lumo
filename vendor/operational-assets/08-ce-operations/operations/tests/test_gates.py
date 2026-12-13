"""Tests for gates: package state machine, readiness, offer building,
financial rollups."""
import unittest
from decimal import Decimal
from datetime import datetime

from cuttingedge.models import WorkPackage, CostLine, Project
from cuttingedge.entities import (
    Commitment, Evidence, ChangeRequest, FinancialEntry, OfferLine,
    ClientOffer,
)
from cuttingedge.gates import (
    can_transition, transition, ReadinessCheck, assess_readiness,
    build_client_offer,
)
from cuttingedge.finance import (
    project_financials, portfolio_rollup,
)


class TestStateMachine(unittest.TestCase):
    def test_forward_transitions(self):
        self.assertTrue(can_transition("INTENDED", "DRAWN"))
        self.assertTrue(can_transition("COSTED", "OFFERED"))
        self.assertTrue(can_transition("IN_PROGRESS", "INSPECTED"))

    def test_backward_iteration_allowed(self):
        # redesign after costing: branching/iteration, not forward-only
        self.assertTrue(can_transition("COSTED", "DRAWN"))

    def test_skip_blocked(self):
        self.assertFalse(can_transition("INTENDED", "COSTED"))
        self.assertFalse(can_transition("OFFERED", "IN_PROGRESS"))

    def test_unknown_state_rejected(self):
        with self.assertRaises(ValueError):
            can_transition("NONSENSE", "DRAWN")

    def test_transition_applies(self):
        p = WorkPackage("pkg1", "proj", "n", "s", "INTENDED")
        transition(p, "DRAWN")
        self.assertEqual(p.status, "DRAWN")


class TestReadiness(unittest.TestCase):
    def test_unapproved_commitment_blocks(self):
        checks = [ReadinessCheck("provider terms", ok=False,
                                 reason="commitment c1 not approved")]
        result = assess_readiness(checks)
        self.assertFalse(result.ready)
        self.assertEqual(len(result.blockers), 1)

    def test_all_pass(self):
        checks = [ReadinessCheck("drawing current", ok=True),
                  ReadinessCheck("materials available", ok=True)]
        result = assess_readiness(checks)
        self.assertTrue(result.ready)
        self.assertEqual(result.blockers, [])

    def test_failed_check_blocks(self):
        checks = [ReadinessCheck("site access", ok=False, reason="no key")]
        self.assertFalse(assess_readiness(checks).ready)


class TestClientOfferBuilder(unittest.TestCase):
    def _lines(self):
        return [
            CostLine("m1", "pkg", "oak panels", "MATERIAL",
                     quantity=Decimal("10"), rate=Decimal("50.00")),
            CostLine("l1", "pkg", "install", "PROVIDER_LABOR",
                     fixed_price=Decimal("600.00")),
            CostLine("int1", "pkg", "Otto design", "INTERNAL_LABOR",
                     fixed_price=Decimal("800.00")),
        ]

    def test_offer_excludes_internal_and_shows_margin(self):
        offer = build_client_offer(self._lines(), margin=Decimal("0.30"),
                                   currency="EUR", project_slug="demo")
        # internal labor recovered: 1900 / 0.7 = 2714.29
        self.assertEqual(offer.total, Decimal("2714.29"))
        # internal detail hidden
        for line in offer.lines:
            self.assertNotIn("Otto", line.description)

    def test_paid_design_excluded(self):
        offer = build_client_offer(
            self._lines() + [CostLine("d1", "pkg", "design phase (paid)",
                                      "MATERIAL", fixed_price=Decimal("400.00"))],
            margin=Decimal("0.30"), currency="EUR", project_slug="demo",
            exclude_lines=["d1"])
        self.assertEqual(offer.total, Decimal("2714.29"))


class TestFinancials(unittest.TestCase):
    def _entries(self):
        return [
            FinancialEntry("e1", "proj", "INCURRED", Decimal("500"), "EUR", "materials"),
            FinancialEntry("e2", "proj", "INCURRED", Decimal("200"), "EUR", "labor"),
            FinancialEntry("e3", "proj", "REVENUE", Decimal("2000"), "EUR", "offer accepted"),
            FinancialEntry("e4", "proj", "CASH_IN", Decimal("750"), "EUR", "deposit"),
            FinancialEntry("e5", "proj", "CASH_OUT", Decimal("400"), "EUR", "supplier"),
            FinancialEntry("e6", "proj", "COMMITTED", Decimal("600"), "EUR", "steel order"),
            # forecast, labelled incomplete
            FinancialEntry("e7", "proj", "INCURRED", Decimal("300"), "EUR",
                           "expected paint", incomplete=True),
        ]

    def test_separation(self):
        f = project_financials(self._entries())
        self.assertEqual(f["incurred"], Decimal("700"))
        self.assertEqual(f["revenue"], Decimal("2000"))
        self.assertEqual(f["cash_in"], Decimal("750"))
        self.assertEqual(f["cash_out"], Decimal("400"))
        self.assertEqual(f["committed"], Decimal("600"))
        # profit = recognized revenue - actual incurred (forecast excluded)
        self.assertEqual(f["profit"], Decimal("1300"))
        self.assertEqual(f["incomplete_count"], 1)

    def test_forecast_excluded_from_incurred(self):
        f = project_financials(self._entries())
        self.assertEqual(f["forecast_incurred"], Decimal("300"))

    def test_portfolio(self):
        projects = {"proj": self._entries(),
                    "proj2": [FinancialEntry("f1", "proj2", "REVENUE",
                                             Decimal("1000"), "EUR", "x")]}
        roll = portfolio_rollup(projects)
        self.assertEqual(len(roll), 2)
        self.assertEqual(roll["proj2"]["revenue"], Decimal("1000"))


if __name__ == "__main__":
    unittest.main()
