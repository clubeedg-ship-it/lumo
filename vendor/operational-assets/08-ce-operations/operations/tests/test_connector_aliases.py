"""RED: explicit project aliases for mention matching (real chat language:
'sweet tree', 'palm', 'hamburger' — not the exact slug string)."""
from cuttingedge.connectors.whatsapp import sync_whatsapp, parse_aliases


def test_alias_parsing():
    m = parse_aliases(["sweet-tree-palm=sweet tree|palm", "hamburger-location=hamburger"])
    assert m == {
        "sweet-tree-palm": ["sweet-tree-palm", "sweet tree", "palm"],
        "hamburger-location": ["hamburger-location", "hamburger"],
    }


def test_plain_slugs_still_work():
    m = parse_aliases(["sweet-tree-palm"])
    assert m == {"sweet-tree-palm": ["sweet-tree-palm"]}


def test_alias_match_ingests(tmp_path):
    src = tmp_path / "chats"
    src.mkdir()
    (src / "k.md").write_text(SAMPLE_ALIAS)
    store = tmp_path / "store"
    report = sync_whatsapp(
        chats_dir=src, store=store,
        chat_map={"k.md": ["sweet-tree-palm"]},
        aliases={"sweet-tree-palm": ["sweet-tree-palm", "sweet tree", "palm"]},
        actor="test")
    assert report["ingested"] == 2
    from cuttingedge.store import list_sources
    texts = sorted(s.raw_text for s in list_sources(store))
    assert texts == ["palm sample this week then",
                     "sweet tree stays on track this week"]
    # alias-only matches are retrieval candidates, not proof of resolution
    assert all(s.needs_review for s in list_sources(store))
    assert all(s.project_slug == "unfiled" for s in list_sources(store))


def test_alias_whole_word_not_substring(tmp_path):
    """'palmtree' ≠ 'palm x'; but substring inside words must not fire
    (e.g. 'palmolive' should not match alias 'palm')."""
    src = tmp_path / "chats"
    src.mkdir()
    (src / "k.md").write_text(SAMPLE.replace(
        "copy that, sweet-tree-palm stays on track",
        "I bought palmolive soap"))
    store = tmp_path / "store"
    report = sync_whatsapp(
        chats_dir=src, store=store,
        chat_map={"keith-p06.md": ["sweet-tree-palm"]},
        aliases={"sweet-tree-palm": ["sweet-tree-palm", "sweet tree", "palm"]},
        actor="test")
    assert report["ingested"] == 0


SAMPLE_ALIAS = """# WhatsApp — Keith Lucas — part 06

- chat_id: `34166565503086@lid`
- type: direct
- messages: 2
- span: 2026-09-01
- source: wacrawl

---

## 2026-09-01

- **Otto** 11:30 — sweet tree stays on track this week
- **Keith Lucas** 11:31 — palm sample this week then
"""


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
