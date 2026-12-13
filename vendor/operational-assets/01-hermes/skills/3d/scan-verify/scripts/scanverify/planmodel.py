"""Plan -> PlanModel: the geometry a scanner can see, in metres, plan coordinates.

PlanModel (plain dict, JSON-serialisable):
  {"source": {...}, "unit_factor": dxf-units->m, "levels": {name: Level}}
  Level = {"faces": [Face], "rooms": [Room], "dims": [Dim], "openings": [Opening], "bbox": [x0,y0,x1,y1]}
  Face  = {"id", "a":[x,y], "b":[x,y], "n":[nx,ny] (unit, points INTO free space = the side a scanner stands on),
           "length", "kind": "room"|"solid", "room": room id or None, "height": plan height (m) or None,
           "ref": {...}  (where it came from: spec wall id / DXF entity handle + edge index)}
  Room  = {"id", "name", "polygon": [[x,y]...] free-space polygon, "heights": [plan heights m], "labels": [...]}
  Dim   = {"id", "label", "p1", "p2", "kind": "linear"|"aligned", "u": [ux,uy] (measuring direction),
           "plan_value" (m), "scaled": bool, "ref"}
  Opening = {"id", "kind": door|window|opening, "face", "t0", "t1" (m along face from a), "z0", "z1" (m or None)}

Two adapters:
  * kira3d spec (plan.json / .yaml)  -> faces = inner faces of every room (net polygon edges)
  * DXF  -> faces = edges of closed polylines on face layers (default: outline_VVO + columns, else walls).
           kira3d DXFs (layer A-AREA) are converted through kira3d's own dxf_to_spec first.
"""
from __future__ import annotations

import math
import re
import sys
from collections import Counter
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon

K3D = Path.home() / ".hermes" / "skills" / "3d" / "kira3d" / "scripts"
if str(K3D) not in sys.path:
    sys.path.insert(0, str(K3D))


class PlanError(Exception):
    """Plan cannot be read / interpreted (exit 2)."""


def _unit(v):
    L = math.hypot(v[0], v[1])
    return (v[0] / L, v[1] / L)


def _face(fid, a, b, n, kind, room=None, height=None, ref=None):
    L = math.hypot(b[0] - a[0], b[1] - a[1])
    return {"id": fid, "a": [round(a[0], 6), round(a[1], 6)], "b": [round(b[0], 6), round(b[1], 6)],
            "n": [round(n[0], 9), round(n[1], 9)], "length": round(L, 6), "kind": kind, "room": room,
            "height": height, "ref": ref or {}}


def _compass(n_out):
    """Outward normal -> N/E/S/W/NE.. label (plan +Y = north)."""
    ang = math.degrees(math.atan2(n_out[1], n_out[0])) % 360
    names = ["E", "NE", "N", "NW", "W", "SW", "S", "SE"]
    return names[int(((ang + 22.5) % 360) // 45)]


# ====================================================================== kira3d spec
def load_spec_model(path: str) -> dict:
    from kira3d_core.spec import load_spec, resolve
    spec = load_spec(path)
    res = resolve(spec)
    return spec_model_from_resolved(res, path)


def spec_model_from_resolved(res: dict, path: str = "") -> dict:
    d = res["defaults"]
    H = float(d["wall_height"])
    walls = {w["id"]: w for w in res["walls"]}
    faces, rooms, dims, openings = [], [], [], []
    used = Counter()
    for r in res["rooms"]:
        poly = Polygon(r["net_polygon"])
        if not poly.exterior.is_ccw:
            poly = Polygon(list(poly.exterior.coords)[::-1])
        poly = poly.simplify(1e-5)
        rooms.append({"id": r["id"], "name": r["name"], "polygon": [list(p) for p in poly.exterior.coords[:-1]],
                      "heights": [H], "labels": []})
        c = list(poly.exterior.coords)[:-1]
        for i in range(len(c)):
            a, b = c[i], c[(i + 1) % len(c)]
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            if L < 0.05:
                continue
            u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
            n_in = (-u[1], u[0])  # CCW -> interior on the left
            lab = _compass((-n_in[0], -n_in[1]))
            used[(r["id"], lab)] += 1
            fid = f"{r['id']}.{lab}" + (f"{used[(r['id'], lab)]}" if used[(r["id"], lab)] > 1 else "")
            # which wall run is this face on? parallel, at thickness/2 from the centreline, overlapping
            wid, best = None, 1e9
            mid = Point((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            for w in res["walls"]:
                cross = abs(w["dir"][0] * u[1] - w["dir"][1] * u[0])
                if cross > 1e-3:
                    continue
                ls = LineString([w["a"], w["b"]])
                dist = ls.distance(mid)
                if abs(dist - w["thickness"] / 2) < 0.01 and dist < best:
                    best, wid = dist, w["id"]
            faces.append(_face(fid, a, b, n_in, "room", r["id"], H, {"type": "spec", "wall": wid, "room": r["id"]}))
        bx = r["net_bbox"]
        cy, cx = (bx[1] + bx[3]) / 2, (bx[0] + bx[2]) / 2
        t = r.get("target") or {}
        dims.append({"id": f"{r['id']}.width", "label": f"{r['name']} net width", "p1": [bx[0], cy], "p2": [bx[2], cy],
                     "kind": "linear", "u": [1.0, 0.0], "plan_value": round(bx[2] - bx[0], 6), "scaled": False,
                     "target": t.get("net_width"), "ref": {"type": "spec-room", "room": r["id"]}})
        dims.append({"id": f"{r['id']}.depth", "label": f"{r['name']} net depth", "p1": [cx, bx[1]], "p2": [cx, bx[3]],
                     "kind": "linear", "u": [0.0, 1.0], "plan_value": round(bx[3] - bx[1], 6), "scaled": False,
                     "target": t.get("net_depth"), "ref": {"type": "spec-room", "room": r["id"]}})
    # openings -> faces on either side of their wall
    for o in res["openings"]:
        w = walls[o["wall"]]
        ux, uy = w["dir"]
        p0 = (w["a"][0] + ux * o["s0"], w["a"][1] + uy * o["s0"])
        p1 = (w["a"][0] + ux * o["s1"], w["a"][1] + uy * o["s1"])
        for f in faces:
            if f["ref"].get("wall") != w["id"]:
                continue
            fa, fb = f["a"], f["b"]
            fu = _unit((fb[0] - fa[0], fb[1] - fa[1]))
            t0 = (p0[0] - fa[0]) * fu[0] + (p0[1] - fa[1]) * fu[1]
            t1 = (p1[0] - fa[0]) * fu[0] + (p1[1] - fa[1]) * fu[1]
            t0, t1 = min(t0, t1), max(t0, t1)
            t0c, t1c = max(t0, 0.0), min(t1, f["length"])
            if t1c - t0c < 0.05:
                continue
            openings.append({"id": o["id"], "kind": o["kind"], "face": f["id"], "t0": round(t0c, 6), "t1": round(t1c, 6),
                             "z0": round(o["z0"], 6), "z1": round(o["z0"] + o["height"], 6), "source": "plan"})
    xs = [p for f in faces for p in (f["a"][0], f["b"][0])]
    ys = [p for f in faces for p in (f["a"][1], f["b"][1])]
    lvl = {"faces": faces, "rooms": rooms, "dims": dims, "openings": openings,
           "bbox": [min(xs), min(ys), max(xs), max(ys)], "default_height": H}
    return {"source": {"type": "spec", "path": str(path), "name": res.get("name")}, "unit_factor": 1.0,
            "levels": {"main": lvl}}


# ====================================================================== DXF
_UNITS = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0}


def _closed_polys(msp, layers):
    out = []
    for e in msp:
        if e.dxf.layer not in layers:
            continue
        t = e.dxftype()
        if t == "LWPOLYLINE" and e.closed:
            pts = [(p[0], p[1]) for p in e.get_points("xy")]
        elif t == "POLYLINE" and e.is_closed:
            pts = [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices]
        else:
            continue
        # drop duplicate consecutive points
        clean = []
        for p in pts:
            p = (float(p[0]), float(p[1]))
            if not clean or math.hypot(p[0] - clean[-1][0], p[1] - clean[-1][1]) > 1e-6:
                clean.append(p)
        if len(clean) > 2 and math.hypot(clean[0][0] - clean[-1][0], clean[0][1] - clean[-1][1]) < 1e-6:
            clean.pop()
        if len(clean) >= 3:
            out.append({"handle": e.dxf.handle, "layer": e.dxf.layer, "pts": clean})
    return out


def _texts(msp, layers=None):
    out = []
    for e in msp.query("TEXT MTEXT"):
        if layers and e.dxf.layer not in layers:
            continue
        txt = e.dxf.text if e.dxftype() == "TEXT" else e.plain_text()
        ins = e.dxf.insert
        out.append({"text": txt.strip(), "x": ins.x, "y": ins.y, "layer": e.dxf.layer})
    return out


def load_dxf_model(path: str, face_layers=None, solid_layers=None, units: str | None = None,
                   default_height: float = 2.6) -> dict:
    import ezdxf
    try:
        doc = ezdxf.readfile(path)
    except Exception as e:  # noqa: BLE001
        raise PlanError(f"cannot read DXF {path}: {e}") from e
    msp = doc.modelspace()
    layer_names = {lay.dxf.name for lay in doc.layers}
    if "A-AREA" in layer_names and not face_layers:
        # kira3d-exported DXF: use kira3d's importer -> spec -> faces from net room polygons
        from kira3d_core.dxf_io import dxf_to_spec
        from kira3d_core.spec import resolve, validate, _scale_lengths
        spec, _rep = dxf_to_spec(path)
        validate(spec)
        if spec.get("units", "m") == "mm":
            _scale_lengths(spec, 0.001)
            spec["units"] = "m"
        m = spec_model_from_resolved(resolve(spec), path)
        m["source"]["type"] = "kira3d-dxf"
        return m
    if units:
        k = {"mm": 0.001, "cm": 0.01, "m": 1.0}[units]
    else:
        k = _UNITS.get(doc.header.get("$INSUNITS", 0))
        if k is None:
            ext = msp.query("LWPOLYLINE LINE")
            span = max((abs(v) for e in ext for v in (e.dxf.get("start", (0, 0))[0] if e.dxftype() == "LINE" else 0,)), default=0)
            k = 0.001 if span > 300 else 1.0
    if not face_layers:
        if "outline_VVO" in layer_names:
            face_layers = ["outline_VVO"]
            # columns and walls polygons are solids; walls adds thin partitions that have no VVO outline
            solid_layers = solid_layers or [n for n in ("columns", "walls") if n in layer_names]
        else:
            face_layers = [n for n in ("walls", "A-WALL", "WALLS", "MUREN") if n in layer_names]
            solid_layers = solid_layers or []
            if not face_layers:
                raise PlanError(f"no face layer found; layers are {sorted(layer_names)}. Pass --face-layers")
            # wall layers hold solids
            solid_layers = list(face_layers) + list(solid_layers)
    solid_layers = list(solid_layers or [])
    polys = _closed_polys(msp, set(face_layers) | set(solid_layers))
    for p in polys:
        p["pts"] = [(x * k, y * k) for x, y in p["pts"]]
        P = Polygon(p["pts"])
        if not P.is_valid:
            P = P.buffer(0)
        p["poly"] = P
        p["area"] = P.area
    # nesting depth among face-layer polygons -> room (even) / solid (odd); solid layers always solid
    for p in polys:
        depth = 0
        for q in polys:
            if q is p or q["layer"] in solid_layers or q["area"] <= p["area"]:
                continue
            if q["poly"].buffer(0.005).contains(p["poly"]):
                depth += 1
        p["solid"] = (p["layer"] in solid_layers) or (depth % 2 == 1)
    rooms_p = [p for p in polys if not p["solid"]]
    if not rooms_p:
        raise PlanError("no free-space (room) polygon found on face layers " + ", ".join(face_layers))
    # level clustering: rooms whose bboxes are within 0.5 m
    groups = []
    for p in rooms_p:
        b = p["poly"].bounds
        hit = None
        for g in groups:
            gb = g["bbox"]
            if b[0] - 0.5 <= gb[2] and gb[0] - 0.5 <= b[2] and b[1] - 0.5 <= gb[3] and gb[1] - 0.5 <= b[3]:
                hit = g
                break
        if hit is None:
            groups.append({"rooms": [p], "bbox": list(b)})
        else:
            hit["rooms"].append(p)
            gb = hit["bbox"]
            hit["bbox"] = [min(gb[0], b[0]), min(gb[1], b[1]), max(gb[2], b[2]), max(gb[3], b[3])]
    texts = _texts(msp)
    for t in texts:
        t["x"] *= k
        t["y"] *= k
    levels = {}
    for gi, g in enumerate(sorted(groups, key=lambda g: g["bbox"][0])):
        words = Counter()
        for t in texts:
            if any(r["poly"].contains(Point(t["x"], t["y"])) for r in g["rooms"]):
                for w in re.findall(r"[A-Za-z][A-Za-z\-]{2,}", t["text"]):
                    if w.lower() not in ("bvo", "vvo", "stair", "corridor", "outside", "ceiling", "zone", "line", "drawn"):
                        words[w.lower()] += 1
        name = words.most_common(1)[0][0] if words else f"L{gi + 1}"
        if name in levels:
            name = f"{name}{gi + 1}"
        g["name"] = name
        levels[name] = g
    model = {"source": {"type": "dxf", "path": str(path), "face_layers": face_layers, "solid_layers": solid_layers,
                        "insunits": doc.header.get("$INSUNITS", 0)},
             "unit_factor": k, "levels": {}}
    hre = re.compile(r"h\s*=\s*([0-9]+(?:[.,][0-9]+)?)\s*(mm|cm|m)?", re.I)
    all_faces = []
    for name, g in levels.items():
        gb = g["bbox"]
        lv_rooms = []
        for ri, r in enumerate(g["rooms"]):
            heights, labels = [], []
            for t in texts:
                if r["poly"].buffer(0.01).contains(Point(t["x"], t["y"])):
                    for m in hre.finditer(t["text"]):
                        v = float(m.group(1).replace(",", "."))
                        unit = (m.group(2) or "m").lower()
                        v = v * {"mm": 0.001, "cm": 0.01, "m": 1.0}[unit]
                        if 1.0 < v < 15:
                            heights.append(round(v, 4))
                            labels.append({"h": round(v, 4), "x": t["x"], "y": t["y"]})
                    if not hre.search(t["text"]) and t["layer"] in ("room_labels", "A-AREA-IDEN"):
                        pass
            rname = None
            for t in texts:
                if t["layer"] in ("room_labels", "A-AREA-IDEN") and r["poly"].contains(Point(t["x"], t["y"])) and not hre.search(t["text"]):
                    rname = t["text"]
                    break
            lv_rooms.append({"id": f"{name}.R{ri + 1}", "name": rname or f"{name} room {ri + 1}",
                             "polygon": [list(map(lambda v: round(v, 6), p)) for p in Polygon(r["pts"]).exterior.coords[:-1]],
                             "heights": heights, "labels": labels, "handle": r["handle"]})
        # members: room polys + solids inside the level bbox
        members = list(g["rooms"]) + [p for p in polys if p["solid"] and
                                      any(rr["poly"].buffer(0.05).intersects(p["poly"]) for rr in g["rooms"])]
        faces = []
        for p in members:
            P = Polygon(p["pts"])
            ccw = P.exterior.is_ccw
            pts = p["pts"]
            nP = len(pts)
            room_of = None
            if not p["solid"]:
                room_of = next(rr["id"] for rr, src in zip(lv_rooms, g["rooms"]) if src is p)
            for i in range(nP):
                a, b = pts[i], pts[(i + 1) % nP]
                L = math.hypot(b[0] - a[0], b[1] - a[1])
                if L < 0.05:
                    continue
                u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
                left = (-u[1], u[0])
                inside = left if ccw else (-left[0], -left[1])  # normal pointing into the polygon
                n = inside if not p["solid"] else (-inside[0], -inside[1])
                # dedupe against existing faces (same line, same normal, >60 % overlap)
                dup = False
                for f in faces:
                    if f["n"][0] * n[0] + f["n"][1] * n[1] < 0.999:
                        continue
                    fa, fb = f["a"], f["b"]
                    off = (a[0] - fa[0]) * f["n"][0] + (a[1] - fa[1]) * f["n"][1]
                    if abs(off) > 0.002:
                        continue
                    fu = _unit((fb[0] - fa[0], fb[1] - fa[1]))
                    ta = sorted([0, f["length"]])
                    tb = sorted([(a[0] - fa[0]) * fu[0] + (a[1] - fa[1]) * fu[1], (b[0] - fa[0]) * fu[0] + (b[1] - fa[1]) * fu[1]])
                    ov = min(ta[1], tb[1]) - max(ta[0], tb[0])
                    if ov > 0.6 * min(L, f["length"]):
                        dup = True
                        break
                if dup:
                    continue
                pieces = [(a, b)]
                if p["solid"]:
                    # keep only the part of a solid's face that borders free space of this level
                    from shapely.ops import unary_union
                    free = unary_union([rr["poly"] for rr in g["rooms"]])
                    sh = LineString([(a[0] + n[0] * 0.02, a[1] + n[1] * 0.02), (b[0] + n[0] * 0.02, b[1] + n[1] * 0.02)])
                    inter = sh.intersection(free)
                    pieces = []
                    for gg in getattr(inter, "geoms", [inter]):
                        if gg.is_empty or gg.geom_type != "LineString" or gg.length < 0.05:
                            continue
                        c0, c1 = gg.coords[0], gg.coords[-1]
                        q0 = (c0[0] - n[0] * 0.02, c0[1] - n[1] * 0.02)
                        q1 = (c1[0] - n[0] * 0.02, c1[1] - n[1] * 0.02)
                        if (q1[0] - q0[0]) * u[0] + (q1[1] - q0[1]) * u[1] < 0:
                            q0, q1 = q1, q0
                        pieces.append((q0, q1))
                for (qa, qb) in pieces:
                    faces.append(_face(None, qa, qb, n, "solid" if p["solid"] else "room", room_of, None,
                                       {"type": "dxf", "handle": p["handle"], "layer": p["layer"], "edge": i,
                                        "clipped": bool(p["solid"] and (qa != a or qb != b))}))
        for i, f in enumerate(faces):
            f["id"] = f"{name}.F{i + 1:02d}"
        # plan height per face: nearest height label of the face's room (solids: the room they stand in)
        for f in faces:
            mx, my = (f["a"][0] + f["b"][0]) / 2, (f["a"][1] + f["b"][1]) / 2
            rr = next((r for r in lv_rooms if r["id"] == f["room"]), None)
            if rr is None:
                P_ = Point(mx + f["n"][0] * 0.05, my + f["n"][1] * 0.05)
                rr = next((r for r in lv_rooms if Polygon(r["polygon"]).buffer(0.01).contains(P_)), None)
                if rr is not None:
                    f["room"] = rr["id"]
            if rr is not None and rr["labels"]:
                f["height"] = min(rr["labels"], key=lambda lab: math.hypot(lab["x"] - mx, lab["y"] - my))["h"]
        model["levels"][name] = {"faces": faces, "rooms": lv_rooms, "dims": [], "openings": [],
                                 "bbox": [round(v, 6) for v in gb], "default_height": default_height}
        all_faces += faces
    # ---- dimensions
    di = 0
    for e in msp.query("DIMENSION"):
        try:
            dt = e.dimtype & 7
        except Exception:  # noqa: BLE001
            continue
        if dt not in (0, 1):
            continue
        p1 = (e.dxf.defpoint2.x * k, e.dxf.defpoint2.y * k)
        p2 = (e.dxf.defpoint3.x * k, e.dxf.defpoint3.y * k)
        if dt == 0:
            ang = math.radians(e.dxf.get("angle", 0.0))
            u = (math.cos(ang), math.sin(ang))
            kind = "linear"
        else:
            u = _unit((p2[0] - p1[0], p2[1] - p1[1]))
            kind = "aligned"
        val = abs((p2[0] - p1[0]) * u[0] + (p2[1] - p1[1]) * u[1])
        lvl = None
        for name, g in levels.items():
            gb = g["bbox"]
            if all(gb[0] - 0.5 <= q[0] <= gb[2] + 0.5 and gb[1] - 0.5 <= q[1] <= gb[3] + 0.5 for q in (p1, p2)):
                lvl = name
                break
        if lvl is None:
            continue
        di += 1
        txt = e.dxf.get("text", "<>")
        label = f"{val:.2f} m" if txt in ("", "<>") else txt
        model["levels"][lvl]["dims"].append({"id": f"D{di:02d}", "label": label, "p1": [p1[0], p1[1]], "p2": [p2[0], p2[1]],
                                             "kind": kind, "u": [u[0], u[1]], "plan_value": round(val, 6),
                                             "scaled": "scaled" in e.dxf.layer.lower(),
                                             "ref": {"type": "dxf", "handle": e.dxf.handle, "layer": e.dxf.layer}})
    # ---- openings: door arcs + window lines near faces
    door_layers = {n for n in layer_names if n.lower() in ("doors", "a-door", "deuren")}
    win_layers = {n for n in layer_names if n.lower() in ("windows", "a-glaz", "ramen")}
    oi = Counter()
    for name, lv in model["levels"].items():
        faces = lv["faces"]

        def nearest_face(pt, direction=None, maxd=0.40):
            best = None
            for f in faces:
                fa = f["a"]
                fu = _unit((f["b"][0] - fa[0], f["b"][1] - fa[1]))
                if direction is not None and abs(fu[0] * direction[1] - fu[1] * direction[0]) > 0.05:
                    continue
                t = (pt[0] - fa[0]) * fu[0] + (pt[1] - fa[1]) * fu[1]
                dn = abs((pt[0] - fa[0]) * f["n"][0] + (pt[1] - fa[1]) * f["n"][1])
                if -0.05 <= t <= f["length"] + 0.05 and dn <= maxd and (best is None or dn < best[0]):
                    best = (dn, f, t, fu)
            return best
        gb = lv["bbox"]
        for e in msp.query("ARC"):
            if e.dxf.layer not in door_layers:
                continue
            c = (e.dxf.center.x * k, e.dxf.center.y * k)
            if not (gb[0] - 0.5 <= c[0] <= gb[2] + 0.5 and gb[1] - 0.5 <= c[1] <= gb[3] + 0.5):
                continue
            r = e.dxf.radius * k
            ends = [(c[0] + r * math.cos(math.radians(a)), c[1] + r * math.sin(math.radians(a)))
                    for a in (e.dxf.start_angle, e.dxf.end_angle)]
            best = None
            for ep in ends:
                d = _unit((ep[0] - c[0], ep[1] - c[1]))
                nf = nearest_face(((c[0] + ep[0]) / 2, (c[1] + ep[1]) / 2), d)
                if nf and (best is None or nf[0] < best[0]):
                    best = nf
            if not best:
                continue
            _, f, tm, fu = best
            t0, t1 = max(0.0, tm - r / 2), min(f["length"], tm + r / 2)
            oi[name] += 1
            lv["openings"].append({"id": f"{name}.O{oi[name]:02d}", "kind": "door", "face": f["id"], "t0": round(t0, 6),
                                   "t1": round(t1, 6), "z0": 0.0, "z1": None, "source": "plan",
                                   "ref": {"handle": e.dxf.handle}})
        for e in msp.query("LINE"):
            if e.dxf.layer not in win_layers:
                continue
            a = (e.dxf.start.x * k, e.dxf.start.y * k)
            b = (e.dxf.end.x * k, e.dxf.end.y * k)
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            if L < 0.3:
                continue
            mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if not (gb[0] - 0.5 <= mid[0] <= gb[2] + 0.5 and gb[1] - 0.5 <= mid[1] <= gb[3] + 0.5):
                continue
            nf = nearest_face(mid, _unit((b[0] - a[0], b[1] - a[1])), 0.45)
            if not nf:
                continue
            _, f, tm, fu = nf
            ta = (a[0] - f["a"][0]) * fu[0] + (a[1] - f["a"][1]) * fu[1]
            tb = (b[0] - f["a"][0]) * fu[0] + (b[1] - f["a"][1]) * fu[1]
            t0, t1 = max(0.0, min(ta, tb)), min(f["length"], max(ta, tb))
            # merge with an existing window on the same face (parallel glazing lines)
            dup = next((o for o in lv["openings"] if o["face"] == f["id"] and o["kind"] == "window"
                        and min(o["t1"], t1) - max(o["t0"], t0) > 0.5 * (t1 - t0)), None)
            if dup:
                continue
            oi[name] += 1
            lv["openings"].append({"id": f"{name}.O{oi[name]:02d}", "kind": "window", "face": f["id"], "t0": round(t0, 6),
                                   "t1": round(t1, 6), "z0": None, "z1": None, "source": "plan",
                                   "ref": {"handle": e.dxf.handle}})
    return model


def load_plan(path: str, **kw) -> dict:
    p = Path(path)
    if not p.exists():
        raise PlanError(f"plan not found: {path}")
    if p.suffix.lower() in (".json", ".yaml", ".yml"):
        try:
            return load_spec_model(str(p))
        except Exception as e:  # noqa: BLE001
            raise PlanError(f"cannot load kira3d spec {path}: {e}") from e
    if p.suffix.lower() == ".dxf":
        return load_dxf_model(str(p), **kw)
    raise PlanError(f"unsupported plan type {p.suffix} (use plan.json or .dxf)")


def face_frame(f):
    """(a, u, n, L) numpy-free helpers."""
    a = f["a"]
    u = _unit((f["b"][0] - a[0], f["b"][1] - a[1]))
    return a, u, f["n"], f["length"]
