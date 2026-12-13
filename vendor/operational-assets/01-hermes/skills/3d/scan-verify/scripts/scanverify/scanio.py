"""Scan import: mesh / point cloud / RoomPlan / USDZ / Kira scan bundle -> one triangle mesh in metres, Z-up.

Supported inputs
  .ply .obj .glb .gltf .stl   via trimesh (glTF/OBJ: Y-up by convention; PLY: auto / --up)
  .usdz .usda                 via usdlite (own minimal ASCII reader; binary .usdc crate is not supported because
                              usd-core is not OSI-licensed): Mesh prims, xformOp:transform, metersPerUnit, upAxis
  .json                       Apple RoomPlan CapturedRoom (Swift JSONEncoder): walls/doors/windows/openings/floors
  .zip                        Kira scan bundle v1 (manifest.json + room.json + room.usdz + mesh.ply [+ controls.csv])

Everything is returned as {"V": (N,3) float64 metres Z-up, "F": (M,3) int or None, "N": per-vertex normals
for point clouds or None, "meta": {...}, "roomplan": [items] or None, "controls": [rows], "manifest": {...}}.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import zipfile
from pathlib import Path

import numpy as np


class ScanError(Exception):
    """Scan file unreadable or invalid (exit 2)."""


# Y-up (glTF/ARKit/RoomPlan) -> Z-up (plan):  x' = x, y' = -z, z' = y
YUP_TO_ZUP = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], dtype=float)
ZUP = np.eye(3)
XUP_TO_ZUP = np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], dtype=float)


def _to_zup(V, up):
    up = (up or "y").lower()
    R = {"y": YUP_TO_ZUP, "z": ZUP, "x": XUP_TO_ZUP}[up]
    return V @ R.T


# ------------------------------------------------------------------ trimesh formats
def _load_trimesh(path: Path):
    import trimesh
    try:
        obj = trimesh.load(str(path), process=False)
    except Exception as e:  # noqa: BLE001
        raise ScanError(f"cannot read {path.name}: {e}") from e
    meta = {"format": path.suffix.lower().lstrip("."), "generator": None}
    if isinstance(obj, trimesh.Scene):
        meta["generator"] = (obj.metadata or {}).get("generator") if hasattr(obj, "metadata") else None
        geoms = []
        for name in obj.graph.nodes_geometry:
            T, gname = obj.graph[name]
            g = obj.geometry[gname]
            if isinstance(g, trimesh.Trimesh):
                g = g.copy()
                g.apply_transform(T)
                geoms.append(g)
            elif isinstance(g, trimesh.PointCloud):
                geoms.append(trimesh.PointCloud(trimesh.transform_points(g.vertices, T)))
        meshes = [g for g in geoms if isinstance(g, trimesh.Trimesh)]
        if meshes:
            obj = trimesh.util.concatenate(meshes)
        elif geoms:
            obj = geoms[0]
        else:
            raise ScanError(f"{path.name}: scene has no geometry")
    if isinstance(obj, trimesh.Trimesh):
        if len(obj.faces) == 0:
            return np.asarray(obj.vertices, float), None, None, meta
        return np.asarray(obj.vertices, float), np.asarray(obj.faces, np.int64), None, meta
    if isinstance(obj, trimesh.PointCloud):
        N = None
        md = getattr(obj, "metadata", {}) or {}
        try:
            el = md.get("_ply_raw", {}).get("vertex", {}).get("data")
            if el is not None and all(k in el.dtype.names for k in ("nx", "ny", "nz")):
                N = np.stack([el["nx"], el["ny"], el["nz"]], 1).astype(float)
        except Exception:  # noqa: BLE001
            N = None
        return np.asarray(obj.vertices, float), None, N, meta
    raise ScanError(f"{path.name}: unsupported geometry type {type(obj).__name__}")


# ------------------------------------------------------------------ USD / USDZ
def _load_usd(path: Path):
    """USDA / USDZ(usda) via the OSI-clean minimal reader in usdlite.py (no usd-core)."""
    from .usdlite import UsdUnsupported, load_usd_any
    try:
        V, F, mpu, up = load_usd_any(path)
    except UsdUnsupported as e:
        raise ScanError(f"{path.name}: {e}. Export OBJ/PLY/GLB from the app, or use the bundle's mesh.ply/room.json") from e
    return V, F, None, {"format": path.suffix.lower().lstrip("."), "usd_meters_per_unit": mpu, "usd_up_axis": up,
                        "usd_reader": "usdlite (usda only)"}, up


# ------------------------------------------------------------------ RoomPlan CapturedRoom JSON
def _mat(t):
    a = np.array(t, float)
    if a.shape == (16,):
        return a.reshape(4, 4).T  # column-major flat -> row-major matrix
    if a.shape == (4, 4):
        return a.T  # array of 4 columns
    raise ScanError(f"RoomPlan transform has shape {a.shape}, expected 16 or 4x4")


def _category(c):
    if isinstance(c, dict) and c:
        k = next(iter(c))
        return k, c[k] if isinstance(c[k], dict) else {}
    if isinstance(c, str):
        return c, {}
    return "unknown", {}


def parse_roomplan(data: dict) -> list[dict]:
    """CapturedRoom JSON -> items in ARKit world (Y-up, metres)."""
    items = []
    for coll, default_kind in (("walls", "wall"), ("doors", "door"), ("windows", "window"), ("openings", "opening"),
                               ("floors", "floor"), ("objects", "object")):
        for it in data.get(coll, []) or []:
            if "transform" not in it or "dimensions" not in it:
                continue
            kind, attrs = _category(it.get("category", default_kind))
            if coll != "objects" and kind not in ("wall", "door", "window", "opening", "floor"):
                kind = default_kind
            M = _mat(it["transform"])
            dims = [float(v) for v in it["dimensions"]]
            items.append({"coll": coll, "kind": kind, "attrs": attrs, "id": it.get("identifier"),
                          "parent": it.get("parentIdentifier"), "dims": dims, "M": M,
                          "corners": it.get("polygonCorners") or [], "confidence": _category(it.get("confidence"))[0]})
    if not any(i["kind"] == "wall" for i in items):
        raise ScanError("RoomPlan JSON has no walls")
    return items


def roomplan_to_mesh(items: list[dict], cell: float = 0.05):
    """Walls as gridded quads with door/window/opening holes, plus floor + ceiling. Returns V (Y-up), F."""
    walls = [i for i in items if i["kind"] == "wall"]
    holes = [i for i in items if i["kind"] in ("door", "window", "opening")]
    centres = np.array([w["M"][:3, 3] for w in walls])
    room_c = centres.mean(0)
    V, F = [], []
    y_bot, y_top = [], []
    for w in walls:
        M = w["M"]
        W, H = w["dims"][0], w["dims"][1]
        ex, ey, ez, o = M[:3, 0], M[:3, 1], M[:3, 2], M[:3, 3]
        rects = []
        for h in holes:
            if h["parent"] and w["id"] and h["parent"] != w["id"]:
                continue
            loc = np.linalg.solve(M, np.r_[h["M"][:3, 3], 1.0])[:3]
            if abs(loc[2]) > 0.25 or abs(loc[0]) > W / 2 + 0.05:
                continue
            hw, hh = h["dims"][0] / 2, h["dims"][1] / 2
            rects.append((loc[0] - hw, loc[0] + hw, loc[1] - hh, loc[1] + hh))
        nx_, ny_ = max(1, int(round(W / cell))), max(1, int(round(H / cell)))
        xs = np.linspace(-W / 2, W / 2, nx_ + 1)
        ys = np.linspace(-H / 2, H / 2, ny_ + 1)
        flip = np.dot(room_c - o, ez) < 0  # wall normal must face the room
        for i in range(nx_):
            for j in range(ny_):
                cx, cy = (xs[i] + xs[i + 1]) / 2, (ys[j] + ys[j + 1]) / 2
                if any(r[0] <= cx <= r[1] and r[2] <= cy <= r[3] for r in rects):
                    continue
                q = [o + ex * xs[i] + ey * ys[j], o + ex * xs[i + 1] + ey * ys[j], o + ex * xs[i + 1] + ey * ys[j + 1],
                     o + ex * xs[i] + ey * ys[j + 1]]
                b = len(V)
                V.extend(q)
                F.extend([(b, b + 2, b + 1), (b, b + 3, b + 2)] if flip else [(b, b + 1, b + 2), (b, b + 2, b + 3)])
        y_bot.append((o + ey * (-H / 2))[1])
        y_top.append((o + ey * (H / 2))[1])
    # floor/ceiling from wall foot points (convex hull in XZ) or RoomPlan floors
    foot = []
    for w in walls:
        M = w["M"]
        W = w["dims"][0]
        for s in (-W / 2, W / 2):
            p = M[:3, 3] + M[:3, 0] * s
            foot.append((p[0], p[2]))
    from shapely.geometry import MultiPoint, Point
    hull = MultiPoint(foot).convex_hull
    yb, yt = float(np.median(y_bot)), float(np.median(y_top))
    x0, z0, x1, z1 = hull.bounds
    gx = np.arange(x0, x1 + cell, cell * 2)
    gz = np.arange(z0, z1 + cell, cell * 2)
    for xa in gx:
        for za in gz:
            if not hull.contains(Point(xa + cell, za + cell)):
                continue
            for yv, up in ((yb, True), (yt, False)):
                b = len(V)
                V.extend([(xa, yv, za), (xa + 2 * cell, yv, za), (xa + 2 * cell, yv, za + 2 * cell), (xa, yv, za + 2 * cell)])
                # Y-up: normal +Y for the floor needs (x, z) winding clockwise seen from above
                F.extend([(b, b + 2, b + 1), (b, b + 3, b + 2)] if up else [(b, b + 1, b + 2), (b, b + 2, b + 3)])
    return np.array(V, float), np.array(F, np.int64)


def roomplan_openings(items: list[dict]) -> list[dict]:
    """Doors/windows/openings in ARKit world: centre, axis (wall direction), width, z0/z1 relative to world Y."""
    out = []
    walls = [i for i in items if i["kind"] == "wall"]
    yb = float(np.median([(w["M"][:3, 3] - w["M"][:3, 1] * w["dims"][1] / 2)[1] for w in walls])) if walls else 0.0
    for i in items:
        if i["kind"] not in ("door", "window", "opening"):
            continue
        c = i["M"][:3, 3]
        out.append({"id": i["id"], "kind": i["kind"], "center": c.tolist(), "axis": i["M"][:3, 0].tolist(),
                    "width": i["dims"][0], "height": i["dims"][1], "z0": float(c[1] - i["dims"][1] / 2 - yb),
                    "z1": float(c[1] + i["dims"][1] / 2 - yb), "confidence": i["confidence"], "is_open": i["attrs"].get("isOpen")})
    return out


# ------------------------------------------------------------------ controls.csv
def read_controls(text: str) -> list[dict]:
    rows = []
    rdr = csv.DictReader(io.StringIO(text))
    if rdr.fieldnames is None:
        return rows
    fields = [f.strip().lower() for f in rdr.fieldnames]
    for raw in rdr:
        r = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        if not r.get("label") or not r.get("value_mm"):
            continue
        try:
            v = float(r["value_mm"].replace(",", "."))
        except ValueError:
            continue
        rows.append({"label": r["label"], "value_mm": v, "note": r.get("note", "")})
    if "label" not in fields or "value_mm" not in fields:
        raise ScanError("controls.csv needs the header: label,value_mm,note")
    return rows


# ------------------------------------------------------------------ bundle
BUNDLE_RE = re.compile(r"^(?P<project>.+)_(?P<level>[^_]+)_(?P<room>[^_]+)_(?P<ts>\d{8}T\d{6}Z?|\d{4}-\d{2}-\d{2}T[\d\-:]+Z?)\.zip$")


def parse_bundle_name(name: str) -> dict | None:
    m = BUNDLE_RE.match(Path(name).name)
    return m.groupdict() if m else None


def _files_map(man: dict, names: set[str]) -> dict:
    """Accept files as {role: filename}, {filename: {sha256,..}} or [filenames]. Returns {role: (name, sha)}."""
    f = man.get("files") or {}
    roles = {}
    def role_of(fn):
        low = fn.lower()
        if low.endswith("room.json") or low == "room.json":
            return "room_json"
        if low.endswith(".usdz"):
            return "room_usdz"
        if low.endswith(".ply"):
            return "mesh"
        if low.endswith("controls.csv"):
            return "controls"
        if low.endswith("photos.json"):
            return "photos"
        return None
    if isinstance(f, list):
        for fn in f:
            r = role_of(str(fn))
            if r:
                roles[r] = (str(fn), None)
    elif isinstance(f, dict):
        for k, v in f.items():
            if isinstance(v, str) and v in names:          # role -> filename
                r = role_of(v) or k
                roles[r] = (v, None)
            elif isinstance(v, dict) and (k in names or v.get("path") in names):  # filename -> {sha256}
                fn = v.get("path") or k
                r = role_of(fn)
                if r:
                    roles[r] = (fn, v.get("sha256"))
    for fn in names:  # fall back to the standard names
        r = role_of(fn)
        if r and r not in roles and "/" not in fn.strip("/") or (r == "photos"):
            if r and r not in roles:
                roles[r] = (fn, None)
    return roles


def load_bundle(path: Path, workdir: Path | None = None) -> dict:
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile as e:
        raise ScanError(f"{path.name}: not a zip file") from e
    names = set(z.namelist())
    if "manifest.json" not in names:
        raise ScanError(f"{path.name}: manifest.json missing (Kira scan bundle v1)")
    man = json.loads(z.read("manifest.json"))
    problems = []
    if man.get("schema") != "kira-scan/1":
        problems.append(f"manifest schema is {man.get('schema')!r}, expected 'kira-scan/1'")
    for k in ("project", "level", "room", "device", "app_version", "captured_at", "units", "up_axis", "files"):
        if k not in man:
            problems.append(f"manifest missing '{k}'")
    if man.get("units", "m") != "m":
        problems.append(f"manifest units {man.get('units')!r}: only 'm' is defined in kira-scan/1")
    nm = parse_bundle_name(path.name)
    if nm is None:
        problems.append(f"bundle name {path.name!r} does not match <project>_<level>_<room>_<UTC timestamp>.zip")
    roles = _files_map(man, names)
    checks = {}
    for r, (fn, sha) in roles.items():
        if fn not in names:
            problems.append(f"file {fn} listed in manifest but not in zip")
            continue
        if sha:
            got = hashlib.sha256(z.read(fn)).hexdigest()
            checks[fn] = got == sha.lower()
            if not checks[fn]:
                problems.append(f"sha256 mismatch for {fn}")
    if "mesh" not in roles and "room_json" not in roles and "room_usdz" not in roles:
        problems.append("bundle has neither mesh.ply nor room.json nor room.usdz")
    hard = [p for p in problems if "missing (" in p or "neither" in p or "sha256" in p or "not in zip" in p]
    if hard:
        raise ScanError("; ".join(problems))
    workdir = Path(workdir or path.with_suffix(""))
    workdir.mkdir(parents=True, exist_ok=True)
    out = {"manifest": man, "name_fields": nm, "warnings": problems, "sha256_ok": checks, "roles": {k: v[0] for k, v in roles.items()}}
    up = (man.get("up_axis") or "Y").lower()
    roomplan = None
    if "room_json" in roles:
        try:
            roomplan = parse_roomplan(json.loads(z.read(roles["room_json"][0])))
        except (ScanError, ValueError) as e:
            out["warnings"].append(f"room.json unusable: {e}")
    if "mesh" in roles:
        p = workdir / Path(roles["mesh"][0]).name
        p.write_bytes(z.read(roles["mesh"][0]))
        V, F, N, meta = _load_trimesh(p)
        meta["primary"] = "mesh.ply (ARKit scene reconstruction)"
    elif roomplan is not None:
        V, F = roomplan_to_mesh(roomplan)
        N = None
        meta = {"format": "roomplan-json", "primary": "room.json (RoomPlan parametric)"}
    else:
        p = workdir / Path(roles["room_usdz"][0]).name
        p.write_bytes(z.read(roles["room_usdz"][0]))
        V, F, N, meta, up = _load_usd(p)
        meta["primary"] = "room.usdz (RoomPlan parametric)"
    controls = []
    if "controls" in roles:
        controls = read_controls(z.read(roles["controls"][0]).decode("utf-8-sig"))
    out.update({"V": V, "F": F, "N": N, "up": up, "meta": meta, "roomplan": roomplan, "controls": controls})
    return out


# ------------------------------------------------------------------ entry
def load_scan(path: str, up: str | None = None, units_scale: float | None = None, workdir=None) -> dict:
    p = Path(path)
    if not p.exists():
        raise ScanError(f"scan not found: {path}")
    ext = p.suffix.lower()
    res = {"manifest": None, "roomplan": None, "controls": [], "warnings": []}
    if ext == ".zip":
        b = load_bundle(p, workdir)
        res.update(b)
        V, F, N, file_up = b["V"], b["F"], b["N"], b["up"]
    elif ext in (".usdz", ".usda", ".usdc", ".usd"):
        V, F, N, meta, file_up = _load_usd(p)
        res["meta"] = meta
    elif ext == ".json":
        items = parse_roomplan(json.loads(p.read_text()))
        V, F = roomplan_to_mesh(items)
        N, file_up = None, "y"
        res.update({"roomplan": items, "meta": {"format": "roomplan-json"}})
    elif ext in (".ply", ".obj", ".glb", ".gltf", ".stl", ".off"):
        V, F, N, meta = _load_trimesh(p)
        res["meta"] = meta
        file_up = "y" if ext in (".glb", ".gltf", ".obj", ".ply") else "z"
    else:
        raise ScanError(f"unsupported scan format {ext}")
    use_up = (up or "auto").lower()
    up_reason = "flag"
    if use_up == "auto":
        use_up, up_reason = file_up, "file convention"
        # sanity: the up axis extent should look like a storey height; else try the others
        ext_ = V.max(0) - V.min(0)
        axis = {"x": 0, "y": 1, "z": 2}
        if not (1.2 <= ext_[axis[use_up]] * (units_scale or 1) <= 8.0):
            cands = [a for a in ("y", "z", "x") if 1.2 <= ext_[axis[a]] * (units_scale or 1) <= 8.0]
            if cands:
                use_up, up_reason = cands[0], f"extent heuristic (file convention {file_up} gave {ext_[axis[file_up]]:.2f})"
    k = units_scale or 1.0
    Vz = _to_zup(V, use_up) * k
    Nz = _to_zup(N, use_up) if N is not None else None
    res.update({"V": Vz, "F": F, "N": Nz, "up_used": use_up, "up_reason": up_reason})
    res.setdefault("meta", {})["vertices"] = int(len(V))
    res["meta"]["faces"] = int(len(F)) if F is not None else 0
    if res.get("roomplan"):
        res["roomplan_openings"] = roomplan_openings(res["roomplan"])
        # RoomPlan items are in the same ARKit world frame as mesh.ply: convert the centres too
        for o in res["roomplan_openings"]:
            o["center_zup"] = (_to_zup(np.array([o["center"]]), "y")[0] * k).tolist()
            o["axis_zup"] = _to_zup(np.array([o["axis"]]), "y")[0].tolist()
    return res


def sample_points(V, F, N=None, density=600.0, max_points=1_500_000, seed=0):
    """Area-weighted surface samples with face normals. Point clouds pass through (normals may be None)."""
    rng = np.random.default_rng(seed)
    if F is None or len(F) == 0:
        P = V
        if len(P) > max_points:
            idx = rng.choice(len(P), max_points, replace=False)
            P = P[idx]
            N = N[idx] if N is not None else None
        return P, N, N is not None
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    cr = np.cross(B - A, C - A)
    area2 = np.linalg.norm(cr, axis=1)
    ok = area2 > 1e-12
    A, B, C, cr, area2 = A[ok], B[ok], C[ok], cr[ok], area2[ok]
    fn = cr / area2[:, None]
    total = area2.sum() / 2
    n = int(min(max_points, max(20000, total * density)))
    idx = rng.choice(len(A), n, p=area2 / area2.sum())
    r1 = np.sqrt(rng.random(n))
    r2 = rng.random(n)
    P = (1 - r1)[:, None] * A[idx] + (r1 * (1 - r2))[:, None] * B[idx] + (r1 * r2)[:, None] * C[idx]
    return P, fn[idx], True


def estimate_normals(P, voxel=0.10):
    """Unsigned normals for point clouds without normals: PCA per voxel."""
    key = np.floor(P / voxel).astype(np.int64)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    inv = inv.ravel()
    N = np.zeros_like(P)
    order = np.argsort(inv)
    bounds = np.r_[0, np.flatnonzero(np.diff(inv[order])) + 1, len(order)]
    for s, e in zip(bounds[:-1], bounds[1:]):
        ids = order[s:e]
        if len(ids) < 5:
            N[ids] = (0, 0, 1)
            continue
        Q = P[ids] - P[ids].mean(0)
        w, v = np.linalg.eigh(Q.T @ Q)
        N[ids] = v[:, 0]
    return N
