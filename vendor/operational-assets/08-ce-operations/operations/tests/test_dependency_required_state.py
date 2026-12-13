"""Contract regression: dependency readiness requires COMPLETED predecessor
work, not merely COMMITTED procurement.

A dependent package cannot start installation just because the predecessor
was bought/committed — procurement is not completed work. The default
required dependency state is CLOSED. A lower bar (e.g. materials COMMITTED)
is legitimate only when declared explicitly per dependency.
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from cuttingedge.gates import package_readiness
from cuttingedge.models import WorkPackage

REPO = Path("/home/diorno/cuttingedge/operations")


def run_cli(args, store):
    import os
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(REPO)}
    env.update({k: v for k, v in os.environ.items()
                if k.startswith(("LC_", "LANG"))})
    return subprocess.run(
        [str(REPO / ".venv/bin/python"), "-m", "cuttingedge.cli"] + args
        + ["--store", str(store)],
        capture_output=True, text=True, env=env, cwd=str(REPO))


class TestDependencyRequiredState(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)
        p = run_cli(["project", "create", "proj-a", "--name", "A"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)

    def tearDown(self):
        self.tmp.cleanup()

    def _json(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_committed_dep_does_not_unblock_dependent(self):
        """CORE-RESULT regression: dep at COMMITTED (bought, not done) must
        NOT make the dependent ready."""
        self._json(run_cli(
            ["package", "create", "proj-a", "demolition",
             "--name", "Demo", "--scope", "strip out"], self.store))
        self._json(run_cli(
            ["package", "create", "proj-a", "tiling",
             "--name", "Tiling", "--scope", "tiles",
             "--depends-on", "demolition"], self.store))
        # walk demolition to COMMITTED (procured/committed, work not done)
        for st in ("DRAWN", "QUANTIFIED"):
            self._json(run_cli(
                ["package", "transition", "proj-a", "demolition", st],
                self.store))
        self._json(run_cli(
            ["quantity", "d1", "demolition", "--desc", "labor",
             "--type", "PROVIDER_LABOR", "--fixed", "300",
             "--source", "quote"], self.store))
        for st in ("COSTED", "OFFERED", "COMMITTED"):
            self._json(run_cli(
                ["package", "transition", "proj-a", "demolition", st],
                self.store))
        out = self._json(run_cli(
            ["package", "readiness", "proj-a", "tiling"], self.store))
        self.assertFalse(out["ready"], out["blockers"])
        self.assertTrue(any("demolition" in b and "CLOSED" in b
                            for b in out["blockers"]), out["blockers"])

    def test_closed_dep_unblocks_dependent(self):
        self._json(run_cli(
            ["package", "create", "proj-a", "demolition",
             "--name", "Demo", "--scope", "strip out"], self.store))
        self._json(run_cli(
            ["package", "create", "proj-a", "tiling",
             "--name", "Tiling", "--scope", "tiles",
             "--service-only",
             "--depends-on", "demolition"], self.store))
        pkg = self._json(run_cli(
            ["package", "get", "proj-a", "demolition"], self.store))
        # walk demolition all the way to CLOSED
        demo = WorkPackage(**{**pkg, "created_at": None})
        for st in ("DRAWN", "QUANTIFIED", "COSTED", "OFFERED", "COMMITTED",
                   "IN_PROGRESS", "INSPECTED", "CLOSED"):
            demo.status = st
            from cuttingedge.persistence import save_package
            save_package(demo, self.store)
        out = self._json(run_cli(
            ["package", "readiness", "proj-a", "tiling"], self.store))
        self.assertTrue(out["ready"], out["blockers"])

    def test_explicit_procurement_condition_declared(self):
        """Materials-supply dependency may explicitly declare COMMITTED as
        the readiness condition — procurement as an explicit readiness
        condition, never as a silent default."""
        self._json(run_cli(
            ["package", "create", "proj-a", "materials",
             "--name", "Mats", "--scope", "supply",
             "--service-only"], self.store))
        self._json(run_cli(
            ["package", "create", "proj-a", "tiling",
             "--name", "Tiling", "--scope", "tiles",
             "--service-only",
             "--depends-on", "materials",
             "--dep-required", "materials=COMMITTED"], self.store))
        pkg = self._json(run_cli(
            ["package", "get", "proj-a", "tiling"], self.store))
        self.assertEqual(pkg["dependency_required"],
                         {"materials": "COMMITTED"})
        # walk materials to COMMITTED (procurement done = declared condition)
        for st in ("DRAWN", "QUANTIFIED"):
            self._json(run_cli(
                ["package", "transition", "proj-a", "materials", st],
                self.store))
        self._json(run_cli(
            ["quantity", "m1", "materials", "--desc", "tiles",
             "--type", "MATERIAL", "--fixed", "200",
             "--source", "supplier quote"], self.store))
        for st in ("COSTED", "OFFERED", "COMMITTED"):
            self._json(run_cli(
                ["package", "transition", "proj-a", "materials", st],
                self.store))
        out = self._json(run_cli(
            ["package", "readiness", "proj-a", "tiling"], self.store))
        self.assertTrue(out["ready"], out["blockers"])

    def test_invalid_required_state_rejected(self):
        p = run_cli(
            ["package", "create", "proj-a", "tiling",
             "--name", "Tiling", "--scope", "tiles",
             "--depends-on", "materials",
             "--dep-required", "materials=NONSENSE"], self.store)
        self.assertNotEqual(p.returncode, 0)


class TestDependencyRequiredStateUnit(unittest.TestCase):
    def test_default_requires_closed(self):
        dep = WorkPackage("demo", "p", "D", "s", "COMMITTED")
        pkg = WorkPackage("tile", "p", "T", "s", "INTENDED",
                          dependencies=["demo"])
        r = package_readiness(pkg, [], [], dependency_states={"demo": dep})
        self.assertFalse(r.ready)

    def test_explicit_committed_condition_satisfied(self):
        dep = WorkPackage("mats", "p", "M", "s", "COMMITTED",
                          service_only=True)
        pkg = WorkPackage("tile", "p", "T", "s", "INTENDED",
                          service_only=True,
                          dependencies=["mats"],
                          dependency_required={"mats": "COMMITTED"})
        r = package_readiness(pkg, [], [], dependency_states={"mats": dep})
        self.assertTrue(r.ready)


if __name__ == "__main__":
    unittest.main()
