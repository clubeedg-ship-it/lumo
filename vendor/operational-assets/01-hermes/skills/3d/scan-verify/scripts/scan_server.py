#!/usr/bin/env python3
"""kira3d scan-serve: Kira scan bundle upload endpoint + automatic job runner (tailnet only, stdlib only).

  kira3d scan-serve [--bind 100.68.94.38] [--port 8790] [--config ~/.config/kira3d/scan-server.json]

HTTP API (bearer token in ~/.config/kira3d/scan-token, mode 600; created on first start):
  POST /scan                 multipart/form-data, field "file" = <project>_<level>_<room>_<UTC>.zip
                             (or a raw application/zip body with header X-Filename) -> {"ok":true,"job_id":...}
  GET  /scan/<job_id>        status + result summary + file links
  GET  /scan/<job_id>/files/<path>   report.md / overlay.png / elevations.pdf / plan_corrected.dxf ...
  GET  /health               {"ok": true} (no auth)
Every bundle is saved to ~/kira3d-jobs/scan-inbox/. Zips dropped there by other means (scp, Taildrop) are
picked up too. Each job runs `kira3d scan-check` (project -> plan via ~/kira3d-jobs/projects.json) and, when walls
fail, a *proposed* corrected DXF (`scan-correct --approve all-fail` into corrected_proposal/, never the source plan).
A short result text is queued in ~/kira3d-jobs/scan-jobs/_notify/pending/ for the Hermes cron notifier.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import mimetypes
import mmap
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOME = Path.home()
CFG_DIR = HOME / ".config" / "kira3d"
DEFAULTS = {
    "bind": "100.68.94.38", "port": 8790,
    "inbox": str(HOME / "kira3d-jobs" / "scan-inbox"),
    "jobs": str(HOME / "kira3d-jobs" / "scan-jobs"),
    "projects": str(HOME / "kira3d-jobs" / "projects.json"),
    "token_file": str(CFG_DIR / "scan-token"),
    "kira3d": str(HOME / "opt" / "bin" / "kira3d"),
    "max_upload_mb": 800, "job_timeout_s": 3600, "poll_inbox_s": 15,
    "public_base": "http://100.68.94.38:8790",
}
NAME_RE = re.compile(r"^(?P<project>[A-Za-z0-9][A-Za-z0-9\-.]*)_(?P<level>[A-Za-z0-9\-.]+)_(?P<room>[A-Za-z0-9\-.]+)_"
                     r"(?P<ts>\d{8}T\d{6}Z|\d{4}-\d{2}-\d{2}T\d{2}[-:]?\d{2}[-:]?\d{2}Z)\.zip$")


def log(*a):
    print(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), *a, flush=True)


def load_cfg(path):
    cfg = dict(DEFAULTS)
    p = Path(path)
    if p.exists():
        cfg.update(json.loads(p.read_text()))
    return cfg


def ensure_token(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    if not path.exists():
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32) + "\n")
        log(f"created token file {path} (mode 600)")
    os.chmod(path, 0o600)
    return path.read_text().strip()


class Jobs:
    def __init__(self, cfg):
        self.cfg = cfg
        self.inbox = Path(cfg["inbox"])
        self.root = Path(cfg["jobs"])
        self.inbox.mkdir(parents=True, exist_ok=True)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "_notify" / "pending").mkdir(parents=True, exist_ok=True)
        (self.root / "_notify" / "sent").mkdir(parents=True, exist_ok=True)
        self.q = queue.Queue()
        self.lock = threading.Lock()
        self.index_path = self.root / "index.json"
        self.index = json.loads(self.index_path.read_text()) if self.index_path.exists() else {}

    def _save_index(self):
        tmp = self.index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.index, indent=1))
        tmp.replace(self.index_path)

    def status(self, job_id):
        p = self.root / job_id / "status.json"
        return json.loads(p.read_text()) if p.exists() else None

    def _write_status(self, jid_, **kw):
        p = self.root / jid_ / "status.json"
        st = json.loads(p.read_text()) if p.exists() else {}
        st.update(kw)
        st["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, indent=1))
        tmp.replace(p)
        return st

    def submit(self, bundle: Path, source: str):
        with self.lock:
            sha = hashlib.sha256(bundle.read_bytes()).hexdigest()
            for jid, rec in self.index.items():
                if rec.get("sha256") == sha:
                    return jid, False
            job_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + sha[:8]
            (self.root / job_id).mkdir(parents=True, exist_ok=True)
            self.index[job_id] = {"bundle": str(bundle), "sha256": sha, "source": source}
            self._save_index()
        self._write_status(job_id, job_id=job_id, state="queued", bundle=str(bundle), sha256=sha, source=source,
                           created_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.q.put(job_id)
        log(f"job {job_id} queued from {source}: {bundle.name}")
        return job_id, True

    def known_bundle(self, path: Path):
        return any(rec.get("bundle") == str(path) for rec in self.index.values())

    def requeue_unfinished(self):
        for jid in sorted(self.index):
            st = self.status(jid) or {}
            if st.get("state") in ("queued", "running"):
                self._write_status(jid, state="queued", note="requeued after restart")
                self.q.put(jid)

    # ---------------------------------------------------------- worker
    def worker(self):
        while True:
            jid = self.q.get()
            try:
                self.run_job(jid)
            except Exception as e:  # noqa: BLE001
                log(f"job {jid} crashed: {e}")
                self._write_status(jid, state="error", error=f"{type(e).__name__}: {e}")
                self.notify(jid)

    def _run(self, args, logf, timeout):
        with open(logf, "a") as lf:
            lf.write(f"\n$ {' '.join(map(str, args))}\n")
            lf.flush()
            p = subprocess.run([str(a) for a in args], stdout=subprocess.PIPE, stderr=lf, text=True, timeout=timeout)
            lf.write(p.stdout)
        last = [ln for ln in p.stdout.strip().splitlines() if ln.strip()][-1:] or ["{}"]
        try:
            res = json.loads(last[0])
        except json.JSONDecodeError:
            res = {"ok": False, "errors": ["no JSON on last stdout line"]}
        return p.returncode, res

    def run_job(self, jid):
        st = self.status(jid)
        bundle = Path(st["bundle"])
        jd = self.root / jid
        t0 = time.time()
        self._write_status(jid, state="running", started_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        log(f"job {jid} running")
        code, res = self._run([self.cfg["kira3d"], "scan-check", "--scan", bundle, "--out", jd / "out",
                               "--projects", self.cfg["projects"]], jd / "job.log", self.cfg["job_timeout_s"])
        out = {"check_exit": code, "check": res}
        if code == 1 or (code == 2 and res.get("kind") in ("input_error", "error")):
            self._write_status(jid, state="failed", result=out, runtime_s=round(time.time() - t0, 1))
            self.notify(jid)
            return
        if res.get("faces_fail"):
            c2, r2 = self._run([self.cfg["kira3d"], "scan-correct", "--report", jd / "out" / "report.json",
                                "--approve", "all-fail", "--out", jd / "corrected_proposal"], jd / "job.log", 900)
            out["proposal_exit"] = c2
            out["proposal"] = r2
        self._write_status(jid, state="done", result=out, runtime_s=round(time.time() - t0, 1),
                           finished_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        log(f"job {jid} done in {time.time() - t0:.0f} s: {res.get('status')}")
        self.notify(jid)

    def notify(self, jid):
        st = self.status(jid) or {}
        r = (st.get("result") or {}).get("check") or {}
        base = f"{self.cfg['public_base']}/scan/{jid}"
        rep = Path(self.cfg["jobs"]) / jid / "out" / "report.json"
        lines = []
        name = Path(st.get("bundle", "")).name
        synth = "synthetic" in name.lower() or "synthetic" in json.dumps(st.get("result", {})).lower()
        if st.get("state") == "done" and rep.exists():
            R = json.loads(rep.read_text())
            s = R["summary"]
            tag = "[TEST - synthetic scan] " if synth or "synthetic" in str((R.get("scan", {}).get("manifest") or {}).get("app_version", "")) else ""
            lines.append(f"{tag}Scan check {R['status']}: {R.get('project')} / {R['level']}" + (f" / {R['room']}" if R.get("room") else ""))
            lines.append(f"Walls checked {s['faces_checked']}: {s['faces_pass']} pass, {len(s['faces_fail'])} fail, "
                         f"{len(s['faces_no_data'])} not seen. Tolerance ±{R['tolerance_mm']:g} mm.")
            fl = {fr["id"]: fr for fr in R["faces"]}
            for w in s.get("walls_fail") or [{"wall": fid, "faces": [{"id": fid, "offset_mm": fl[fid]["offset_mm"]}]}
                                             for fid in s["faces_fail"]]:
                lines.append(f"  FAIL wall {w['wall']}: " + ", ".join(
                    f"{f['id']} {f['offset_mm'] / 10:+.1f} cm (length {fl[f['id']]['plan_length_mm'] / 1000:.2f} m)" for f in w["faces"]))
            if s.get("worst_face"):
                lines.append(f"Worst deviation: {s['worst_face']['id']} {s['worst_face']['offset_mm'] / 10:+.1f} cm")
            df = [d for d in R["dims"] if d["status"] == "FAIL"]
            for d in df[:6]:
                lines.append(f"  dim {d['id']} {d['label']}: plan {d['plan_mm']:.0f} / scan {d['scan_mm']:.0f} mm ({d['dev_mm']:+.0f})")
            if not R["scale"].get("true_scale"):
                lines.append(f"WARNING scale: plan-fit {R['scale']['plan_fit_scale']}")
            el = R.get("elevations") or {}
            lines.append(f"Files (server): {rep.parent}/report.md, overlay.png, elevations/elevations.pdf ({el.get('count', 0)} walls)")
            if (Path(self.cfg["jobs"]) / jid / "corrected_proposal" / "plan_corrected.dxf").exists():
                lines.append(f"Proposed corrected DXF (needs approval): {Path(self.cfg['jobs']) / jid / 'corrected_proposal' / 'plan_corrected.dxf'}")
            lines.append(f"Status: {base}  (tailnet, bearer token)")
        else:
            errs = r.get("errors") or [st.get("error", "unknown error")]
            lines.append(f"Scan check could not run for {name} (job {jid}): {st.get('state')}")
            lines += [f"  {e}" for e in errs[:5]]
            lines.append(f"Log: {Path(self.cfg['jobs']) / jid / 'job.log'}")
        txt = "\n".join(lines) + "\n"
        (Path(self.cfg["jobs"]) / jid / "notify.txt").write_text(txt)
        (Path(self.cfg["jobs"]) / "_notify" / "pending" / f"{jid}.txt").write_text(txt)

    def inbox_watcher(self):
        while True:
            try:
                for z in sorted(self.inbox.glob("*.zip")):
                    if time.time() - z.stat().st_mtime < 10 or self.known_bundle(z):
                        continue
                    ok, why = validate_bundle(z)
                    if ok:
                        self.submit(z, "inbox")
                    else:
                        bad = self.inbox / "_rejected"
                        bad.mkdir(exist_ok=True)
                        shutil.move(str(z), bad / z.name)
                        (bad / (z.name + ".why.txt")).write_text(why + "\n")
                        log(f"rejected {z.name}: {why}")
            except Exception as e:  # noqa: BLE001
                log(f"inbox watcher: {e}")
            time.sleep(self.cfg["poll_inbox_s"])


def validate_bundle(path: Path):
    if not NAME_RE.match(path.name):
        return False, "name must be <project>_<level>_<room>_<UTC timestamp>.zip"
    try:
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
            if bad:
                return False, f"corrupt member {bad}"
            names = set(z.namelist())
            if "manifest.json" not in names:
                return False, "manifest.json missing"
            if any(n.startswith("/") or ".." in Path(n).parts for n in names):
                return False, "unsafe paths in zip"
            man = json.loads(z.read("manifest.json"))
            if man.get("schema") != "kira-scan/1":
                return False, f"manifest schema {man.get('schema')!r} != 'kira-scan/1'"
            if not ({"mesh.ply", "room.json", "room.usdz"} & names):
                return False, "bundle has none of mesh.ply / room.json / room.usdz"
    except zipfile.BadZipFile:
        return False, "not a zip file"
    except json.JSONDecodeError as e:
        return False, f"manifest.json is not JSON: {e}"
    return True, "ok"


def parse_multipart_file(body_path: Path, boundary: bytes):
    """Return (filename, start, end) of the 'file' part inside body_path (streamed to disk)."""
    with open(body_path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        delim = b"--" + boundary
        pos = mm.find(delim)
        while pos != -1:
            hstart = pos + len(delim) + 2
            hend = mm.find(b"\r\n\r\n", hstart)
            if hend == -1:
                break
            headers = mm[hstart:hend].decode("utf-8", "replace")
            nxt = mm.find(b"\r\n" + delim, hend + 4)
            if nxt == -1:
                break
            m = re.search(r'name="([^"]*)"', headers)
            fn = re.search(r'filename="([^"]*)"', headers)
            if m and m.group(1) == "file" and fn:
                return fn.group(1), hend + 4, nxt
            pos = nxt + 2
    return None, None, None


def make_handler(cfg, jobs: Jobs, token: str):
    class H(BaseHTTPRequestHandler):
        server_version = "kira3d-scan/1"

        def log_message(self, fmt, *args):
            log(f"{self.client_address[0]} {fmt % args}")

        def _json(self, code, obj):
            data = json.dumps(obj, indent=1).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _auth(self):
            h = self.headers.get("Authorization", "")
            ok = h.startswith("Bearer ") and hmac.compare_digest(h[7:].strip().encode(), token.encode())
            if not ok:
                self._json(401, {"ok": False, "error": "missing or wrong bearer token"})
            return ok

        def do_GET(self):  # noqa: N802
            if self.path == "/health":
                return self._json(200, {"ok": True, "service": "kira3d-scan", "queue": jobs.q.qsize()})
            if not self._auth():
                return
            m = re.match(r"^/scan/([0-9TZ]+-[0-9a-f]{8})(?:/files/(.+))?$", self.path)
            if not m:
                return self._json(404, {"ok": False, "error": "not found"})
            jid, rel = m.group(1), m.group(2)
            st = jobs.status(jid)
            if st is None:
                return self._json(404, {"ok": False, "error": f"no job {jid}"})
            jd = (Path(cfg["jobs"]) / jid).resolve()
            if rel:
                p = (jd / rel).resolve()
                if not str(p).startswith(str(jd) + os.sep) or not p.is_file():
                    return self._json(404, {"ok": False, "error": "no such file"})
                data = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", mimetypes.guess_type(p.name)[0] or "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            files = []
            for p in sorted(jd.rglob("*")):
                if p.is_file() and p.suffix.lower() in (".md", ".png", ".pdf", ".dxf", ".json", ".txt", ".log") \
                        and "bundle" not in p.relative_to(jd).parts:
                    files.append(f"{cfg['public_base']}/scan/{jid}/files/{p.relative_to(jd)}")
            return self._json(200, {"ok": True, **st, "files": files})

        def do_POST(self):  # noqa: N802
            if self.path.rstrip("/") != "/scan":
                return self._json(404, {"ok": False, "error": "not found"})
            if not self._auth():
                return
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return self._json(411, {"ok": False, "error": "Content-Length required"})
            if n > cfg["max_upload_mb"] * 1024 * 1024:
                return self._json(413, {"ok": False, "error": f"upload larger than {cfg['max_upload_mb']} MB"})
            tmpdir = Path(cfg["inbox"]) / ".incoming"
            tmpdir.mkdir(exist_ok=True)
            body = tmpdir / f"up-{secrets.token_hex(6)}"
            left = n
            with open(body, "wb") as f:
                while left:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        break
                    f.write(chunk)
                    left -= len(chunk)
            try:
                if left:
                    return self._json(400, {"ok": False, "error": "upload truncated"})
                ctype = self.headers.get("Content-Type", "")
                if ctype.startswith("multipart/form-data"):
                    bm = re.search(r'boundary="?([^";]+)"?', ctype)
                    if not bm:
                        return self._json(400, {"ok": False, "error": "multipart boundary missing"})
                    fn, a, b = parse_multipart_file(body, bm.group(1).encode())
                    if fn is None:
                        return self._json(400, {"ok": False, "error": "multipart field 'file' missing"})
                    raw = tmpdir / f"part-{secrets.token_hex(6)}"
                    with open(body, "rb") as src, open(raw, "wb") as dst:
                        src.seek(a)
                        left2 = b - a
                        while left2:
                            c = src.read(min(left2, 1 << 20))
                            dst.write(c)
                            left2 -= len(c)
                    body.unlink()
                    body = raw
                else:
                    fn = self.headers.get("X-Filename", "")
                fn = Path(fn).name
                if not NAME_RE.match(fn):
                    return self._json(400, {"ok": False, "error": f"bad bundle name {fn!r}: <project>_<level>_<room>_<UTC timestamp>.zip"})
                named = _as_named(body, fn)
                ok, why = validate_bundle(named)
                if not ok:
                    named.unlink(missing_ok=True)
                    return self._json(400, {"ok": False, "error": why})
                dest = Path(cfg["inbox"]) / fn
                if dest.exists():
                    dest = dest.with_name(dest.stem + f"-{secrets.token_hex(3)}.zip")
                shutil.move(str(named), dest)
                jid, new = jobs.submit(dest, f"upload {self.client_address[0]}")
                return self._json(200 if new else 200, {"ok": True, "job_id": jid, "duplicate": not new,
                                                        "status_url": f"{cfg['public_base']}/scan/{jid}"})
            finally:
                if body.exists():
                    body.unlink()

    def _as_named(body: Path, fn: str) -> Path:
        named = body.with_name(fn)
        body.rename(named)
        return named
    return H


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(CFG_DIR / "scan-server.json"))
    ap.add_argument("--bind")
    ap.add_argument("--port", type=int)
    ap.add_argument("--once", help="process one bundle path synchronously and exit (no HTTP)")
    a = ap.parse_args()
    cfg = load_cfg(a.config)
    if a.bind:
        cfg["bind"] = a.bind
    if a.port:
        cfg["port"] = a.port
    jobs = Jobs(cfg)
    if a.once:
        jid, _ = jobs.submit(Path(a.once).resolve(), "cli --once")
        jobs.run_job(jobs.q.get())
        st = jobs.status(jid)
        print(json.dumps({"ok": st.get("state") == "done", "job_id": jid, "state": st.get("state"),
                          "dir": str(Path(cfg['jobs']) / jid)}))
        sys.exit(0 if st.get("state") == "done" else 2)
    if not cfg["bind"].startswith("100.") and cfg["bind"] not in ("127.0.0.1", "::1"):
        print(json.dumps({"ok": False, "errors": [f"refusing to bind {cfg['bind']}: tailnet (100.x) or loopback only"]}))
        sys.exit(2)
    token = ensure_token(Path(cfg["token_file"]))
    jobs.requeue_unfinished()
    threading.Thread(target=jobs.worker, daemon=True).start()
    threading.Thread(target=jobs.inbox_watcher, daemon=True).start()
    srv = ThreadingHTTPServer((cfg["bind"], cfg["port"]), make_handler(cfg, jobs, token))
    log(f"kira3d scan-serve listening on http://{cfg['bind']}:{cfg['port']} inbox={cfg['inbox']} jobs={cfg['jobs']}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
