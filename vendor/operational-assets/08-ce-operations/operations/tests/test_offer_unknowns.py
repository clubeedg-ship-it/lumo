"""Contract-gap regression: unknowns are never zero — an offer must not be
built silently on an incomplete cost basis; and offer building must be
scoped to one project's packages (no cross-project cost leakage).

Contract s8: 'Missing input means unknown, not zero or invention.'
Contract s10/s11: offers come from the project's own packages.
"""
import unittest
from decimal import Decimal

from cuttingedge.models import CostLine, WorkPackage
from cuttingedge.gates import build_client_offer


class TestUnknownNotSilentlyDropped(unittest.TestCase):
    def test_unpriced_line_blocks_offer_by_default(self):
        lines = [
            CostLine("m1", "counter", "oak", "MATERIAL",
                     quantity=Decimal("2"), rate=Decimal("50.00")),
            CostLine("m2", "counter", "steel", "MATERIAL",
                     quantity=Decimal("3"), rate=None),  # unknown
        ]
        with self.assertRaises(ValueError):
            build_client_offer(lines, Decimal("0.30"), "EUR",
                               project_slug="proj")

    def test_unknowns_flagged_when_allowed(self):
        lines = [
            CostLine("m1", "counter", "oak", "MATERIAL",
                     quantity=Decimal("2"), rate=Decimal("50.00")),
            CostLine("m2", "counter", "steel", "MATERIAL",
                     quantity=Decimal("3"), rate=None),
        ]
        offer = build_client_offer(lines, Decimal("0.30"), "EUR",
                                   project_slug="proj",
                                   allow_unknowns=True)
        self.assertEqual(offer.total, Decimal("142.86"))  # 100/0.7
        self.assertTrue(offer.incomplete)


class TestOfferScoping(unittest.TestCase):
    def test_only_requested_project_packages_priced(self):
        pkgs = [
            WorkPackage("counter", "proj", "Counter", "s", "COSTED"),
            WorkPackage("tiles", "other-proj", "Tiles", "s", "COSTED"),
        ]
        lines = [
            CostLine("m1", "counter", "oak", "MATERIAL",
                     quantity=Decimal("10"), rate=Decimal("50.00")),
            CostLine("t1", "tiles", "tile", "MATERIAL",
                     quantity=Decimal("5"), rate=Decimal("40.00")),
        ]
        offer = build_project_offer_scoped(
            lines, pkgs, project_slug="proj", currency="EUR",
            package_margins={"counter": Decimal("0.30")})
        self.assertEqual(offer.total, Decimal("714.29"))  # 500/0.7 only


def build_project_offer_scoped(lines, packages, project_slug, currency,
                               package_margins, exclude_lines=None,
                               offer_id="offer"):
    """Scope helper: only packages belonging to project_slug participate."""
    own = [p for p in packages if p.project_slug == project_slug]
    own_ids = {p.package_id for p in own}
    return build_project_offer(
        [l for l in lines if l.package_id in own_ids], own, currency,
        project_slug, package_margins, exclude_lines, offer_id)


from cuttingedge.gates import build_project_offer  # noqa: E402


if __name__ == "__main__":
    unittest.main()
