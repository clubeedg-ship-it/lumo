"""Contextual source intake (RED tests, written before implementation).

Regression seed: real message wa-keith-lucas-f2f007ab8e-p-00141,
2026-09-13T11:31, keith lucas:
  "Let’s focus on jobs we have and palm tree also they’ve paid for sample
   and design of burger / jan Evertsen"
It was stored accepted, single-project sweet-tree-palm, needs_review=False.
Rules proven here:
  - an alias match is a RETRIEVAL CANDIDATE, never proof of resolution
    (only an exact slug mention resolves without review)
  - multi-candidate messages route to review with all candidates kept
  - thread context is captured as raw evidence spans around anchors,
    bounded, with exact refs/timestamps; neighbors are NOT dumped into
    project source records
  - reprocessing with changed alias maps re-routes existing sources
    (needs_review/candidates) WITHOUT touching raw_text, no duplicates
  - reviewed resolutions are recorded with audit actor + source
  - replay idempotency: same input twice never creates duplicate spans
"""
from datetime import datetime

from cuttingedge.connectors.whatsapp import sync_whatsapp
from cuttingedge.connectors.contextual import (
    load_context_span, list_context_spans, save_reviewed_resolution,
)

PAGE = """# WhatsApp — keith lucas — part 07 (2026-09-13 → 2026-09-13)

- chat_id: `34166565503086@lid`
- type: direct
- messages: 6
- span: 2026-09-13
- source: wacrawl (whatsapp/otto)

---

## 2026-09-13

- **keith lucas** 11:25 — At bus stop
- **Otto** 11:29 — But focus sweet tree and burger
- **keith lucas** 11:31 — Let’s focus on jobs we have and palm tree also they’ve paid for sample and design of burger / jan Evertsen
- **Otto** 11:31 — Yes
- **keith lucas** 11:43 — Sweet tree is money / burger money / jan van Evertstraat is design / cad draughts work draughts menu screen interiors
- **keith lucas** 12:01 — unrelated personal line
"""

ALIASES = {
    "sweet-tree-palm": ["sweet-tree-palm", "sweet tree", "palm"],
    "hamburger-location": ["hamburger-location", "burger"],
}


def _sync_kwargs(src):
    return dict(
        chats_dir=src, store=None,  # store set per test
        chat_map={"keith-p07.md": ["sweet-tree-palm", "hamburger-location"]},
        aliases=ALIASES, actor="test",
        context_before=2, context_after=2)


def _run(tmp_path):
    src = tmp_path / "chats"
    src.mkdir(exist_ok=True)
    (src / "keith-p07.md").write_text(PAGE)
    store = tmp_path / "store"
    kw = _sync_kwargs(src)
    kw["store"] = store
    return sync_whatsapp(**kw), store


def test_alias_only_match_is_retrieval_candidate_not_resolution(tmp_path):
    """The regression: the exact seed text must NOT be accepted single-project."""
    _, store = _run(tmp_path)
    from cuttingedge.store import list_sources
    recs = list_sources(store)
    seed = [r for r in recs if "palm tree also" in r.raw_text]
    assert len(seed) == 1
    s = seed[0]
    assert s.raw_text == ("Let’s focus on jobs we have and palm tree also "
                          "they’ve paid for sample and design of burger / jan Evertsen")
    assert s.needs_review is True
    assert sorted(s.resolved_project_slugs) == [
        "hamburger-location", "sweet-tree-palm"]


def test_context_span_captures_bounded_raw_window(tmp_path):
    """Neighbors retained as raw evidence with exact refs; not project sources."""
    _, store = _run(tmp_path)
    from cuttingedge.store import list_sources
    recs = list_sources(store)
    seed = [r for r in recs if "palm tree also" in r.raw_text][0]
    spans = [s for s in list_context_spans(store)
             if s["anchor_source_id"] == seed.source_id]
    assert len(spans) == 1
    span = spans[0]
    texts = [m["text"] for m in span["window"]]
    assert "At bus stop" in texts          # neighbor before
    assert "But focus sweet tree and burger" in texts
    assert "Yes" in texts                  # neighbor after
    assert span["window"][0]["received_at"] == datetime(2026, 9, 13, 11, 25).isoformat()
    assert span["chat_file"] == "keith-p07.md"
    assert span["chat_id"] == "34166565503086@lid"
    # raw verbatim, exact quote preserved in span
    assert any("palm tree also" in m["text"] for m in span["window"])
    # loaded span round-trips
    assert load_context_span(store, span["span_id"])["span_id"] == span["span_id"]
    # neighbors are not dumped into project source records
    assert not any(r.raw_text == "At bus stop" for r in recs)
    assert not any(r.raw_text == "unrelated personal line" for r in recs)


def test_unrelated_messages_never_stored_and_not_all_span_marked_accepted(tmp_path):
    _, store = _run(tmp_path)
    from cuttingedge.store import list_sources
    recs = list_sources(store)
    assert all(r.channel == "whatsapp" for r in recs)
    # only anchor mentions are sources
    assert len(recs) == 3  # 11:29 (sweet tree+burger), 11:31, 11:43
    assert all(r.needs_review for r in recs)


def test_replay_idempotent_no_duplicate_sources_or_spans(tmp_path):
    r1, store = _run(tmp_path)
    r2, _ = _run(tmp_path)
    assert r2["ingested"] == 0
    from cuttingedge.store import list_sources
    assert len(list_sources(store)) == r1["ingested"]
    assert len(list_context_spans(store)) == r1["context_spans"]
    seed = [r for r in list_sources(store) if "palm tree also" in r.raw_text]
    assert len(seed) == 1  # no duplicate of the same source


def test_reprocessing_with_changed_map_reroutes_without_touching_raw(tmp_path):
    """Aliases change -> same source now needs review, raw_text untouched."""
    src = tmp_path / "chats"
    src.mkdir()
    (src / "keith-p07.md").write_text(PAGE)
    store = tmp_path / "store"
    kw = _sync_kwargs(src)
    kw["store"] = store
    kw["aliases"] = {"sweet-tree-palm": ["sweet-tree-palm", "sweet tree", "palm"]}
    sync_whatsapp(**kw)  # first pass: no burger alias configured yet
    from cuttingedge.store import list_sources
    before = [r for r in list_sources(store) if "palm tree also" in r.raw_text][0]
    assert before.needs_review is True  # alias-only even single candidate
    assert before.resolved_project_slugs == ["sweet-tree-palm"]

    kw["aliases"] = ALIASES  # map changed: burger alias added
    kw["rescan"] = True
    r2 = sync_whatsapp(**kw)
    after = [r for r in list_sources(store) if "palm tree also" in r.raw_text]
    assert len(after) == 1
    a = after[0]
    assert a.raw_text == before.raw_text
    assert a.received_at == before.received_at
    assert a.created_at == before.created_at
    assert sorted(a.resolved_project_slugs) == [
        "hamburger-location", "sweet-tree-palm"]
    assert a.needs_review is True
    assert r2["rerouted"] >= 1
    # audit trail records the re-route with actor
    from cuttingedge.persistence import get_audit_trail
    trail = get_audit_trail("source", a.source_id, store)
    assert any(t["action"] == "re-route" for t in trail)
    assert any(t["action"] == "re-route" and t["actor"] == "test" for t in trail)


def test_exact_slug_mention_still_resolves_without_review(tmp_path):
    src = tmp_path / "chats"
    src.mkdir()
    (src / "keith-p07.md").write_text(PAGE.replace(
        "unrelated personal line", "hamburger-location got the go"))
    store = tmp_path / "store"
    kw = _sync_kwargs(src)
    kw["store"] = store
    sync_whatsapp(**kw)
    from cuttingedge.store import list_sources
    recs = [r for r in list_sources(store)
            if r.raw_text == "hamburger-location got the go"]
    assert len(recs) == 1 and recs[0].needs_review is False


def test_reviewed_resolution_recorded_with_audit(tmp_path):
    _, store = _run(tmp_path)
    from cuttingedge.store import list_sources
    seed = [r for r in list_sources(store) if "palm tree also" in r.raw_text][0]
    out = save_reviewed_resolution(
        store, seed.source_id, projects=["sweet-tree-palm"],
        by="otto", note="palm tree = sweet-tree-palm; burger ambiguous",
        actor="otto")
    assert out["resolved_project_slugs"] == ["sweet-tree-palm"]
    assert out["needs_review"] is False
    from cuttingedge.persistence import get_audit_trail
    trail = get_audit_trail("source", seed.source_id, store)
    last = trail[-1]
    assert last["action"] == "review-resolve"
    assert last["actor"] == "otto"
    assert "review" in (last.get("source") or "")


def test_reviewed_resolution_requires_explicit_actor(tmp_path):
    _, store = _run(tmp_path)
    from cuttingedge.store import list_sources
    seed = [r for r in list_sources(store) if "palm tree also" in r.raw_text][0]
    import pytest
    with pytest.raises(ValueError):
        save_reviewed_resolution(store, seed.source_id,
                                 projects=["sweet-tree-palm"], by="", actor="cli")


def test_context_window_uses_absolute_page_index_not_batch_offset(tmp_path):
    """Live-exercise regression: with a cursor offset, windows were indexed
    relative to the batch, so anchors carried neighbors of the WRONG
    messages. The anchor itself must sit inside its own window."""
    src = tmp_path / "chats"
    src.mkdir()
    (src / "keith-p07.md").write_text(PAGE)
    store = tmp_path / "store"
    kw = _sync_kwargs(src)
    kw["store"] = store
    sync_whatsapp(**kw, max_messages=2)  # partial batch first (cursor set)
    sync_whatsapp(**kw)                  # resumed batch ingests the seed
    from cuttingedge.connectors.contextual import list_context_spans
    seed = [s for s in list_context_spans(store)
            if "palm tree also" in s["anchor_text"]]
    assert len(seed) == 1
    anchors = [m for m in seed[0]["window"] if m["is_anchor"]]
    assert len(anchors) == 1
    assert "palm tree also" in anchors[0]["text"]  # anchor is its own anchor
