"""RED tests for additive real-project onboarding.

Seven actual project.yaml records -> live store, additive, dry-run first,
legacy ledger aggregates recorded as source-backed LEGACY entries (not
inferred revenue/incurred/cash transactions). Missing costs stay unknown.
Apply is explicit, idempotent (repeat = no duplicates), read back exact.
"""
import json
from pathlib import Path

import pytest

from cuttingedge.connectors.onboard import preview_onboarding, apply_onboarding

PROJECTS_ROOT = Path("/home/diorno/cuttingedge/operations/projects")
EXPECTED = [
    "bar-led-canopy", "beurspassage-cake-shop", "foodhall-rubbish-trolleys",
    "hamburger-location", "jan-evertsenstraat-94", "jieling-foodhall-unit",
    "sweet-tree-palm",
]


def test_preview_reads_all_seven_real_records():
    out = preview_onboarding(PROJECTS_ROOT)
    assert sorted(out["projects"]) == EXPECTED
    p = out["projects"]["sweet-tree-palm"]
    assert p["status"] == "IN_PRODUCTION"
    assert p["legacy"]["total"] == "4300"
    assert p["legacy"]["paid"] == "750"
    assert p["legacy"]["owed"] == "3550"
    assert out["projects"]["bar-led-canopy"]["legacy"]["total"] is None


def test_apply_creates_projects_and_legacy_entries_once(tmp_path):
    store = tmp_path / "store"
    plan = apply_onboarding(PROJECTS_ROOT, store, dry_run=True, actor="test")
    assert plan["dry_run"] is True and plan["would_create"] == 7
    from cuttingedge.persistence import load_project
    assert load_project("sweet-tree-palm", store) is None  # nothing written

    res = apply_onboarding(PROJECTS_ROOT, store, dry_run=False, actor="test")
    assert res["created_projects"] == 7
    assert res["created_entries"] == 1  # only sweet-tree-palm has real paid 750
    # read back exact target
    from cuttingedge.models import VALID_STATUSES
    p = load_project("sweet-tree-palm", store)
    assert p is not None and p.status == "IN_PRODUCTION" and p.currency == "EUR"
    from cuttingedge.store import list_entities
    entries = list_entities("entry", store)
    paid = [e for e in entries if e.direction == "REVENUE"]
    assert len(paid) == 1 and str(paid[0].amount) == "750"
    assert paid[0].description.startswith("LEGACY")  # source-backed legacy label
    assert paid[0].related_id and "project.yaml" in paid[0].related_id
    # incomplete: legacy aggregate is not recognized revenue
    assert paid[0].incomplete is True


def test_apply_idempotent_repeat_no_duplicates(tmp_path):
    store = tmp_path / "store"
    apply_onboarding(PROJECTS_ROOT, store, dry_run=False, actor="test")
    res2 = apply_onboarding(PROJECTS_ROOT, store, dry_run=False, actor="test")
    assert res2["created_projects"] == 0 and res2["created_entries"] == 0
    from cuttingedge.store import list_entities
    from cuttingedge.persistence import load_project
    assert len([load_project(s, store) for s in EXPECTED]) == 7
    assert all(load_project(s, store) is not None for s in EXPECTED)
    assert len(list_entities("entry", store)) == 1


def test_apply_records_provenance_and_is_exact(tmp_path):
    store = tmp_path / "store"
    apply_onboarding(PROJECTS_ROOT, store, dry_run=False, actor="test")
    from cuttingedge.persistence import load_project
    p = load_project("hamburger-location", store)
    assert p.name  # from yaml
    prov = json.loads((store / "onboarding" / "hamburger-location.json").read_text())
    assert prov["source"].endswith("projects/hamburger-location/project.yaml")
    assert prov["provenance"] == "project.yaml onboarding import"


def test_status_mapping_preserved(tmp_path):
    store = tmp_path / "store"
    apply_onboarding(PROJECTS_ROOT, store, dry_run=False, actor="test")
    from cuttingedge.persistence import load_project
    assert load_project("jan-evertsenstraat-94", store).status == "PARKED"
    assert load_project("bar-led-canopy", store).status == "SCOPED"
    assert load_project("beurspassage-cake-shop", store).status == "LEAD"


def test_legacy_null_totals_never_become_zero(tmp_path):
    store = tmp_path / "store"
    apply_onboarding(PROJECTS_ROOT, store, dry_run=False, actor="test")
    from cuttingedge.store import list_entities
    entries = list_entities("entry", store)
    # exactly one entry (the real 750 paid); no zero-invented entries
    assert len(entries) == 1
    assert all(str(e.amount) != "0" for e in entries)
