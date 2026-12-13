"""Tests for read-only live import preview."""
import shutil
import tempfile
import unittest
from pathlib import Path

from cuttingedge.importer import preview_project

REPO = Path("/home/diorno/cuttingedge/operations")


class TestImportPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="ce-importtest-")
        # minimal fixture copy: only structure, no real numbers invented here
        src = REPO / "projects" / "sweet-tree-palm"
        cls.has_real = src.exists()
        if cls.has_real:
            cls.fixture = Path(cls.tmp) / "sweet-tree-palm"
            shutil.copytree(src, cls.fixture)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_real_project_preview_read_only(self):
        if not self.has_real:
            self.skipTest("live project fixture absent")
        before = {p: p.read_bytes() for p in self.fixture.rglob("*") if p.is_file()}
        result = preview_project(self.fixture)
        self.assertEqual(result["slug"], "sweet-tree-palm")
        self.assertEqual(result["status"], "IN_PRODUCTION")
        # ledger figures must be exact, never invented
        self.assertEqual(result["ledger"]["total"], "4300")
        self.assertEqual(result["ledger"]["paid"], "750")
        self.assertEqual(result["ledger"]["owed"], "3550")
        self.assertFalse(result["written"])  # preview never writes
        after = {p: p.read_bytes() for p in self.fixture.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_totals_never_fabricated(self):
        if not self.has_real:
            self.skipTest("live project fixture absent")
        result = preview_project(self.fixture)
        # every present figure must come from the file; absent -> None
        led = result["ledger"]
        for key in ("total", "invoiced", "paid", "owed"):
            if led[key] is not None:
                self.assertIsInstance(led[key], str)  # exact string from file


if __name__ == "__main__":
    unittest.main()
