"""Tests for quantity and cost engine."""
import unittest
from decimal import Decimal

from cuttingedge.quantities import (
    QuantitySpec, compute_quantity, round_up, apply_waste,
)
from cuttingedge.costing import (
    package_cost, classify_lines, offer_price, check_no_double_count,
)


class TestQuantities(unittest.TestCase):
    def test_net_times_count(self):
        q = QuantitySpec(net_per_unit=Decimal("2.4"), unit="m", count=5,
                         source="drawing v2, measured")
        self.assertEqual(compute_quantity(q), Decimal("12.0"))

    def test_unknown_stays_unknown(self):
        q = QuantitySpec(net_per_unit=None, unit="m", count=3, source="s")
        self.assertIsNone(compute_quantity(q))

    def test_waste(self):
        self.assertEqual(apply_waste(Decimal("10"), Decimal("0.10")),
                         Decimal("11.0"))

    def test_purchase_rounding(self):
        # purchasable in 0.5 m increments
        self.assertEqual(round_up(Decimal("11.3"), Decimal("0.5")),
                         Decimal("11.5"))
        self.assertEqual(round_up(Decimal("11.0"), Decimal("0.5")),
                         Decimal("11.0"))

    def test_confidence_gating(self):
        q = QuantitySpec(net_per_unit=Decimal("2.0"), unit="m", count=1,
                         source="sketch", confirmed=False)
        self.assertEqual(compute_quantity(q), Decimal("2.0"))
        self.assertFalse(q.confirmed)


class TestCosting(unittest.TestCase):
    def _lines(self):
        from cuttingedge.models import CostLine
        return [
            CostLine("m1", "pkg", "oak panels", "MATERIAL",
                     quantity=Decimal("10"), rate=Decimal("50.00"),
                     source="drawing v2"),
            CostLine("l1", "pkg", "drawer install", "PROVIDER_LABOR",
                     fixed_price=Decimal("600.00"), source="David quote"),
            CostLine("int1", "pkg", "Otto design", "INTERNAL_LABOR",
                     fixed_price=Decimal("800.00"), source="per-project"),
            CostLine("t1", "pkg", "van hire", "TRANSPORT",
                     fixed_price=Decimal("120.00")),
            CostLine("c1", "pkg", "contingency 10%", "CONTINGENCY",
                     fixed_price=Decimal("120.00")),
        ]

    def test_package_cost_totals(self):
        totals = package_cost(self._lines())
        self.assertEqual(totals["materials"], Decimal("500.00"))
        self.assertEqual(totals["provider_labor"], Decimal("600.00"))
        self.assertEqual(totals["internal_labor"], Decimal("800.00"))
        self.assertEqual(totals["other"], Decimal("120.00"))
        self.assertEqual(totals["contingency"], Decimal("120.00"))
        # external = materials + provider labor + other (no internal, no contingency)
        self.assertEqual(totals["external"], Decimal("1220.00"))
        self.assertEqual(totals["total"], Decimal("2140.00"))

    def test_unknown_rate_is_unknown_not_zero(self):
        from cuttingedge.models import CostLine
        lines = [CostLine("m1", "pkg", "steel", "MATERIAL",
                          quantity=Decimal("3"), rate=None)]
        totals = package_cost(lines)
        self.assertIn("unknowns", totals)
        self.assertEqual(totals["unknowns"], 1)
        self.assertNotIn("materials", totals)

    def test_offer_price_margin(self):
        # cost/(1-margin), decimal rounding
        self.assertEqual(offer_price(Decimal("1000"), Decimal("0.25")),
                         Decimal("1333.33"))

    def test_no_double_counting_contingency(self):
        with self.assertRaises(ValueError):
            check_no_double_count(self._lines() + self._lines()[:1])


if __name__ == "__main__":
    unittest.main()
