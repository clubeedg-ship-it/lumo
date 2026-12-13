"""Contract-gap regression: per-package margins.

Contract s11: 'margins differ per package' — one offer over several
packages must apply each package's own margin, not a single flat margin.
"""
import unittest
from decimal import Decimal

from cuttingedge.models import CostLine, WorkPackage
from cuttingedge.gates import build_project_offer


class TestPerPackageMargins(unittest.TestCase):
    def test_distinct_margins_per_package(self):
        pkgs = [
            WorkPackage("counter", "proj", "Counter", "s", "COSTED"),
            WorkPackage("design", "proj", "Design", "s", "COSTED"),
        ]
        lines = [
            CostLine("m1", "counter", "oak", "MATERIAL",
                     quantity=Decimal("10"), rate=Decimal("50.00")),
            CostLine("int1", "counter", "otto", "INTERNAL_LABOR",
                     fixed_price=Decimal("800.00")),
            CostLine("d1", "design", "design services", "SERVICE",
                     fixed_price=Decimal("400.00")),
        ]
        offer = build_project_offer(
            lines, pkgs, currency="EUR", project_slug="proj",
            package_margins={"counter": Decimal("0.30"),
                             "design": Decimal("0.10")})
        # counter: 1300 / 0.7 = 1857.14 ; design: 400 / 0.9 = 444.44
        self.assertEqual(offer.total, Decimal("2301.58"))
        # and not the flat-margin result either way
        flat_high = Decimal("1700.00") / Decimal("0.7")   # 2428.57
        flat_low = Decimal("1700.00") / Decimal("0.9")    # 1888.89
        self.assertNotEqual(offer.total, flat_high.quantize(Decimal("0.01")))
        self.assertNotEqual(offer.total, flat_low.quantize(Decimal("0.01")))

    def test_missing_margin_for_priced_package_rejected(self):
        pkgs = [WorkPackage("counter", "proj", "Counter", "s", "COSTED")]
        lines = [CostLine("m1", "counter", "oak", "MATERIAL",
                          quantity=Decimal("10"), rate=Decimal("50.00"))]
        with self.assertRaises(ValueError):
            build_project_offer(lines, pkgs, currency="EUR",
                                project_slug="proj",
                                package_margins={"design": Decimal("0.2")})

    def test_unpriced_package_needs_no_margin(self):
        pkgs = [
            WorkPackage("counter", "proj", "Counter", "s", "COSTED"),
            WorkPackage("floor", "proj", "Floor", "s", "INTENDED"),
        ]
        lines = [CostLine("m1", "counter", "oak", "MATERIAL",
                          quantity=Decimal("10"), rate=Decimal("50.00"))]
        offer = build_project_offer(lines, pkgs, currency="EUR",
                                    project_slug="proj",
                                    package_margins={"counter": Decimal("0.3")})
        self.assertEqual(offer.total, Decimal("714.29"))


if __name__ == "__main__":
    unittest.main()
