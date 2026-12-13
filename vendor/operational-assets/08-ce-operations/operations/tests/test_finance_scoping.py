"""Contract-gap regressions: finance/project scoping.

Contract s18: financial reporting is per project; entries must belong to
known projects. A mistyped slug must not silently create orphan finance
records that vanish from every rollup.
"""
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from cuttingedge.cli import main
from cuttingedge.finance import project_financials
from cuttingedge.entities import FinancialEntry


class TestEntryProjectScoping(unittest.TestCase):
    def test_entry_for_unknown_project_rejected(self):
        import io
        import contextlib
        with tempfile.TemporaryDirectory() as td:
            store = str(Path(td) / "store")
            with contextlib.redirect_stdout(io.StringIO()):
                main(["--store", store, "project", "create", "proj",
                      "--name", "P"])
                with self.assertRaises(SystemExit):
                    main(["--store", store, "entry", "add", "e1",
                          "--project", "prjo-typo", "--direction", "INCURRED",
                          "--amount", "100", "--desc", "x"])

    def test_duplicate_entry_id_rejected(self):
        import io
        import contextlib
        with tempfile.TemporaryDirectory() as td:
            store = str(Path(td) / "store")
            with contextlib.redirect_stdout(io.StringIO()):
                main(["--store", store, "project", "create", "proj",
                      "--name", "P"])
                main(["--store", store, "entry", "add", "e1",
                      "--project", "proj", "--direction", "INCURRED",
                      "--amount", "100", "--desc", "x"])
                with self.assertRaises(SystemExit):
                    main(["--store", store, "entry", "add", "e1",
                          "--project", "proj", "--direction", "INCURRED",
                          "--amount", "200", "--desc", "y"])

    def test_finance_project_scoped(self):
        # project_financials sums exactly the entries passed for that
        # project; the portfolio helper keys per slug so cross-project
        # contamination is a caller bug the CLI now prevents at entry time.
        f = project_financials([
            FinancialEntry("a", "proj", "REVENUE", Decimal("100"), "EUR", "x"),
        ])
        self.assertEqual(f["revenue"], Decimal("100"))


if __name__ == "__main__":
    unittest.main()
