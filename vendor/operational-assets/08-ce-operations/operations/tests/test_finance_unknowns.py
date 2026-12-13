"""Contract regression: unknown != zero for project financials.

A project with no (or unreconciled) financial records must report profit
as unknown (None) with its missing inputs named — never a fabricated
0.00 that hides onboarding incompleteness. Observed incurred/revenue/cash
totals stay, labelled partial when the basis is incomplete.
"""
import unittest
from decimal import Decimal

from cuttingedge.finance import project_financials, portfolio_rollup
from cuttingedge.entities import FinancialEntry


class TestFinancialsUnknownNotZero(unittest.TestCase):
    def test_no_entries_profit_unknown(self):
        f = project_financials([])
        self.assertIsNone(f["profit"])
        self.assertNotIn("revenue", f)
        self.assertNotIn("incurred", f)
        self.assertTrue(f["partial"])
        self.assertIn("REVENUE", f["missing_inputs"])
        self.assertIn("INCURRED", f["missing_inputs"])

    def test_incurred_only_profit_unknown(self):
        f = project_financials([
            FinancialEntry("e1", "p", "INCURRED", Decimal("700"), "EUR", "x"),
        ])
        self.assertIsNone(f["profit"])
        self.assertEqual(f["incurred"], Decimal("700"))
        self.assertTrue(f["partial"])
        self.assertEqual(f["missing_inputs"], ["REVENUE"])

    def test_forecast_only_profit_unknown_and_labelled(self):
        f = project_financials([
            FinancialEntry("e1", "p", "INCURRED", Decimal("300"), "EUR", "x",
                           incomplete=True),
        ])
        self.assertIsNone(f["profit"])
        self.assertEqual(f["forecast_incurred"], Decimal("300"))
        self.assertEqual(f["incomplete_count"], 1)
        self.assertTrue(f["partial"])
        self.assertNotIn("incurred", f)

    def test_revenue_only_profit_unknown(self):
        f = project_financials([
            FinancialEntry("e1", "p", "REVENUE", Decimal("1000"), "EUR", "x"),
        ])
        self.assertIsNone(f["profit"])
        self.assertTrue(f["partial"])
        self.assertEqual(f["missing_inputs"], ["INCURRED"])

    def test_both_observed_profit_numeric_not_partial(self):
        f = project_financials([
            FinancialEntry("e1", "p", "INCURRED", Decimal("700"), "EUR", "x"),
            FinancialEntry("e2", "p", "REVENUE", Decimal("1821.43"), "EUR", "x"),
            FinancialEntry("e3", "p", "CASH_IN", Decimal("900"), "EUR", "x"),
        ])
        self.assertEqual(f["profit"], Decimal("1121.43"))
        self.assertFalse(f["partial"])
        self.assertNotIn("missing_inputs", f)

    def test_both_observed_but_forecast_pending_is_partial(self):
        f = project_financials([
            FinancialEntry("e1", "p", "INCURRED", Decimal("700"), "EUR", "x"),
            FinancialEntry("e2", "p", "REVENUE", Decimal("1821.43"), "EUR", "x"),
            FinancialEntry("e3", "p", "INCURRED", Decimal("300"), "EUR", "fc",
                           incomplete=True),
        ])
        self.assertEqual(f["profit"], Decimal("1121.43"))
        self.assertTrue(f["partial"])

    def test_portfolio_rollup_preserves_unknown(self):
        roll = portfolio_rollup({"empty": []})
        self.assertIsNone(roll["empty"]["profit"])
        self.assertTrue(roll["empty"]["partial"])


if __name__ == "__main__":
    unittest.main()
