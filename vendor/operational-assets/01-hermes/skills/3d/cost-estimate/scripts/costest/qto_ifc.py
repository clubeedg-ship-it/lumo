"""Quantity takeoff from an IFC model (IfcSpace / IfcDoor / IfcWindow / IfcColumn), via IfcOpenShell.

Geometry comes from the IfcOpenShell geometry kernel (world coordinates):
  space footprint = union of the space's downward-facing triangles (its floor), height = z extent.
Doors/windows: OverallWidth x OverallHeight; a door/window touches a space when its centre lies within
0.35 m of the space footprint (half a wall + margin). Columns: IfcColumn footprint inside a space.
Qto_SpaceBaseQuantities (if present) is reported next to the computed value as a cross-check.
"""
from __future__ import annotations

import numpy as np
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from .common import InputError, fmt, q


def _shape(settings, el):
    import ifcopenshell.geom
    sh = ifcopenshell.geom.create_shape(settings, el)
    v = np.array(sh.geometry.verts, dtype=float).reshape(-1, 3)
    f = np.array(sh.geometry.faces, dtype=int).reshape(-1, 3)
    return v, f


def _footprint(v, f):
    z0 = v[:, 2].min()
    tris = []
    for a, b, c in f:
        P = v[[a, b, c]]
        if np.all(np.abs(P[:, 2] - z0) < 1e-4):
            T = Polygon(P[:, :2])
            if T.area > 1e-9:
                tris.append(T.buffer(1e-7))
    if not tris:
        tris = [Polygon(v[[a, b, c]][:, :2]).buffer(1e-7) for a, b, c in f if Polygon(v[[a, b, c]][:, :2]).area > 1e-9]
    fp = unary_union(tris).buffer(-1e-7)
    if fp.geom_type == "MultiPolygon":
        fp = max(fp.geoms, key=lambda g: g.area)
    return fp.simplify(1e-5)


def takeoff_ifc(path: str, source_ref: str) -> dict:
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.element as ue
    m = ifcopenshell.open(path)
    st = ifcopenshell.geom.settings()
    st.set("use-world-coords", True)
    spaces = m.by_type("IfcSpace")
    if not spaces:
        raise InputError("IFC has no IfcSpace; cannot do a room takeoff", ["IfcSpace"])
    sp = []
    amb = []
    for s in spaces:
        v, f = _shape(st, s)
        fp = _footprint(v, f)
        H = float(v[:, 2].max() - v[:, 2].min())
        qto = ue.get_psets(s).get("Qto_SpaceBaseQuantities", {})
        sp.append({"el": s, "id": s.Name or s.GlobalId, "name": s.LongName or s.Name or s.GlobalId, "fp": fp,
                   "H": H, "qto": qto})
    ops = []
    for cls, kind in (("IfcDoor", "door"), ("IfcWindow", "window")):
        for el in m.by_type(cls):
            w, h = el.OverallWidth, el.OverallHeight
            ps = ue.get_psets(el).get("Kira3D_Opening", {})
            try:
                v, _ = _shape(st, el)
                c = ((v[:, 0].min() + v[:, 0].max()) / 2, (v[:, 1].min() + v[:, 1].max()) / 2)
            except Exception:  # noqa: BLE001
                c = None
            if "CentreX" in ps:
                c = (ps["CentreX"], ps["CentreY"])
            if w is None or h is None or c is None:
                amb.append(f"{cls} {el.Name or el.GlobalId}: no OverallWidth/OverallHeight/placement; ignored")
                continue
            rooms = [s["id"] for s in sp if s["fp"].distance(Point(c)) < 0.35]
            ops.append({"id": el.Name or el.GlobalId, "kind": kind, "width": float(w), "height": float(h),
                        "rooms": rooms, "source": f"{source_ref}#{el.GlobalId}"})
    colrec = []
    for el in m.by_type("IfcColumn"):
        v, f = _shape(st, el)
        fp = _footprint(v, f)
        host = next((s for s in sp if s["fp"].buffer(0.01).contains(fp.centroid)), None)
        colrec.append({"id": el.Name or el.GlobalId, "fp": fp, "room": host["id"] if host else None,
                       "H": float(v[:, 2].max() - v[:, 2].min())})
    rooms_out = []
    for s in sp:
        rid, fp, H = s["id"], s["fp"], s["H"]
        A, P = fp.area, fp.length
        doors = [o for o in ops if o["kind"] == "door" and rid in o["rooms"]]
        wins = [o for o in ops if o["kind"] == "window" and rid in o["rooms"]]
        cols = [c for c in colrec if c["room"] == rid]
        src = [f"IfcSpace:{s['el'].GlobalId}"]
        dsrc = [f"door:{o['id']}" for o in doors]
        wsrc = [f"window:{o['id']}" for o in wins]
        dw = sum(o["width"] for o in doors)
        da = sum(o["width"] * o["height"] for o in doors)
        ww = sum(o["width"] for o in wins)
        wa = sum(o["width"] * o["height"] for o in wins)
        cl = sum(c["fp"].length for c in cols)
        cfp = sum(c["fp"].area for c in cols)
        gwa = P * H
        nfa_note = f"Qto_SpaceBaseQuantities.NetFloorArea = {s['qto'].get('NetFloorArea')}" if s["qto"] else None
        qs = {
            "vvo_area": q(A, "m2", "area(IfcSpace floor footprint)", src, note=nfa_note),
            "net_floor_area": q(A - cfp, "m2", f"footprint {fmt(A)} - column footprints {fmt(cfp)}", src),
            "ceiling_area": q(A - cfp, "m2", "= net_floor_area (flat ceiling)", src),
            "perimeter": q(P + cl, "m", f"footprint perimeter {fmt(P)} + column faces {fmt(cl)}", src),
            "wall_face_length": q(P, "m", "perimeter(IfcSpace footprint)", src),
            "door_count": q(len(doors), "un", "IfcDoor within 0.35 m of the space", dsrc),
            "door_width_total": q(dw, "m", " + ".join(f"{fmt(o['width'])} [{o['id']}]" for o in doors) or "0", dsrc),
            "door_area": q(da, "m2", " + ".join(f"{fmt(o['width'])}x{fmt(o['height'])} [{o['id']}]" for o in doors) or "0", dsrc),
            "window_count": q(len(wins), "un", "IfcWindow within 0.35 m of the space", wsrc),
            "window_width_total": q(ww, "m", " + ".join(f"{fmt(o['width'])} [{o['id']}]" for o in wins) or "0", wsrc),
            "window_area": q(wa, "m2", " + ".join(f"{fmt(o['width'])}x{fmt(o['height'])} [{o['id']}]" for o in wins) or "0", wsrc),
            "skirting_length": q(P + cl - dw, "m", f"perimeter {fmt(P + cl)} - door widths {fmt(dw)}", src + dsrc),
            "gross_wall_area": q(gwa, "m2", f"wall faces {fmt(P)} x height {fmt(H)}", src),
            "opening_area": q(da + wa, "m2", f"door_area {fmt(da)} + window_area {fmt(wa)}", dsrc + wsrc),
            "net_wall_area": q(gwa - da - wa, "m2", f"gross {fmt(gwa)} - openings {fmt(da + wa)}", src + dsrc + wsrc),
            "column_count": q(len(cols), "un", "IfcColumn inside the space", [f"column:{c['id']}" for c in cols]),
            "column_face_length": q(cl, "m", "sum(column footprint perimeters)", [f"column:{c['id']}" for c in cols]),
            "column_face_area": q(sum(c["fp"].length * c["H"] for c in cols), "m2", "sum(column perimeter x column height)",
                                  [f"column:{c['id']}" for c in cols]),
        }
        rooms_out.append({"id": rid, "name": s["name"], "level": "IFC", "height": round(H, 4),
                          "height_source": "IfcSpace body z-extent",
                          "net_polygon": [[round(x, 4), round(y, 4)] for x, y in fp.exterior.coords[:-1]],
                          "quantities": qs})
    return {"rooms": rooms_out, "openings": [{k: v for k, v in o.items()} for o in ops],
            "columns": [{"id": c["id"], "room": c["room"], "footprint_area": round(c["fp"].area, 4)} for c in colrec],
            "levels": [{"id": "IFC", "name": m.by_type("IfcProject")[0].Name if m.by_type("IfcProject") else "IFC"}],
            "ambiguities": amb,
            "assumptions": ["space height = IfcSpace body z extent; flat ceilings",
                            "a door/window belongs to every space whose footprint is within 0.35 m of its centre"]}
