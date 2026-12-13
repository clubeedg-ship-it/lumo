"""Tests for extended entities."""
import unittest
from datetime import datetime
from decimal import Decimal

from cuttingedge.entities import (
    ProviderQuote, OfferLine, ClientOffer, Commitment, Evidence,
    ChangeRequest, Evaluation, FinancialEntry, SourceRecord,
)
from cuttingedge.models import WorkPackage


class TestPackageState(unittest.TestCase):
    def test_stage_states_accepted(self):
        for state in ["INTENDED", "DRAWN", "QUANTIFIED", "COSTED", "OFFERED",
                      "COMMITTED", "IN_PROGRESS", "INSPECTED", "CLOSED"]:
            p = WorkPackage("pkg1", "proj", "n", "s", state)
            self.assertEqual(p.status, state)

    def test_invalid_state_rejected(self):
        with self.assertRaises(ValueError):
            WorkPackage("pkg1", "proj", "n", "s", "FINISHED")


class TestQuotes(unittest.TestCase):
    def test_quote(self):
        q = ProviderQuote("q1", "p1", "proj", "pkg", "supply", Decimal("500"),
                          "EUR", "RECEIVED")
        self.assertEqual(q.price, Decimal("500"))

    def test_negative_quote_rejected(self):
        with self.assertRaises(ValueError):
            ProviderQuote("q1", "p1", "proj", "pkg", "x", Decimal("-5"),
                          "EUR", "RECEIVED")

    def test_nonfinite_rejected(self):
        with self.assertRaises(ValueError):
            ProviderQuote("q1", "p1", "proj", "pkg", "x", Decimal("inf"),
                          "EUR", "RECEIVED")


class TestOffers(unittest.TestCase):
    def test_offer_total_and_margin(self):
        off = ClientOffer("o1", "proj", "EUR",
                          [OfferLine("counter build", Decimal("4000")),
                           OfferLine("design", Decimal("800"))],
                          "DRAFT", margin=Decimal("0.30"))
        self.assertEqual(off.total, Decimal("4800"))

    def test_invalid_margin_rejected(self):
        with self.assertRaises(ValueError):
            ClientOffer("o1", "proj", "EUR", [OfferLine("x", Decimal("10"))],
                        "DRAFT", margin=Decimal("1.5"))


class TestCommitmentApproval(unittest.TestCase):
    def test_not_approved_without_by_and_at(self):
        c = Commitment("c1", "proj", "pkg", "p1", "order steel",
                       Decimal("900"), "EUR", "PROPOSED")
        self.assertFalse(c.is_approved)

    def test_approved(self):
        c = Commitment("c1", "proj", "pkg", "p1", "order steel",
                       Decimal("900"), "EUR", "APPROVED",
                       approved_by="otto",
                       approved_at=datetime(2026, 9, 15))
        self.assertTrue(c.is_approved)


class TestEvidenceGates(unittest.TestCase):
    def test_photo_without_check_is_fine(self):
        e = Evidence("e1", "proj", "PHOTO", "wall framed", "keith", "whatsapp")
        self.assertIsNone(e.check_result)

    def test_check_without_result_rejected(self):
        with self.assertRaises(ValueError):
            Evidence("e2", "proj", "CHECK", "concealed works", "keith", "site")

    def test_check_without_reviewer_rejected(self):
        with self.assertRaises(ValueError):
            Evidence("e2", "proj", "CHECK", "concealed works", "keith", "site",
                     check_result="PASS")

    def test_valid_check(self):
        e = Evidence("e2", "proj", "CHECK", "concealed works", "keith", "site",
                     check_result="PASS", reviewer="otto")
        self.assertEqual(e.check_result, "PASS")


class TestChanges(unittest.TestCase):
    def test_approved_requires_price(self):
        with self.assertRaises(ValueError):
            ChangeRequest("ch1", "proj", "extra shelf", "APPROVED")

    def test_rejected_retained(self):
        ch = ChangeRequest("ch2", "proj", "extra shelf", "REJECTED")
        self.assertEqual(ch.status, "REJECTED")


class TestFinancialEntries(unittest.TestCase):
    def test_directions(self):
        for d in ["INCURRED", "REVENUE", "CASH_IN", "CASH_OUT", "COMMITTED"]:
            f = FinancialEntry("f1", "proj", d, Decimal("100"), "EUR", "x")
            self.assertEqual(f.direction, d)

    def test_unknown_direction_rejected(self):
        with self.assertRaises(ValueError):
            FinancialEntry("f1", "proj", "PROFIT", Decimal("100"), "EUR", "x")


class TestSourceRecord(unittest.TestCase):
    def test_fingerprint_stable(self):
        s = SourceRecord("s1", "proj", "whatsapp", "keith", "hello",
                         datetime(2026, 9, 15, 10, 0))
        self.assertEqual(s.fingerprint, s.fingerprint)

    def test_fingerprint_differs_on_text(self):
        s1 = SourceRecord("s1", "proj", "whatsapp", "keith", "hello",
                          datetime(2026, 9, 15, 10, 0))
        s2 = SourceRecord("s2", "proj", "whatsapp", "keith", "hello2",
                          datetime(2026, 9, 15, 10, 0))
        self.assertNotEqual(s1.fingerprint, s2.fingerprint)


if __name__ == "__main__":
    unittest.main()
