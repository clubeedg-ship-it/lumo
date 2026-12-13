"""Tests for the WhatsApp live-source connector (mention-only ingestion).

Reads the authorized local capture /home/diorno/kira-brain-wa (wacrawl
markdown pages). Read-only over the source; writes only to a temp store.
"""
import json
from datetime import datetime
from pathlib import Path

import pytest

from cuttingedge.connectors.whatsapp import (
    parse_chat_page, sync_whatsapp, load_cursor, load_source_provenance,
    CursorCorruptError, WhatsAppMessage,
)

WA_DIR = Path("/home/diorno/kira-brain-wa/chats")

SAMPLE = """# WhatsApp — Keith Lucas — part 06 (2026-09-01 → 2026-09-04)

- chat_id: `34166565503086@lid`
- type: direct
- messages: 3
- span: 2026-09-01 → 2026-09-04
- source: wacrawl (whatsapp/otto)

---

## 2026-09-01

- **Keith Lucas** 11:26 — The palm branches need 5 segments each
- **Otto** 11:30 — copy that, sweet-tree-palm stays on track
- **Keith Lucas** 11:31 — _[type_59]_

## 2026-09-02

- **Keith Lucas** 09:15 — sending the westermarkt sizes tomorrow
"""


def test_parse_chat_page_metadata_and_messages():
    page = parse_chat_page(SAMPLE, filename="keith-p06.md")
    assert page.chat_id == "34166565503086@lid"
    assert page.originator == "Keith Lucas"
    assert len(page.messages) == 4
    m = page.messages[0]
    assert isinstance(m, WhatsAppMessage)
    assert m.text == "The palm branches need 5 segments each"
    assert m.sender == "Keith Lucas"
    assert m.received_at == datetime(2026, 9, 1, 11, 26)
    # media-only message preserved verbatim
    assert page.messages[2].text == "_[type_59]_"


def test_parse_rejects_unrecognized_page():
    with pytest.raises(ValueError):
        parse_chat_page("not a chat page", filename="x.md")


def test_sync_ingests_only_project_mentioning_messages(tmp_path):
    src = tmp_path / "chats"
    src.mkdir()
    (src / "keith-p06.md").write_text(SAMPLE)
    store = tmp_path / "store"
    report = sync_whatsapp(
        chats_dir=src, store=store,
        chat_map={"keith-p06.md": ["sweet-tree-palm"]},
        actor="test")
    assert report["ingested"] == 1
    assert report["skipped_no_mention"] == 3
    from cuttingedge.store import list_sources
    sources = list_sources(store)
    assert len(sources) == 1
    s = sources[0]
    assert s.project_slug == "sweet-tree-palm"
    assert not s.needs_review
    # provenance: exact file + verbatim text + source time
    assert s.raw_text == "copy that, sweet-tree-palm stays on track"
    assert s.received_at == datetime(2026, 9, 1, 11, 30)
    prov = load_source_provenance(store, s.source_id)
    assert prov["file"] == "keith-p06.md"
    assert prov["chat_id"] == "34166565503086@lid"


def test_multi_project_mention_routes_to_review(tmp_path):
    src = tmp_path / "chats"
    src.mkdir()
    (src / "k.md").write_text(SAMPLE.replace(
        "copy that, sweet-tree-palm stays on track",
        "sweet-tree-palm and bar-led-canopy both need attention"))
    store = tmp_path / "store"
    report = sync_whatsapp(
        chats_dir=src, store=store,
        chat_map={"k.md": ["sweet-tree-palm", "bar-led-canopy"]},
        actor="test")
    from cuttingedge.store import list_sources
    sources = list_sources(store)
    assert len(sources) == 1 and sources[0].needs_review
    assert sorted(sources[0].resolved_project_slugs) == [
        "bar-led-canopy", "sweet-tree-palm"]


def test_sync_is_idempotent_repeat_proves_no_duplicates(tmp_path):
    src = tmp_path / "chats"
    src.mkdir()
    (src / "keith-p06.md").write_text(SAMPLE)
    store = tmp_path / "store"
    kw = dict(chats_dir=src, store=store,
              chat_map={"keith-p06.md": ["sweet-tree-palm"]}, actor="test")
    r1 = sync_whatsapp(**kw)
    r2 = sync_whatsapp(**kw)
    assert r1["ingested"] == 1
    assert r2["ingested"] == 0
    from cuttingedge.store import list_sources
    assert len(list_sources(store)) == 1


def test_sync_strict_chat_filter_never_imports_unmapped_chats(tmp_path):
    src = tmp_path / "chats"
    src.mkdir()
    (src / "keith-p06.md").write_text(SAMPLE)
    (src / "personal.md").write_text(
        "# WhatsApp — Person\n\n- chat_id: `999@lid`\n- type: direct\n"
        "- messages: 1\n- span: 2026-09-01\n- source: wacrawl\n\n---\n\n"
        "## 2026-09-01\n\n- **Person** 10:00 — sweet-tree-palm totally private\n")
    store = tmp_path / "store"
    report = sync_whatsapp(chats_dir=src, store=store,
                           chat_map={"keith-p06.md": ["sweet-tree-palm"]},
                           actor="test")
    from cuttingedge.store import list_sources
    sources = list_sources(store)
    assert all(load_source_provenance(store, s.source_id).get("chat_id")
               != "999@lid" for s in sources)
    assert report["skipped_unmapped"] == 1


def test_sync_batch_bound_and_cursor_resume(tmp_path):
    src = tmp_path / "chats"
    src.mkdir()
    (src / "keith-p06.md").write_text(SAMPLE)
    store = tmp_path / "store"
    kw = dict(chats_dir=src, store=store,
              chat_map={"keith-p06.md": ["sweet-tree-palm"]}, actor="test")
    r1 = sync_whatsapp(**kw, max_messages=2)
    assert r1["ingested"] == 1
    r2 = sync_whatsapp(**kw)
    assert r2["ingested"] == 0
    from cuttingedge.store import list_sources
    assert len(list_sources(store)) == 1
    cursor = load_cursor(store)
    assert cursor["chats"]["keith-p06.md"]["processed"] == 4


def test_corrupt_cursor_is_refused_not_silently_reset(tmp_path):
    src = tmp_path / "chats"
    src.mkdir()
    (src / "keith-p06.md").write_text(SAMPLE)
    store = tmp_path / "store"
    sync_whatsapp(chats_dir=src, store=store,
                  chat_map={"keith-p06.md": ["sweet-tree-palm"]}, actor="test")
    (store / "connectors" / "whatsapp.json").write_text("{corrupt")
    with pytest.raises(CursorCorruptError):
        sync_whatsapp(chats_dir=src, store=store,
                      chat_map={"keith-p06.md": ["sweet-tree-palm"]},
                      actor="test")


def test_cursor_invalid_when_file_shrank(tmp_path):
    src = tmp_path / "chats"
    src.mkdir()
    page = src / "keith-p06.md"
    page.write_text(SAMPLE)
    store = tmp_path / "store"
    sync_whatsapp(chats_dir=src, store=store,
                  chat_map={"keith-p06.md": ["sweet-tree-palm"]}, actor="test")
    page.write_text("# WhatsApp — Keith Lucas\n\n- chat_id: `34166565503086@lid`\n"
                    "- messages: 0\n- span: x\n- source: wacrawl\n\n---\n")
    with pytest.raises(CursorCorruptError):
        sync_whatsapp(chats_dir=src, store=store,
                      chat_map={"keith-p06.md": ["sweet-tree-palm"]},
                      actor="test")


def test_live_source_real_page_parses_and_syncs(tmp_path):
    """Integration against the REAL authorized capture: one real page parsed
    and synced into a temp store, read back with verbatim text + timestamps."""
    real = sorted(WA_DIR.glob("keith-lucas-*.md"))
    assert real, "authorized WhatsApp capture missing"
    store = tmp_path / "store"
    report = sync_whatsapp(
        chats_dir=WA_DIR, store=store,
        chat_map={real[0].name: ["sweet-tree-palm"]}, actor="test")
    assert report["ingested"] + report["skipped_no_mention"] == \
        report["parsed_messages"]
    from cuttingedge.store import list_sources
    sources = list_sources(store)
    assert len(sources) == report["ingested"]
    for s in sources:
        assert s.channel == "whatsapp"
        assert s.raw_text  # verbatim non-empty
        assert isinstance(s.received_at, datetime)
        assert load_source_provenance(store, s.source_id)["file"] == real[0].name


def test_source_id_deterministic_and_safe(tmp_path):
    src = tmp_path / "chats"
    src.mkdir()
    (src / "keith-p06.md").write_text(SAMPLE)
    store = tmp_path / "store"
    kw = dict(chats_dir=src, store=store,
              chat_map={"keith-p06.md": ["sweet-tree-palm"]}, actor="test")
    sync_whatsapp(**kw)
    from cuttingedge.store import list_sources
    ids = [s.source_id for s in list_sources(store)]
    for i in ids:
        assert "/" not in i and ".." not in i
    store2 = tmp_path / "store2"
    sync_whatsapp(chats_dir=src, store=store2,
                  chat_map={"keith-p06.md": ["sweet-tree-palm"]}, actor="test")
    from cuttingedge.store import list_sources as ls
    assert sorted(i.source_id for i in ls(store2)) == sorted(ids)


def test_wrong_project_contamination_blocked(tmp_path):
    src = tmp_path / "chats"
    src.mkdir()
    (src / "keith-p06.md").write_text(SAMPLE)
    store = tmp_path / "store"
    with pytest.raises(ValueError, match="invalid project"):
        sync_whatsapp(chats_dir=src, store=store,
                      chat_map={"keith-p06.md": ["../escape"]}, actor="test")
