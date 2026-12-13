"""RED tests: CLI surface for connector sync + onboarding."""
import json
import subprocess
import sys
from pathlib import Path

PY = "/home/diorno/cuttingedge/operations/.venv/bin/python"
ROOT = "/home/diorno/cuttingedge/operations"


def run(*args):
    r = subprocess.run([PY, "-m", "cuttingedge.cli", *args],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_cli_onboard_dry_run_then_apply(tmp_path):
    store = tmp_path / "store"
    out = run("--store", str(store), "onboard", "--projects-root",
              f"{ROOT}/projects", "--dry-run")
    assert out["dry_run"] is True and out["would_create"] == 7
    out = run("--store", str(store), "onboard", "--projects-root",
              f"{ROOT}/projects", "--apply")
    assert out["created_projects"] == 7
    # repeat proves no duplicates
    out = run("--store", str(store), "onboard", "--projects-root",
              f"{ROOT}/projects", "--apply")
    assert out["created_projects"] == 0 and out["created_entries"] == 0


def test_cli_whatsapp_sync_real_capture(tmp_path):
    store = tmp_path / "store"
    out = run("--store", str(store), "sync", "whatsapp",
              "--chats-dir", "/home/diorno/kira-brain-wa/chats",
              "--project", "sweet-tree-palm",
              "--chat", "keith-lucas-f2f007ab8e-p08-2026-09-13_2026-09-14.md")
    assert out["ingested"] >= 0 and out["chats"] == [
        "keith-lucas-f2f007ab8e-p08-2026-09-13_2026-09-14.md"]
    # repeat idempotent
    out2 = run("--store", str(store), "sync", "whatsapp",
               "--chats-dir", "/home/diorno/kira-brain-wa/chats",
               "--project", "sweet-tree-palm",
               "--chat", "keith-lucas-f2f007ab8e-p08-2026-09-13_2026-09-14.md")
    assert out2["ingested"] == 0
    out3 = run("--store", str(store), "source", "list")
    assert len(out3) == out["ingested"]


def test_cli_email_sync_dir(tmp_path):
    mail = tmp_path / "mail"
    mail.mkdir()
    from email.message import EmailMessage
    m = EmailMessage()
    m["From"] = "k@x.com"
    m["Subject"] = "s"
    m["Date"] = "Tue, 01 Sep 2026 10:00:00 +0000"
    m.set_content("sweet-tree-palm note")
    (mail / "a.eml").write_bytes(m.as_bytes())
    store = tmp_path / "store"
    from cuttingedge.persistence import save_project
    from cuttingedge.models import Project
    save_project(Project("sweet-tree-palm", "STP", "IN_PRODUCTION", "EUR"),
                 store, actor="t")
    out = run("--store", str(store), "sync", "email", "--mail-dir", str(mail))
    assert out["ingested"] == 1 and out["mode"] == "eml-export"
