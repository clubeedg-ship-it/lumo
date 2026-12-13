"""Contract regression: physical readiness must actually check declared
requirements (drawing/materials/schedule/terms/access) with evidence.
Service packages are explicitly N/A. Empty checks NEVER mean ready.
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


class TestPhysicalReadinessUnit(unittest.TestCase):
    def test_undeclared_physical_package_not_ready(self):
        pkg = WorkPackage("counter", "proj", "C", "s", "COSTED")
        r = package_readiness(pkg, [], [])
        self.assertFalse(r.ready)
        self.assertTrue(any("not declared" in b for b in r.blockers))

    def test_declared_but_unevidenced_not_ready(self):
        pkg = WorkPackage(
            "counter", "proj", "C", "s", "COSTED",
            readiness_requirements=["drawing", "materials", "access"])
        r = package_readiness(pkg, [], [])
        self.assertFalse(r.ready)
        self.assertEqual(len(r.blockers), 3)

    def test_evidenced_requirements_ready(self):
        pkg = WorkPackage(
            "counter", "proj", "C", "s", "COSTED",
            readiness_requirements=["drawing", "materials"],
            readiness_evidence={"drawing": "plan v2",
                                "materials": "supplier confirm"})
        r = package_readiness(pkg, [], [])
        self.assertTrue(r.ready, r.blockers)

    def test_service_only_explicitly_na(self):
        pkg = WorkPackage("design", "proj", "D", "s", "COSTED",
                          service_only=True)
        r = package_readiness(pkg, [], [])
        self.assertTrue(r.ready, r.blockers)


class TestPhysicalReadinessCli(unittest.TestCase):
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

    def test_cli_physical_package_needs_declared_evidenced(self):
        self._json(run_cli(
            ["evidence", "add", "supplier-confirm-7", "--project", "proj-a",
             "--kind", "DOCUMENT", "--summary", "steel quote confirmed",
             "--by", "otto", "--source", "email"], self.store))
        self._json(run_cli(
            ["package", "create", "proj-a", "counter",
             "--name", "C", "--scope", "s",
             "--requirement", "drawing",
             "--requirement", "materials",
             "--req-evidence", "materials=supplier-confirm-7"],
            self.store))
        out = self._json(run_cli(
            ["package", "readiness", "proj-a", "counter"], self.store))
        self.assertFalse(out["ready"])
        self.assertTrue(any("drawing" in b for b in out["blockers"]))

    def test_cli_service_only_ready(self):
        self._json(run_cli(
            ["package", "create", "proj-a", "pm",
             "--name", "PM", "--scope", "management",
             "--service-only"], self.store))
        out = self._json(run_cli(
            ["package", "readiness", "proj-a", "pm"], self.store))
        self.assertTrue(out["ready"], out["blockers"])


if __name__ == "__main__":
    unittest.main()
