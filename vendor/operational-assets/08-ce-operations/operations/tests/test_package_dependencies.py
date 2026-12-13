"""Contract gap: work packages carry scope/inclusions/exclusions and
dependencies; dependencies gate readiness (contract world-model section:
'with scope/inclusions/exclusions ... dependencies, readiness').

RED first: CLI must accept them, and a dependency on a not-ready package
must block readiness of the dependent package.
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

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


class TestPackageScopeDependencies(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)
        run_cli(["project", "create", "proj-a", "--name", "A"], self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def _json(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_create_with_inclusions_exclusions_dependencies(self):
        self._json(run_cli(
            ["package", "create", "proj-a", "tiling",
             "--name", "Tiling", "--scope", "floor tiles",
             "--include", "wet-room floor", "--include", "skirting",
             "--exclude", "wall painting", "--exclude", "sealing",
             "--depends-on", "demolition"], self.store))
        pkg = self._json(run_cli(
            ["package", "get", "proj-a", "tiling"], self.store))
        self.assertEqual(pkg["inclusions"],
                         ["wet-room floor", "skirting"])
        self.assertEqual(pkg["exclusions"], ["wall painting", "sealing"])
        self.assertEqual(pkg["dependencies"], ["demolition"])

    def test_dependency_blocks_readiness_until_dep_ready(self):
        self._json(run_cli(
            ["package", "create", "proj-a", "demolition",
             "--name", "Demo", "--scope", "strip out",
             "--service-only"], self.store))
        self._json(run_cli(
            ["package", "create", "proj-a", "tiling",
             "--name", "Tiling", "--scope", "tiles",
             "--service-only",
             "--depends-on", "demolition"], self.store))
        out = self._json(run_cli(
            ["package", "readiness", "proj-a", "tiling"], self.store))
        self.assertFalse(out["ready"])
        self.assertTrue(any("demolition" in b for b in out["blockers"]))
        # default: the dependency's WORK must be COMPLETED (CLOSED) —
        # COMMITTED is merely procurement, not completed predecessor work
        for state in ("DRAWN", "QUANTIFIED"):
            self._json(run_cli(
                ["package", "transition", "proj-a", "demolition", state], self.store))
        self._json(run_cli(
            ["quantity", "demo-line", "demolition",
             "--desc", "strip labor", "--type", "PROVIDER_LABOR",
             "--fixed", "300", "--source", "verbal quote"], self.store))
        self._json(run_cli(
            ["package", "transition", "proj-a", "demolition", "COSTED"], self.store))
        for state in ("OFFERED", "COMMITTED"):
            self._json(run_cli(
                ["package", "transition", "proj-a", "demolition", state], self.store))
        out = self._json(run_cli(
            ["package", "readiness", "proj-a", "tiling"], self.store))
        self.assertFalse(out["ready"])  # COMMITTED is not completed work
        # ...unless the dependent explicitly declares COMMITTED as the
        # readiness condition (procurement as explicit readiness condition)
        pkg = self._json(run_cli(
            ["package", "get", "proj-a", "tiling"], self.store))
        from cuttingedge.models import WorkPackage
        from cuttingedge.persistence import save_package
        demo = WorkPackage(**{**pkg,
                              "dependency_required": {"demolition": "COMMITTED"},
                              "created_at": None})
        save_package(demo, Path(self.store))
        out = self._json(run_cli(
            ["package", "readiness", "proj-a", "tiling"], self.store))
        self.assertTrue(out["ready"], out["blockers"])

    def test_dependency_on_missing_package_named_in_blockers(self):
        self._json(run_cli(
            ["package", "create", "proj-a", "tiling",
             "--name", "Tiling", "--scope", "tiles",
             "--depends-on", "ghost-package"], self.store))
        out = self._json(run_cli(
            ["package", "readiness", "proj-a", "tiling"], self.store))
        self.assertFalse(out["ready"])
        self.assertTrue(any("ghost-package" in b for b in out["blockers"]))


if __name__ == "__main__":
    unittest.main()
