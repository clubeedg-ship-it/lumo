"""RED: rescan re-walks already-processed chats (e.g. after adding aliases)
without duplicating anything — fingerprints dedupe, cursor is rebuilt."""
import pytest

from cuttingedge.connectors.whatsapp import sync_whatsapp

SAMPLE = """# WhatsApp — Keith Lucas — part 06

- chat_id: `34166565503086@lid`
- type: direct
- messages: 2
- span: 2026-09-01
- source: wacrawl

---

## 2026-09-01

- **Otto** 11:30 — sweet tree stays on track this week
- **Keith Lucas** 11:31 — unrelated chat about dinner
"""


def test_rescan_picks_up_messages_after_alias_added(tmp_path):
    src = tmp_path / "chats"
    src.mkdir()
    (src / "k.md").write_text(SAMPLE)
    store = tmp_path / "store"
    kw = dict(chats_dir=src, store=store,
              chat_map={"k.md": ["sweet-tree-palm"]}, actor="test")
    r1 = sync_whatsapp(**kw)  # no aliases: nothing matches the slug
    assert r1["ingested"] == 0
    r2 = sync_whatsapp(**kw, aliases={"sweet-tree-palm": ["sweet tree"]},
                       rescan=True)
    assert r2["ingested"] == 1
    r3 = sync_whatsapp(**kw, aliases={"sweet-tree-palm": ["sweet tree"]},
                       rescan=True)
    assert r3["ingested"] == 0 and r3["duplicates"] == 1
    from cuttingedge.store import list_sources
    assert len(list_sources(store)) == 1
    from cuttingedge.connectors.whatsapp import load_cursor
    assert load_cursor(store)["chats"]["k.md"]["processed"] == 2
