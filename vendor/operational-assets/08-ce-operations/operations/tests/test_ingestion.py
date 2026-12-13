"""Tests for source ingestion and review routing."""
import unittest
from datetime import datetime

from cuttingedge.ingestion import (
    ingest_text, SourceReviewer, route_source,
)


class TestIngestion(unittest.TestCase):
    def test_ingest_preserves_original(self):
        r = ingest_text(
            channel="whatsapp", originator="keith",
            text="Counter is 2400mm wide, right? also the kastje for beurspassage",
            received=datetime(2026, 9, 15, 10, 0),
            project_slugs={"beurspassage-cake-shop"})
        rec = r.record
        self.assertEqual(rec.raw_text,
                         "Counter is 2400mm wide, right? also the kastje for beurspassage")

    def test_idempotent(self):
        import tempfile
        from pathlib import Path
        store = Path(tempfile.mkdtemp())
        kwargs = dict(channel="whatsapp", originator="keith",
                      text="same msg", received=datetime(2026, 9, 15))
        r1 = ingest_text(project_slugs=set(), store=store, **kwargs)
        r2 = ingest_text(project_slugs=set(), store=store, **kwargs)
        self.assertTrue(r1.result["saved"])
        self.assertFalse(r2.result["saved"])

    def test_unknown_project_needs_review(self):
        r = ingest_text(
            channel="email", originator="client@x.nl",
            text="Hi, we want a new counter for our shop, can you quote?",
            received=datetime(2026, 9, 15),
            project_slugs=set())
        self.assertTrue(r.record.needs_review)
        self.assertFalse(r.record.resolved_project_slugs)

    def test_mixed_message_flags_review(self):
        # two project mentions -> resolved to both AND flagged for review
        r = ingest_text(
            channel="whatsapp", originator="keith",
            text="update for beurspassage-cake-shop and hamburger-location",
            received=datetime(2026, 9, 15),
            project_slugs={"beurspassage-cake-shop", "hamburger-location"})
        self.assertEqual(len(r.record.resolved_project_slugs), 2)
        self.assertTrue(r.record.needs_review)


class TestReview(unittest.TestCase):
    def test_review_queue_and_resolve(self):
        reviewer = SourceReviewer()
        r = ingest_text(
            channel="werkspot", originator="lead",
            text="quote request", received=datetime(2026, 9, 15),
            project_slugs=set(), reviewer=reviewer)
        self.assertEqual(len(reviewer.queue()), 1)
        reviewer.resolve(r.record.source_id, "proj-a",
                         actor="otto", note="new lead, routed manually")
        self.assertEqual(reviewer.queue(), [])
        self.assertEqual(r.record.resolved_project_slugs, ["proj-a"])
        self.assertFalse(r.record.needs_review)

    def test_route_unknown_never_guesses(self):
        with self.assertRaises(ValueError):
            route_source("totally unknown project name", {"proj-a"})


if __name__ == "__main__":
    unittest.main()
