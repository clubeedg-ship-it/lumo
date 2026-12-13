"""Contract-gap regressions: internal labor recovery and offer identity.

Contract section 11: internal labor MUST be recovered in the selling price,
only its detail hidden. A previously-paid design is excluded from the new
offer but never lost. The offer must carry the real project slug, not a
package id.
"""
import unittest
from decimal import Decimal

from cuttingedge.models import CostLine
from cuttingedge.gates import build_client_offer


def _lines():
    return [
        CostLine("m1", "counter", "oak panels", "MATERIAL",
                 quantity=Decimal("10"), rate=Decimal("50.00")),
        CostLine("l1", "counter", "install", "PROVIDER_LABOR",
                 fixed_price=Decimal("600.00")),
        CostLine("int1", "counter", "Otto design", "INTERNAL_LABOR",
                 fixed_price=Decimal("800.00")),
        CostLine("c1", "counter", "contingency", "CONTINGENCY",
                 fixed_price=Decimal("50.00")),
    ]


class TestInternalLaborRecovered(unittest.TestCase):
    def test_internal_labor_recovered_in_price(self):
        offer = build_client_offer(
            _lines(), margin=Decimal("0.30"), currency="EUR",
            project_slug="demo-project")
        # priced basis: 500 + 600 + 800 internal + 50 contingency = 1950
        self.assertEqual(offer.total, Decimal("2785.71"))
        # detail hidden: no line exposes the internal amount as cost detail
        for line in offer.lines:
            self.assertNotIn("Otto", line.description)
            self.assertNotEqual(line.price, Decimal("800.00"))
        # but the money is in the total: total * 0.7 >= internal share (cent tol)
        self.assertGreaterEqual(offer.total * Decimal("0.7"),
                                Decimal("1949.99"))

    def test_paid_design_excluded_not_lost(self):
        lines = _lines() + [
            CostLine("design-paid", "counter", "design phase",
                     "SERVICE", fixed_price=Decimal("400.00"))]
        offer = build_client_offer(
            lines, margin=Decimal("0.30"), currency="EUR",
            project_slug="demo-project", exclude_lines=["design-paid"])
        self.assertEqual(offer.total, Decimal("2785.71"))
        self.assertTrue(offer.excludes_design_paid)

    def test_project_slug_is_real_project_not_package(self):
        offer = build_client_offer(
            _lines(), margin=Decimal("0.30"), currency="EUR",
            project_slug="demo-project")
        self.assertEqual(offer.project_slug, "demo-project")

    def test_project_slug_required(self):
        with self.assertRaises(ValueError):
            build_client_offer(_lines(), margin=Decimal("0.30"),
                               currency="EUR", project_slug=None)


if __name__ == "__main__":
    unittest.main()
