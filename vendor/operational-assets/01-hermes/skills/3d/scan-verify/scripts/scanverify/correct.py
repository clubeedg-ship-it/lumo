"""Apply approved face corrections to the plan.

DXF (foreign drawings): every vertex lying on the corrected face line (within the face extent) moves.
  * a vertex whose one neighbouring edge runs along the face and whose other edge does not slides along that
    other edge onto the shifted line (adjacent walls stretch, their direction is kept);
  * other points on the line (collinear vertices, LINE ends, ARC centres, DIMENSION defpoints, HATCH boundary
    vertices) translate perpendicular to the face.
  DIMENSIONs whose defpoints moved are re-rendered so their measurement follows. TEXT is never moved.
  This is "face" mode: only the surface the scanner measured moves; drawn wall thickness absorbs the change.

kira3d spec (plan.json): the whole wall run (centreline) moves by the face shift; room rects/polygons, door and
window `at` points and extra walls on that centreline follow. Thickness is kept.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import numpy as np


class _Line:
    def __init__(self, a, n, L, u, shift, tol, ext_tol):
        self.a, self.n, self.L, self.u, self.s = np.array(a), np.array(n), L, np.array(u), shift
        self.tol, self.ext = tol, ext_tol

    def on(self, p):
        d = np.array(p[:2]) - self.a
        return abs(d @ self.n) <= self.tol and -self.ext <= d @ self.u <= self.L + self.ext

    def translate(self, p):
        q = np.array(p[:2]) - self.n * self.s
        return float(q[0]), float(q[1])

    def slide(self, p, other):
        w = np.array(other[:2]) - np.array(p[:2])
        nw = np.linalg.norm(w)
        if nw < 1e-9:
            return self.translate(p)
        w /= nw
        wn = w @ self.n
        if abs(wn) < 0.2:
            return self.translate(p)
        lam = -self.s / wn - ((np.array(p[:2]) - self.a) @ self.n) / wn
        q = np.array(p[:2]) + lam * w
        return float(q[0]), float(q[1])


def _move_ring(pts, ln: _Line, closed=True):
    """pts: list of (x, y, ...). Returns new list + indices moved."""
    n = len(pts)
    on = [ln.on(p) for p in pts]
    out = [list(p) for p in pts]
    moved = []
    for i in range(n):
        if not on[i]:
            continue
        ip, inx = (i - 1) % n, (i + 1) % n
        has_p = closed or i > 0
        has_n = closed or i < n - 1
        prev_on = has_p and on[ip]
        next_on = has_n and on[inx]
        if prev_on and not next_on and has_n:
            x, y = ln.slide(pts[i], pts[inx])
        elif next_on and not prev_on and has_p:
            x, y = ln.slide(pts[i], pts[ip])
        else:
            x, y = ln.translate(pts[i])
        out[i][0], out[i][1] = x, y
        moved.append(i)
    return out, moved


def apply_dxf(src: str, dst: str, corrections: list[dict], unit_factor: float, tol_m=0.0008, ext_tol_m=0.002):
    import ezdxf
    doc = ezdxf.readfile(src)
    msp = doc.modelspace()
    k = unit_factor
    diff = []
    dims_before = {e.dxf.handle: e.get_measurement() for e in msp.query("DIMENSION")}
    touched_dims = set()
    for c in corrections:
        f = c["face"]
        a = np.array(f["a"]) / k
        u = (np.array(f["b"]) - np.array(f["a"])) / f["length"]
        ln = _Line(a, f["n"], f["length"] / k, u, c["shift_m"] / k, tol_m / k, ext_tol_m / k)
        for e in msp:
            t = e.dxftype()
            h = e.dxf.handle
            if t == "LWPOLYLINE":
                pts = list(e.get_points("xyseb"))
                new, mv = _move_ring(pts, ln, closed=e.closed)
                if mv:
                    e.set_points([tuple(p) for p in new], format="xyseb")
                    for i in mv:
                        diff.append({"face": f["id"], "entity": t, "handle": h, "layer": e.dxf.layer, "vertex": i,
                                     "from": [round(pts[i][0], 3), round(pts[i][1], 3)], "to": [round(new[i][0], 3), round(new[i][1], 3)]})
            elif t == "LINE":
                s_, e_ = (e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)
                os_, oe = ln.on(s_), ln.on(e_)
                if os_ and oe:
                    ns, ne = ln.translate(s_), ln.translate(e_)
                elif os_:
                    ns, ne = ln.slide(s_, e_), e_
                elif oe:
                    ns, ne = s_, ln.slide(e_, s_)
                else:
                    continue
                e.dxf.start = (ns[0], ns[1], e.dxf.start.z)
                e.dxf.end = (ne[0], ne[1], e.dxf.end.z)
                diff.append({"face": f["id"], "entity": t, "handle": h, "layer": e.dxf.layer,
                             "from": [[round(v, 3) for v in s_], [round(v, 3) for v in e_]],
                             "to": [[round(v, 3) for v in ns], [round(v, 3) for v in ne]]})
            elif t in ("ARC", "CIRCLE"):
                cc = (e.dxf.center.x, e.dxf.center.y)
                if ln.on(cc):
                    nc = ln.translate(cc)
                    e.dxf.center = (nc[0], nc[1], e.dxf.center.z)
                    diff.append({"face": f["id"], "entity": t, "handle": h, "layer": e.dxf.layer,
                                 "from": [round(v, 3) for v in cc], "to": [round(v, 3) for v in nc]})
            elif t == "HATCH":
                ch = 0
                for path in e.paths:
                    if hasattr(path, "vertices"):
                        pts = [tuple(v) for v in path.vertices]
                        new, mv = _move_ring(pts, ln, closed=True)
                        if mv:
                            path.vertices = [tuple(p) for p in new]
                            ch += len(mv)
                    elif hasattr(path, "edges"):
                        for ed in path.edges:
                            if ed.type.name == "LINE" if hasattr(ed.type, "name") else False:
                                s_, e_ = tuple(ed.start), tuple(ed.end)
                                if ln.on(s_) and ln.on(e_):
                                    ed.start, ed.end = ln.translate(s_), ln.translate(e_)
                                    ch += 2
                                elif ln.on(s_):
                                    ed.start = ln.slide(s_, e_)
                                    ch += 1
                                elif ln.on(e_):
                                    ed.end = ln.slide(e_, s_)
                                    ch += 1
                if ch:
                    diff.append({"face": f["id"], "entity": t, "handle": h, "layer": e.dxf.layer, "points_moved": ch})
            elif t == "DIMENSION":
                ch = []
                for attr in ("defpoint2", "defpoint3"):
                    p = e.dxf.get(attr)
                    if p is not None and ln.on((p.x, p.y)):
                        q = ln.translate((p.x, p.y))
                        e.dxf.set(attr, (q[0], q[1], p.z))
                        ch.append(attr)
                if ch:
                    touched_dims.add(h)
                    diff.append({"face": f["id"], "entity": t, "handle": h, "layer": e.dxf.layer, "defpoints": ch})
    for e in msp.query("DIMENSION"):
        if e.dxf.handle in touched_dims:
            try:
                e.override().render()
            except Exception as ex:  # noqa: BLE001
                diff.append({"entity": "DIMENSION", "handle": e.dxf.handle, "warning": f"re-render failed: {ex}"})
    dims_after = {e.dxf.handle: e.get_measurement() for e in msp.query("DIMENSION")}
    dim_changes = [{"handle": h, "layer": next((e.dxf.layer for e in msp.query("DIMENSION") if e.dxf.handle == h), None),
                    "before": round(dims_before[h] * k * 1000, 1), "after": round(dims_after[h] * k * 1000, 1),
                    "delta_mm": round((dims_after[h] - dims_before[h]) * k * 1000, 1)}
                   for h in dims_before if abs(dims_after[h] - dims_before[h]) * k > 1e-5]
    doc.header["$TDUPDATE"] = doc.header.get("$TDUPDATE", 0)
    doc.saveas(dst)
    aud = ezdxf.readfile(dst).audit()
    return {"diff": diff, "dimension_changes": dim_changes, "audit_errors": len(aud.errors), "audit_fixes": len(aud.fixes)}


# ------------------------------------------------------------------ kira3d spec
def apply_spec(src: str, dst: str, corrections: list[dict], model: dict):
    """Move whole wall centrelines. corrections: [{"face": face dict, "shift_m"}]."""
    from kira3d_core.spec import load_spec, resolve
    raw = json.loads(Path(src).read_text())
    k = 1000.0 if raw.get("units", "m") == "mm" else 1.0
    res = resolve(load_spec(src))
    walls = {w["id"]: w for w in res["walls"]}
    out = copy.deepcopy(raw)
    diff = []
    by_wall = {}
    for c in corrections:
        wid = c["face"]["ref"].get("wall")
        if not wid:
            diff.append({"face": c["face"]["id"], "warning": "face is not on a known wall run; skipped"})
            continue
        by_wall.setdefault(wid, []).append(c)
    for wid, cs in by_wall.items():
        w = walls[wid]
        # displacement of the centreline = outward shift of the measured face (mean if both faces measured)
        D = np.zeros(2)
        for c in cs:
            D += -np.array(c["face"]["n"]) * c["shift_m"]
        D /= len(cs)
        if len(cs) > 1:
            diff.append({"wall": wid, "warning": "both faces corrected; mean shift applied, thickness kept"})
        a = np.array(w["a"]) * k
        n = np.array(w["normal"])
        uu = np.array(w["dir"])
        Lw = w["length"] * k
        Dk = D * k
        tol = 0.5 if k == 1000 else 0.0005

        def on_line(p, ext=0.0):
            d = np.array(p, float) - a
            return abs(d @ n) <= tol + ext and -tol - 1e-9 <= d @ uu <= Lw + tol

        def on_inf_line(p):
            return abs((np.array(p, float) - a) @ n) <= tol

        for r in out["rooms"]:
            if "polygon" in r:
                for i, p in enumerate(r["polygon"]):
                    if on_inf_line(p):
                        q = [round(p[0] + Dk[0], 6), round(p[1] + Dk[1], 6)]
                        diff.append({"wall": wid, "room": r["id"], "vertex": i, "from": p, "to": q})
                        r["polygon"][i] = q
            else:
                x, y, wd, dp = r["rect"]
                before = list(r["rect"])
                if abs(n[1]) < 1e-6:  # vertical wall: x = const
                    X = a[0]
                    if abs(x - X) <= tol:
                        x, wd = x + Dk[0], wd - Dk[0]
                    elif abs(x + wd - X) <= tol:
                        wd = wd + Dk[0]
                elif abs(n[0]) < 1e-6:
                    Y = a[1]
                    if abs(y - Y) <= tol:
                        y, dp = y + Dk[1], dp - Dk[1]
                    elif abs(y + dp - Y) <= tol:
                        dp = dp + Dk[1]
                else:
                    r["polygon"] = [[x, y], [x + wd, y], [x + wd, y + dp], [x, y + dp]]
                    del r["rect"]
                    for i, p in enumerate(r["polygon"]):
                        if on_inf_line(p):
                            r["polygon"][i] = [p[0] + Dk[0], p[1] + Dk[1]]
                    continue
                r["rect"] = [round(v, 6) for v in (x, y, wd, dp)]
                if r["rect"] != before:
                    diff.append({"wall": wid, "room": r["id"], "rect_from": before, "rect_to": r["rect"]})
            if r.get("target"):
                diff.append({"room": r["id"], "note": "target sizes unchanged (they are the brief); compare with new net sizes"})
        for coll in ("doors", "windows"):
            for o in out.get(coll, []):
                th = w["thickness"] * k / 2 + tol
                d = np.array(o["at"], float) - a
                if abs(d @ n) <= th and -tol <= d @ uu <= Lw + tol:
                    q = [round(o["at"][0] + Dk[0], 6), round(o["at"][1] + Dk[1], 6)]
                    diff.append({"wall": wid, coll[:-1]: o["id"], "from": o["at"], "to": q})
                    o["at"] = q
                    if "hinge_at" in o:
                        o["hinge_at"] = [o["hinge_at"][0] + Dk[0], o["hinge_at"][1] + Dk[1]]
        for ew in out.get("extra_walls", []):
            for key in ("a", "b"):
                if on_inf_line(ew[key]):
                    ew[key] = [ew[key][0] + Dk[0], ew[key][1] + Dk[1]]
    prov = out.setdefault("provenance", {}) if isinstance(out.get("provenance", {}), dict) else {}
    prov["scan_verify"] = {"corrected_from": str(src), "walls_moved": sorted(by_wall)}
    out["provenance"] = prov
    Path(dst).write_text(json.dumps(out, indent=2))
    # validate + derived DXF via kira3d's own exporter
    from kira3d_core.dxf_io import spec_to_dxf
    res2 = resolve(load_spec(dst))
    dxf_path = str(Path(dst).with_suffix(".dxf"))
    spec_to_dxf(res2, dxf_path)
    import ezdxf
    aud = ezdxf.readfile(dxf_path).audit()
    nets = {r["id"]: {"net_width_mm": round(r["net_width"] * 1000, 1), "net_depth_mm": round(r["net_depth"] * 1000, 1)}
            for r in res2["rooms"]}
    nets0 = {r["id"]: {"net_width_mm": round(r["net_width"] * 1000, 1), "net_depth_mm": round(r["net_depth"] * 1000, 1)}
             for r in res["rooms"]}
    return {"diff": diff, "corrected_spec": dst, "corrected_dxf": dxf_path, "audit_errors": len(aud.errors),
            "audit_fixes": len(aud.fixes), "net_sizes_before": nets0, "net_sizes_after": nets}
