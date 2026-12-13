"""Contract-gap regressions: client-safe serialization, approved-change
invalidation of stale offers, atomic core persistence.

Contract s11: internal prices/providers/margins never exposed.
Contract s16: approved changes invalidate stale downstream offer/readiness.
Implementation discipline: protect writes against partial loss.
"""
import json
import os
import tempfile
import unittest
from decimal import Decimal
from datetime import datetime
from pathlib import Path

from cuttingedge.entities import ClientOffer, OfferLine, ChangeRequest
from cuttingedge.models import Project
from cuttingedge.gates import offer_to_client_json, offer_is_stale
from cuttingedge.persistence import save_project, load_project


class TestClientSafeSerialization(unittest.TestCase):
    def test_margin_and_internal_fields_never_serialized(self):
        offer = ClientOffer("o1", "proj", "EUR", [
            OfferLine("materials", Decimal("100.00"))], "DRAFT",
            margin=Decimal("0.30"))
        d = json.loads(offer_to_client_json(offer))
        self.assertNotIn("margin", d)
        for k in d:
            self.assertNotIn("margin", k)
            self.assertNotIn("internal", k)

    def test_lines_and_total_present(self):
        offer = ClientOffer("o1", "proj", "EUR", [
            OfferLine("materials", Decimal("100.00")),
            OfferLine("labor", Decimal("60.00"))], "DRAFT",
            margin=Decimal("0.30"))
        d = json.loads(offer_to_client_json(offer))
        self.assertEqual(Decimal(d["total"]), Decimal("160.00"))
        self.assertEqual(len(d["lines"]), 2)
        self.assertEqual(d["project_slug"], "proj")


class TestChangeInvalidation(unittest.TestCase):
    def test_approved_change_invalidates_offer(self):
        # offer predates the approval -> stale
        offer = ClientOffer("o1", "proj", "EUR", [
            OfferLine("materials", Decimal("100.00"))], "SENT",
            margin=Decimal("0.30"))
        change = ChangeRequest("ch1", "proj", "extra shelf", "APPROVED",
                               approved_price=Decimal("250.00"),
                               created_at=datetime(2026, 9, 20))
        self.assertTrue(offer_is_stale(offer, [change]))

    def test_rejected_pending_changes_do_not_invalidate(self):
        offer = ClientOffer("o1", "proj", "EUR", [
            OfferLine("materials", Decimal("100.00"))], "SENT",
            margin=Decimal("0.30"))
        changes = [
            ChangeRequest("ch2", "proj", "gold trim", "REJECTED",
                          created_at=datetime(2026, 9, 20)),
            ChangeRequest("ch3", "proj", "maybe", "PROPOSED",
                          created_at=datetime(2026, 9, 20)),
        ]
        self.assertFalse(offer_is_stale(offer, changes))

    def test_change_older_than_offer_does_not_invalidate(self):
        offer = ClientOffer("o1", "proj", "EUR", [
            OfferLine("materials", Decimal("100.00"))], "SENT",
            margin=Decimal("0.30"), created_at=datetime(2026, 9, 25))
        change = ChangeRequest("ch1", "proj", "extra shelf", "APPROVED",
                               approved_price=Decimal("250.00"),
                               created_at=datetime(2026, 9, 20))
        self.assertFalse(offer_is_stale(offer, [change]))


class TestAtomicCoreWrites(unittest.TestCase):
    def test_no_tmp_leftover_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            store = Path(td)
            p = Project("proj", "P", "LEAD", "EUR")
            save_project(p, store, actor="test")
            self.assertEqual(load_project("proj", store).slug, "proj")
            leftovers = [f.name for f in (store / "projects").iterdir()
                         if f.suffix == ".tmp"]
            self.assertEqual(leftovers, [])

    def test_failed_write_does_not_corrupt_existing(self):
        with tempfile.TemporaryDirectory() as td:
            store = Path(td)
            p = Project("proj", "P", "LEAD", "EUR")
            save_project(p, store, actor="test")
            before = (store / "projects" / "proj.json").read_text()
            # invalid write attempt must leave the good file intact
            bad = Project("proj", "P", "LEAD", "EUR")
            bad.slug = "../escape"
            with self.assertRaises(ValueError):
                save_project(bad, store, actor="test")
            self.assertEqual(
                (store / "projects" / "proj.json").read_text(), before)


if __name__ == "__main__":
    unittest.main()
