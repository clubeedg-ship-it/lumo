"""RED tests for the standards-based .eml email input adapter.

Email account access is NOT available; this adapter reads actual .eml files
(a mail-client export) — a real standards-based input, clearly labelled
fixture/export-backed, not a live mailbox fetch.
"""
import mailbox
from email.message import EmailMessage
from pathlib import Path

import pytest

from cuttingedge.connectors.email import parse_eml, sync_email


def _eml_bytes(subject, frm, date, body):
    m = EmailMessage()
    m["From"] = frm
    m["To"] = "otto@cuttingedge.world"
    m["Subject"] = subject
    m["Date"] = date
    m.set_content(body)
    return m.as_bytes()


def test_parse_eml_extracts_fields(tmp_path):
    p = tmp_path / "a.eml"
    p.write_bytes(_eml_bytes(
        "Bar canopy quote request", "Keith <keith@example.com>",
        "Tue, 01 Sep 2026 10:00:00 +0000",
        "Update on the bar-led-canopy LED run: need feasibility answer."))
    rec = parse_eml(p)
    assert rec.subject == "Bar canopy quote request"
    assert rec.originator == "Keith <keith@example.com>"
    assert rec.received_at is not None
    assert rec.text.strip().startswith("Update on the bar-led-canopy")


def test_sync_email_routes_and_reviews(tmp_path):
    src = tmp_path / "mail"
    src.mkdir()
    (src / "a.eml").write_bytes(_eml_bytes(
        "palm", "Keith <k@x.com>", "Tue, 01 Sep 2026 10:00:00 +0000",
        "sweet-tree-palm: branch 1 done"))
    (src / "b.eml").write_bytes(_eml_bytes(
        "misc", "Someone <s@x.com>", "Tue, 01 Sep 2026 11:00:00 +0000",
        "no project mentioned here"))
    store = tmp_path / "store"
    from cuttingedge.persistence import save_project
    from cuttingedge.models import Project
    save_project(Project("sweet-tree-palm", "Sweet Tree Palm", "IN_PRODUCTION", "EUR"),
                 store, actor="test")
    report = sync_email(mail_dir=src, store=store, actor="test")
    from cuttingedge.store import list_sources
    sources = list_sources(store)
    assert len(sources) == 2
    routed = [s for s in sources if s.project_slug == "sweet-tree-palm"]
    assert len(routed) == 1 and not routed[0].needs_review
    review = [s for s in sources if s.needs_review]
    assert len(review) == 1
    assert report["ingested"] == 2


def test_sync_email_idempotent(tmp_path):
    src = tmp_path / "mail"
    src.mkdir()
    (src / "a.eml").write_bytes(_eml_bytes(
        "s", "f@x.com", "Tue, 01 Sep 2026 10:00:00 +0000", "sweet-tree-palm go"))
    store = tmp_path / "store"
    r1 = sync_email(mail_dir=src, store=store, actor="test")
    r2 = sync_email(mail_dir=src, store=store, actor="test")
    assert r1["ingested"] == 1 and r2["ingested"] == 0 and r2["duplicates"] == 1
    from cuttingedge.store import list_sources
    assert len(list_sources(store)) == 1


def test_sync_email_strict_filter(tmp_path):
    src = tmp_path / "mail"
    src.mkdir()
    (src / "private.eml").write_bytes(_eml_bytes(
        "personal", "x@x.com", "Tue, 01 Sep 2026 10:00:00 +0000", "private"))
    (src / "work.eml").write_bytes(_eml_bytes(
        "work", "k@x.com", "Tue, 01 Sep 2026 10:00:00 +0000",
        "bar-led-canopy feasibility"))
    store = tmp_path / "store"
    report = sync_email(mail_dir=src, store=store, include=["work.eml"],
                        actor="test")
    assert report["skipped_filtered"] == 1 and report["ingested"] == 1
    from cuttingedge.store import list_sources
    assert all(s.raw_text != "private" for s in list_sources(store))


def test_sync_email_bounds_and_deterministic_ids(tmp_path):
    src = tmp_path / "mail"
    src.mkdir()
    for i in range(3):
        (src / f"m{i}.eml").write_bytes(_eml_bytes(
            f"s{i}", "f@x.com", "Tue, 0%d Sep 2026 10:00:00 +0000" % (i + 1),
            "sweet-tree-palm msg %d" % i))
    store = tmp_path / "store"
    kw = dict(mail_dir=src, store=store, actor="test")
    r1 = sync_email(**kw, max_messages=1)
    assert r1["ingested"] == 1
    r2 = sync_email(**kw)
    assert r2["ingested"] == 2
    from cuttingedge.store import list_sources
    ids = [s.source_id for s in list_sources(store)]
    assert len(set(ids)) == 3 and all("/" not in i and ".." not in i for i in ids)
