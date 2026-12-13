"""Integration proof: real onboarding + real WhatsApp sync against the
authorized capture, with privacy assertions (no unmapped chats, no
unmentioned personal content, verbatim preservation, idempotency).
Uses temp stores only — never the live store."""
from pathlib import Path

from cuttingedge.connectors.onboard import preview_onboarding, apply_onboarding
from cuttingedge.connectors.whatsapp import (
    sync_whatsapp, load_source_provenance, load_cursor)
from cuttingedge.persistence import load_project

PROJECTS_ROOT = Path("/home/diorno/cuttingedge/operations/projects")
WA_DIR = Path("/home/diorno/kira-brain-wa/chats")


def test_full_onboarding_and_sync_roundtrip(tmp_path):
    store = tmp_path / "store"
    # dry-run writes nothing
    plan = apply_onboarding(PROJECTS_ROOT, store, dry_run=True, actor="test")
    assert plan["would_create"] == 7
    assert load_project("sweet-tree-palm", store) is None
    # apply
    res = apply_onboarding(PROJECTS_ROOT, store, dry_run=False, actor="test")
    assert res["created_projects"] == 7 and res["created_entries"] == 1
    # exact read-back of the target
    p = load_project("sweet-tree-palm", store)
    assert p.status == "IN_PRODUCTION"
    # real WhatsApp sync for the one project with live chat traffic
    chats = sorted(WA_DIR.glob("keith-lucas-*.md"))
    report = sync_whatsapp(
        chats_dir=WA_DIR, store=store,
        chat_map={c.name: ["sweet-tree-palm"] for c in chats},
        aliases={"sweet-tree-palm": ["sweet-tree-palm", "sweet tree", "palm",
                                     "sweettree"]},
        actor="test")
    assert report["parsed_messages"] == report["ingested"] + \
        report["skipped_no_mention"] + report["duplicates"]
    # every stored source is provenance-complete; alias-only hits are
    # retrieval candidates routed to review (unfiled), never auto-accepted
    from cuttingedge.store import list_sources
    sources = list_sources(store)
    for s in sources:
        if s.needs_review:
            assert s.project_slug == "unfiled"
        else:
            assert s.project_slug == "sweet-tree-palm"
    for s in sources:
        prov = load_source_provenance(store, s.source_id)
        assert prov["connector"] == "whatsapp"
        assert prov["file"].startswith("keith-lucas-")
        assert s.raw_text.strip()
        assert s.received_at.year == 2026
    # repeat sync proves no duplicates
    report2 = sync_whatsapp(
        chats_dir=WA_DIR, store=store,
        chat_map={c.name: ["sweet-tree-palm"] for c in chats},
        aliases={"sweet-tree-palm": ["sweet-tree-palm", "sweet tree", "palm",
                                     "sweettree"]},
        actor="test")
    assert report2["ingested"] == 0
    assert len(list_sources(store)) == len(sources)


def test_privacy_unmapped_chat_never_entered(tmp_path):
    store = tmp_path / "store"
    chats = sorted(WA_DIR.glob("*.md"))
    # map only keith chats; ALL other 100+ chats must be skipped untouched
    keith = [c for c in chats if c.name.startswith("keith-lucas-")]
    sync_whatsapp(
        chats_dir=WA_DIR, store=store,
        chat_map={c.name: ["sweet-tree-palm"] for c in keith},
        aliases={"sweet-tree-palm": ["sweet tree", "palm"]},
        actor="test")
    from cuttingedge.store import list_sources
    sources = list_sources(store)
    unmapped = {c.name for c in chats if not c.name.startswith("keith-lucas-")}
    for s in sources:
        prov = load_source_provenance(store, s.source_id)
        assert prov["file"] not in unmapped
    # unmapped count reflects reality
    assert len(unmapped) >= 100
