"""Tests for persistence of extended entities."""
import json
import tempfile
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from cuttingedge.entities import (
    OfferLine, ClientOffer, Commitment, Evidence, ChangeRequest,
    Evaluation, FinancialEntry, SourceRecord, ProviderQuote,
)
from cuttingedge.models import Project
from cuttingedge.store import (
    save_offer, load_offer, save_commitment, load_commitment,
    save_evidence, load_evidence, save_change, load_change,
    save_evaluation, load_evaluation, save_entry, load_entry,
    save_source, load_source_by_fingerprint,
)


class TestExtendedPersistence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_offer_roundtrip(self):
        off = ClientOffer("o1", "proj", "EUR",
                          [OfferLine("counter", Decimal("4000.00"))],
                          "DRAFT", margin=Decimal("0.30"))
        save_offer(off, self.store)
        got = load_offer("o1", self.store)
        self.assertEqual(got.lines[0].price, Decimal("4000.00"))
        self.assertEqual(got.margin, Decimal("0.30"))

    def test_commitment_roundtrip(self):
        c = Commitment("c1", "proj", "pkg", "p1", "order",
                       Decimal("900.00"), "EUR", "APPROVED",
                       approved_by="otto", approved_at=datetime(2026, 9, 15))
        save_commitment(c, self.store)
        got = load_commitment("c1", self.store)
        self.assertTrue(got.is_approved)
        self.assertEqual(got.amount, Decimal("900.00"))

    def test_evidence_check_roundtrip(self):
        from cuttingedge.persistence import save_project
        save_project(Project("proj", "Proj", "SCOPED", "EUR"), self.store)
        e = Evidence("e1", "proj", "CHECK", "framing", "keith", "site",
                     check_result="FAIL", reviewer="otto")
        save_evidence(e, self.store)
        got = load_evidence("e1", self.store)
        self.assertEqual(got.check_result, "FAIL")

    def test_change_roundtrip(self):
        ch = ChangeRequest("ch1", "proj", "extra leaves", "APPROVED",
                           approved_price=Decimal("250.00"))
        save_change(ch, self.store)
        got = load_change("ch1", self.store)
        self.assertEqual(got.approved_price, Decimal("250.00"))

    def test_evaluation_roundtrip_unknowns(self):
        ev = Evaluation("ev1", "proj", "p1", notes="first job")
        save_evaluation(ev, self.store)
        got = load_evaluation("ev1", self.store)
        self.assertIsNone(got.quality)
        self.assertEqual(got.notes, "first job")

    def test_entry_roundtrip(self):
        f = FinancialEntry("f1", "proj", "CASH_IN", Decimal("750.00"),
                           "EUR", "first payment")
        save_entry(f, self.store)
        got = load_entry("f1", self.store)
        self.assertEqual(got.direction, "CASH_IN")

    def test_source_idempotency_by_fingerprint(self):
        s = SourceRecord("s1", "proj", "whatsapp", "keith", "msg one",
                         datetime(2026, 9, 15, 10, 0))
        save_source(s, self.store)
        # re-ingesting an identical message must not duplicate
        s_dup = SourceRecord("s2", "proj", "whatsapp", "keith", "msg one",
                             datetime(2026, 9, 15, 10, 0))
        result = save_source(s_dup, self.store)
        self.assertFalse(result["saved"])
        self.assertEqual(result["duplicate_of"], "s1")
        self.assertTrue(load_source_by_fingerprint(s.fingerprint, self.store) is not None)

    def test_traversal_rejected(self):
        c = Commitment("../../etc/passwd", "proj", "pkg", "p1", "x",
                       Decimal("1"), "EUR", "PROPOSED")
        with self.assertRaises(ValueError):
            save_commitment(c, self.store)


if __name__ == "__main__":
    unittest.main()
