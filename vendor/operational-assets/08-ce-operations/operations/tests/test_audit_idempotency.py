"""Regression: audit trail consistency and write idempotency.

Contract implementation discipline: 'record audit actor/time/source,
support safe repeat ingestion/idempotency'. A repeated identical save
must leave the record identical and append audit (update), never
corrupt; ingestion of the same source twice is a no-op.
"""
import json
import tempfile
import unittest
from decimal import Decimal
from datetime import datetime
from pathlib import Path

from cuttingedge.persistence import (
    save_project, load_project, get_audit_trail,
)
from cuttingedge.entities import SourceRecord
from cuttingedge.store import save_source


class TestAuditIdempotency(unittest.TestCase):
    def test_repeat_save_is_update_and_record_identical(self):
        with tempfile.TemporaryDirectory() as td:
            store = Path(td)
            from cuttingedge.models import Project
            proj = Project("proj", "P", "LEAD", "EUR")
            save_project(proj, store, actor="a1")
            first = (store / "projects" / "proj.json").read_text()
            save_project(proj, store, actor="a2")
            self.assertEqual(
                (store / "projects" / "proj.json").read_text(), first)
            trail = get_audit_trail("project", "proj", store)
            self.assertEqual([t["action"] for t in trail],
                             ["create", "update"])
            self.assertEqual(trail[0]["actor"], "a1")
            self.assertEqual(trail[1]["actor"], "a2")
            self.assertIn("timestamp", trail[0])

    def test_source_reingest_fingerprint_stable(self):
        with tempfile.TemporaryDirectory() as td:
            store = Path(td)
            r = SourceRecord("s1", "proj", "whatsapp", "keith",
                             "counter top arrives", datetime(2026, 9, 15))
            out1 = save_source(r, store, actor="t")
            out2 = save_source(r, store, actor="t")
            self.assertTrue(out1["saved"])
            self.assertFalse(out2["saved"])
            self.assertEqual(out1["fingerprint"], out2["fingerprint"])
            self.assertEqual(out2["duplicate_of"], "s1")


if __name__ == "__main__":
    unittest.main()
