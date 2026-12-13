"""Contract regression: readiness/apply evidence must be REAL framework
evidence records — existing ids, linked to the right project (and, where
relevant, right package and artifact kind/revision). Arbitrary strings are
refused. A FAIL check is replaced only by a later PASS that itself
satisfies the evidence-link rules. Service-only explicit N/A stays
supported. Generic put / entity constructors cannot bypass the checks.
"""
import json
import os
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

REPO = Path("/home/diorno/cuttingedge/operations")


def run_cli(args, store):
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(REPO)}
    env.update({k: v for k, v in os.environ.items()
                if k.startswith(("LC_", "LANG"))})
    return subprocess.run(
        [str(REPO / ".venv/bin/python"), "-m", "cuttingedge.cli"] + args
        + ["--store", str(store)],
        capture_output=True, text=True, env=env, cwd=str(REPO))


def _mk_project(store, slug="proj-a"):
    p = run_cli(["project", "create", slug, "--name", slug], store)
    assert p.returncode == 0, p.stderr


def _mk_pkg(store, slug="proj-a", pkg="counter"):
    p = run_cli(["package", "create", slug, pkg, "--name", pkg,
                 "--scope", "s", "--requirement", "drawing",
                 "--requirement", "materials"], store)
    assert p.returncode == 0, p.stderr


def _mk_evidence(store, eid, slug="proj-a", kind="DOCUMENT",
                 summary="plan v2 drawing", result=None, reviewer=None):
    args = ["evidence", "add", eid, "--project", slug, "--kind", kind,
            "--summary", summary, "--by", "otto", "--source", "site"]
    if result:
        args += ["--result", result, "--reviewer", reviewer or "otto"]
    p = run_cli(args, store)
    assert p.returncode == 0, p.stderr
    return eid


class TestReqEvidenceLinks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)
        _mk_project(self.store)
        _mk_pkg(self.store)
        self.ev = _mk_evidence(self.store, "ev-plan2",
                               summary="plan v2 drawing")

    def tearDown(self):
        self.tmp.cleanup()

    def _json(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_req_evidence_with_existing_id_accepted(self):
        out = self._json(run_cli(
            ["package", "readiness", "proj-a", "counter"], self.store))
        self.assertFalse(out["ready"])
        p = run_cli(
            ["package", "update", "proj-a", "counter",
             "--req-evidence", f"drawing={self.ev}"], self.store)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = self._json(run_cli(
            ["package", "readiness", "proj-a", "counter"], self.store))
        self.assertTrue(any("materials" in b for b in out["blockers"]))
        self.assertFalse(any("drawing" in b for b in out["blockers"]))

    def test_req_evidence_nonexistent_id_refused(self):
        p = run_cli(
            ["package", "update", "proj-a", "counter",
             "--req-evidence", "drawing=no-such-evidence"], self.store)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("no-such-evidence", p.stderr)

    def test_req_evidence_wrong_project_refused(self):
        run_cli(["project", "create", "proj-b", "--name", "B"], self.store)
        ev_b = _mk_evidence(self.store, "ev-other-proj", slug="proj-b")
        p = run_cli(
            ["package", "update", "proj-a", "counter",
             "--req-evidence", f"drawing={ev_b}"], self.store)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("proj-b", p.stderr)

    def test_create_path_also_validates(self):
        p = run_cli(
            ["package", "create", "proj-a", "bench", "--name", "B",
             "--scope", "s", "--requirement", "drawing",
             "--req-evidence", "drawing=ghost-evidence"], self.store)
        self.assertNotEqual(p.returncode, 0)

    def test_apply_evidence_nonexistent_refused(self):
        run_cli(["change", "create", "ch1", "--project", "proj-a",
                 "--desc", "extra shelf", "--status", "APPROVED",
                 "--price", "250"], self.store)
        p = run_cli(["change", "apply", "ch1", "--applied-evidence",
                     "ghost-evidence"], self.store)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("ghost-evidence", p.stderr)

    def test_apply_evidence_wrong_project_refused(self):
        run_cli(["project", "create", "proj-b", "--name", "B"], self.store)
        ev_b = _mk_evidence(self.store, "ev-b2", slug="proj-b")
        run_cli(["change", "create", "ch2", "--project", "proj-a",
                 "--desc", "extra shelf", "--status", "APPROVED",
                 "--price", "250"], self.store)
        p = run_cli(["change", "apply", "ch2", "--applied-evidence",
                     ev_b], self.store)
        self.assertNotEqual(p.returncode, 0)

    def test_apply_evidence_right_project_accepted(self):
        run_cli(["change", "create", "ch3", "--project", "proj-a",
                 "--desc", "extra shelf", "--status", "APPROVED",
                 "--price", "250"], self.store)
        ev = _mk_evidence(self.store, "ev-applied",
                          summary="scope doc updated")
        out = self._json(run_cli(
            ["change", "apply", "ch3", "--applied-evidence", ev],
            self.store))
        self.assertEqual(out["applied_evidence"], ev)

    def test_generic_save_cannot_bypass(self):
        # direct save_entity/save_package with an arbitrary readiness
        # evidence string must be rejected: constructors re-validate.
        from cuttingedge.persistence import save_package
        from cuttingedge.models import WorkPackage
        pkg = WorkPackage("bypass", "proj-a", "B", "s", "COSTED",
                          readiness_requirements=["drawing"],
                          readiness_evidence={"drawing": "made-up-string"})
        with self.assertRaises(ValueError):
            save_package(pkg, self.store)
        # entity-level evidence save still requires a real project link
        from cuttingedge.entities import Evidence
        ev = Evidence("ev-orphan", "ghost-project", "DOCUMENT", "x",
                      "otto", "site")
        from cuttingedge.store import save_entity
        with self.assertRaises(ValueError):
            save_entity("evidence", ev, self.store)

    def test_fail_replaced_by_later_relevant_pass(self):
        fail = _mk_evidence(self.store, "ev-fail", kind="CHECK",
                            summary="weld check", result="FAIL")
        # PASS BEFORE the fail: not a closure
        early_pass = _mk_evidence(self.store, "ev-early-pass", kind="CHECK",
                                  summary="weld check", result="PASS")
        from cuttingedge.store import load_entity, save_entity
        from cuttingedge.entities import Evidence
        e1 = load_entity("evidence", fail, self.store)
        e1.created_at = datetime(2026, 9, 15, 12, 0)
        save_entity("evidence", e1, self.store)
        e2 = load_entity("evidence", early_pass, self.store)
        e2.created_at = datetime(2026, 9, 15, 10, 0)
        save_entity("evidence", e2, self.store)
        from cuttingedge.gates import _enforce_defect_closure
        from cuttingedge.models import WorkPackage
        holder = WorkPackage("counter", "proj-a", "C", "s", "IN_PROGRESS")
        evs = [load_entity("evidence", x, self.store)
               for x in (fail, early_pass)]
        with self.assertRaises(Exception):
            _enforce_defect_closure(holder, evs, [])
        # later PASS closes it
        later = _mk_evidence(self.store, "ev-later-pass", kind="CHECK",
                             summary="weld check after rework, verified",
                             result="PASS")
        e3 = load_entity("evidence", later, self.store)
        e3.created_at = datetime(2026, 9, 15, 14, 0)
        save_entity("evidence", e3, self.store)
        evs.append(load_entity("evidence", later, self.store))
        _enforce_defect_closure(holder, evs, [])


class TestServiceOnlyNA(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Path(self.tmp.name)
        _mk_project(self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def test_service_only_still_ready(self):
        p = run_cli(["package", "create", "proj-a", "pm",
                     "--name", "PM", "--scope", "m", "--service-only"],
                    self.store)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(run_cli(
            ["package", "readiness", "proj-a", "pm"], self.store).stdout)
        self.assertTrue(out["ready"], out["blockers"])


if __name__ == "__main__":
    unittest.main()
