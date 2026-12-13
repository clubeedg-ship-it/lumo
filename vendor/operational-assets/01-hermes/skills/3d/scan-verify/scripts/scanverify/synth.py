"""Synthetic scans for tests: PlanModel level -> noisy, rigidly offset triangle mesh (+ Kira scan bundle v1).

The mesh imitates a phone LiDAR room mesh: walls (holes at openings), floor, ceiling, optional clutter boxes,
missing patches, per-vertex noise, unknown pose (rotation about vertical + small tilt + translation), Y-up.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ZUP_TO_YUP = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], dtype=float)  # inverse of scanio.YUP_TO_ZUP


def _level_heights(level, default_h):
    labs = [lab for r in level["rooms"] for lab in r.get("labels", [])]
    return labs, (labs[0]["h"] if labs else default_h)


def face_height(f, level, default_h):
    if f.get("height"):
        return float(f["height"])
    _, h = _level_heights(level, default_h)
    return float(h)


def opening_z(o, H):
    z0, z1 = o.get("z0"), o.get("z1")
    if o["kind"] == "door":
        return (0.0 if z0 is None else z0), (min(2.10, H - 0.10) if z1 is None else z1)
    if o["kind"] == "window":
        return (0.90 if z0 is None else z0), (min(2.10, H - 0.15) if z1 is None else z1)
    return (0.0 if z0 is None else z0), (min(2.10, H - 0.10) if z1 is None else z1)


def build_mesh(level, cell=0.10, default_h=2.6, holes=(), clutter=(), seed=0):
    """Returns V (plan frame, Z-up, m), F, truth dict (openings with z, heights)."""
    from shapely.geometry import Point, Polygon
    V, F = [], []
    truth_open = []

    def quad(p0, p1, p2, p3, flip=False):
        b = len(V)
        V.extend([p0, p1, p2, p3])
        F.extend([(b, b + 2, b + 1), (b, b + 3, b + 2)] if flip else [(b, b + 1, b + 2), (b, b + 2, b + 3)])

    by_face = {}
    for o in level["openings"]:
        by_face.setdefault(o["face"], []).append(o)
    hole_by = {}
    for h in holes:
        hole_by.setdefault(h["face"], []).append(h)
    for f in level["faces"]:
        H = face_height(f, level, default_h)
        a = np.array(f["a"])
        u = (np.array(f["b"]) - a) / f["length"]
        n = np.array(f["n"])
        right = np.array([u[1], -u[0]])
        flip = float(right @ n) < 0
        rects = []
        for o in by_face.get(f["id"], []):
            z0, z1 = opening_z(o, H)
            rects.append((o["t0"], o["t1"], z0, z1))
            truth_open.append({**o, "z0": z0, "z1": z1})
        for h in hole_by.get(f["id"], []):
            rects.append((h["t0"], h["t1"], h["z0"], h["z1"]))
        L = f["length"]
        nt, nz = max(1, int(round(L / cell))), max(1, int(round(H / cell)))
        ts = np.linspace(0, L, nt + 1)
        zs = np.linspace(0, H, nz + 1)
        # snap grid lines to opening edges so holes are exact
        ts = np.unique(np.r_[ts, [r[0] for r in rects], [r[1] for r in rects]])
        zs = np.unique(np.r_[zs, [r[2] for r in rects], [r[3] for r in rects]])
        ts = ts[(ts >= 0) & (ts <= L)]
        zs = zs[(zs >= 0) & (zs <= H)]
        for i in range(len(ts) - 1):
            for j in range(len(zs) - 1):
                tc, zc = (ts[i] + ts[i + 1]) / 2, (zs[j] + zs[j + 1]) / 2
                if any(r[0] < tc < r[1] and r[2] < zc < r[3] for r in rects):
                    continue
                p = lambda t, z: (a[0] + u[0] * t, a[1] + u[1] * t, z)  # noqa: E731
                quad(p(ts[i], zs[j]), p(ts[i + 1], zs[j]), p(ts[i + 1], zs[j + 1]), p(ts[i], zs[j + 1]), flip)
    heights = []
    for r in level["rooms"]:
        poly = Polygon(r["polygon"])
        x0, y0, x1, y1 = poly.bounds
        labs = r.get("labels") or []
        hdef = r["heights"][0] if r.get("heights") else _level_heights(level, default_h)[1]
        c2 = cell * 2
        for x in np.arange(x0, x1, c2):
            for y in np.arange(y0, y1, c2):
                if not poly.contains(Point(x + c2 / 2, y + c2 / 2)):
                    continue
                quad((x, y, 0), (x + c2, y, 0), (x + c2, y + c2, 0), (x, y + c2, 0))
                if labs:
                    hz = min(labs, key=lambda lab: (lab["x"] - x) ** 2 + (lab["y"] - y) ** 2)["h"]
                else:
                    hz = hdef
                quad((x, y, hz), (x + c2, y, hz), (x + c2, y + c2, hz), (x, y + c2, hz), flip=True)
        heights.append({"room": r["id"], "h": hdef})
    for bx in clutter:  # axis-aligned boxes: {"min": [x,y,z], "max": [x,y,z]}
        (x0, y0, z0), (x1, y1, z1) = bx["min"], bx["max"]
        quad((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1))           # top
        quad((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1))           # -y side
        quad((x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1))           # +y
        quad((x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1))           # -x
        quad((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1))           # +x
    return np.array(V, float), np.array(F, np.int64), {"openings": truth_open, "heights": heights}


def pose_matrix(theta_deg, tilt_deg, t):
    th = math.radians(theta_deg)
    Rz = np.array([[math.cos(th), -math.sin(th), 0], [math.sin(th), math.cos(th), 0], [0, 0, 1]])
    tl = math.radians(tilt_deg)
    Rx = np.array([[1, 0, 0], [0, math.cos(tl), -math.sin(tl)], [0, math.sin(tl), math.cos(tl)]])
    T = np.eye(4)
    T[:3, :3] = Rx @ Rz
    T[:3, 3] = t
    return T


def apply_pose(V, T, noise=0.01, scale=1.0, seed=0):
    rng = np.random.default_rng(seed)
    W = V @ T[:3, :3].T + T[:3, 3]
    if noise:
        W = W + np.clip(rng.normal(0, noise / 2.5, W.shape), -noise, noise)
    return W * scale


def export_mesh(V_zup, F, path: Path):
    import trimesh
    Vy = V_zup @ ZUP_TO_YUP.T
    m = trimesh.Trimesh(vertices=Vy, faces=F, process=False)
    path = Path(path)
    if path.suffix.lower() == ".ply":
        data = trimesh.exchange.ply.export_ply(m, encoding="binary", vertex_normal=False)
        path.write_bytes(data)
    else:
        m.export(str(path))
    return path


# ------------------------------------------------------------------ RoomPlan-style room.json
def _uuid(*parts):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "kira-scan/" + "/".join(map(str, parts)))).upper()


def _colmajor(ex, ey, ez, o):
    return [float(v) for v in (*ex, 0.0, *ey, 0.0, *ez, 0.0, *o, 1.0)]


def roomplan_json(level, truth_openings, T, default_h=2.6, scale=1.0, room_filter=None, rp_noise=0.005, seed=0):
    rng = np.random.default_rng(seed + 7)
    R = T[:3, :3]

    def world(p):  # plan zup point -> ARKit world (Y-up)
        q = (R @ np.asarray(p, float) + T[:3, 3]) * scale
        return ZUP_TO_YUP @ q

    def wdir(v):
        return ZUP_TO_YUP @ (R @ np.asarray(v, float))

    walls, doors, windows, openings = [], [], [], []
    wall_ids = {}
    for f in level["faces"]:
        if f["kind"] != "room" or f["length"] < 0.3:
            continue
        if room_filter and f.get("room") != room_filter:
            continue
        H = face_height(f, level, default_h)
        a, b, n = np.array(f["a"]), np.array(f["b"]), np.array(f["n"])
        u = (b - a) / f["length"]
        c = (a + b) / 2
        o = world([c[0], c[1], H / 2]) + rng.normal(0, rp_noise, 3)
        wid = _uuid(f["id"])
        wall_ids[f["id"]] = wid
        walls.append({"identifier": wid, "parentIdentifier": None, "category": {"wall": {}}, "confidence": {"high": {}},
                      "dimensions": [f["length"] * scale, H * scale, 0.0],
                      "transform": _colmajor(wdir([u[0], u[1], 0]), wdir([0, 0, 1]), wdir([n[0], n[1], 0]), o),
                      "completedEdges": [], "polygonCorners": [], "curve": None, "story": 0})
    for o_ in truth_openings:
        if o_["face"] not in wall_ids:
            continue
        f = next(ff for ff in level["faces"] if ff["id"] == o_["face"])
        a, b, n = np.array(f["a"]), np.array(f["b"]), np.array(f["n"])
        u = (b - a) / f["length"]
        tm = (o_["t0"] + o_["t1"]) / 2
        p = a + u * tm
        zc = (o_["z0"] + o_["z1"]) / 2
        item = {"identifier": _uuid(o_["id"], o_["face"]), "parentIdentifier": wall_ids[o_["face"]],
                "category": {o_["kind"]: ({"isOpen": False} if o_["kind"] == "door" else {})}, "confidence": {"high": {}},
                "dimensions": [(o_["t1"] - o_["t0"]) * scale, (o_["z1"] - o_["z0"]) * scale, 0.0],
                "transform": _colmajor(wdir([u[0], u[1], 0]), wdir([0, 0, 1]), wdir([n[0], n[1], 0]),
                                       world([p[0], p[1], zc]) + rng.normal(0, rp_noise, 3)),
                "completedEdges": [], "polygonCorners": [], "curve": None, "story": 0}
        {"door": doors, "window": windows}.get(o_["kind"], openings).append(item)
    return {"identifier": _uuid("room", room_filter or "level"), "story": 0, "version": 2, "walls": walls, "doors": doors,
            "windows": windows, "openings": openings, "objects": [], "floors": [], "sections": []}


def make_bundle(out_dir: Path, project, level_name, room, V_scan_zup, F, room_json, usd_boxes, controls=None,
                device="iPhone17,1 (iPhone 17 Pro, LiDAR)", app_version="kira-scan synthetic 0.0", ts=None):
    from .usdlite import write_usdz_boxes
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = ts or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"{project}_{level_name}_{room}_{ts}.zip"
    tmp = out_dir / (name + ".parts")
    tmp.mkdir(exist_ok=True)
    export_mesh(V_scan_zup, F, tmp / "mesh.ply")
    (tmp / "room.json").write_text(json.dumps(room_json))
    write_usdz_boxes(tmp / "room.usdz", usd_boxes)
    files = ["mesh.ply", "room.json", "room.usdz"]
    if controls:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["label", "value_mm", "note"])
        for c in controls:
            w.writerow([c["label"], c["value_mm"], c.get("note", "")])
        (tmp / "controls.csv").write_text(buf.getvalue())
        files.append("controls.csv")
    man = {"schema": "kira-scan/1", "project": project, "level": level_name, "room": room, "device": device,
           "app_version": app_version, "captured_at": datetime.strptime(ts, "%Y%m%dT%H%M%SZ").strftime("%Y-%m-%dT%H:%M:%SZ"),
           "units": "m", "up_axis": "Y",
           "files": {fn: {"sha256": hashlib.sha256((tmp / fn).read_bytes()).hexdigest(), "bytes": (tmp / fn).stat().st_size}
                     for fn in files}}
    (tmp / "manifest.json").write_text(json.dumps(man, indent=1))
    zp = out_dir / name
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for fn in ["manifest.json"] + files:
            z.write(tmp / fn, fn)
    for p in tmp.iterdir():
        p.unlink()
    tmp.rmdir()
    return zp, man


def usd_boxes_from_roomplan(rp):
    out = []
    for coll in ("walls", "doors", "windows", "openings"):
        for it in rp.get(coll, []):
            M = np.array(it["transform"]).reshape(4, 4).T
            d = list(it["dimensions"])
            d[2] = max(d[2], 0.01 if coll == "walls" else 0.02)
            out.append({"name": f"{coll[:-1]}_{it['identifier'][:8]}", "M": M, "dims": d})
    return out
