"""Quantity takeoff from a layered *measured* DXF (NEN 2580 outlines), e.g. a plan traced from a
measuring-app export.

Layer convention (all optional except outline_VVO):
  outline_BVO   closed polylines, one per level (gross floor area, BVO)
  outline_VVO   closed polylines: OUTER ones = usable floor of a space; ones lying INSIDE another
                VVO polygon = elements the VVO excludes (columns, stub walls, stair openings)
  walls, columns, stairs   closed polylines (used to classify VVO holes and free-standing elements)
  doors         ARC (hinge = centre, radius = leaf width) [+ LINE leaf]; closed polylines = passages
  windows       LINE / closed polyline glazing symbols
  room_labels   TEXT: a name ("winkel") and/or a height "h=3.02m" ("h=3.02m/" + "h=2.75m" stacked = one label)
  notes         LINE entities = ceiling-zone split lines (they cut a space into height zones)

Zones: every outer VVO polygon is a space. It is cut by notes LINEs (+ override splitters). A piece
with several height labels is split between them by a Voronoi diagram of the label points (flagged
as ambiguous). Every zone becomes one "room" in quantities.json.
"""
from __future__ import annotations

import math
import re

import ezdxf
from shapely.geometry import LineString, MultiPoint, Point, Polygon
from shapely.ops import unary_union, voronoi_diagram

from .common import InputError, fmt, q

UNIT = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0}
H_RE = re.compile(r"h\s*=\s*([0-9]+(?:[.,][0-9]+)?)\s*m?", re.I)
EPS = 0.002  # 2 mm


def is_measured_dxf(doc) -> bool:
    names = {ly.dxf.name for ly in doc.layers}
    return "outline_VVO" in names


def _polys(msp, layer, k):
    out = []
    for e in msp.query(f'LWPOLYLINE[layer=="{layer}"]'):
        pts = [(p[0] * k, p[1] * k) for p in e.get_points()]
        if len(pts) >= 3 and (e.closed or pts[0] == pts[-1]):
            P = Polygon(pts)
            if not P.is_valid:
                P = P.buffer(0)
            if P.area > 1e-6:
                out.append((e.dxf.handle, P))
    return out


def _texts(msp, layer, k):
    out = []
    for e in msp.query(f'TEXT MTEXT[layer=="{layer}"]'):
        t = e.dxf.text if e.dxftype() == "TEXT" else e.plain_text()
        out.append({"handle": e.dxf.handle, "text": t.strip(), "pt": (e.dxf.insert[0] * k, e.dxf.insert[1] * k)})
    return out


def _segments(geom):
    """Explode (multi)line/ring geometry into 2-point LineStrings."""
    out = []
    gs = getattr(geom, "geoms", [geom])
    for g in gs:
        if g.is_empty:
            continue
        if g.geom_type == "Polygon":
            rings = [g.exterior] + list(g.interiors)
        else:
            rings = [g]
        for r in rings:
            c = list(r.coords)
            out += [LineString([a, b]) for a, b in zip(c, c[1:]) if Point(a).distance(Point(b)) > 1e-9]
    return out


def _len_in(segs, cell):
    tot = 0.0
    for s in segs:
        x = s.intersection(cell)
        tot += x.length
    return tot


def _parallel_overlap(seg_line: LineString, boundary_segs, tol: float) -> float:
    """Length of boundary segments parallel to seg_line, within tol perpendicular, overlapping its extent."""
    (ax, ay), (bx, by) = seg_line.coords[0], seg_line.coords[-1]
    L = math.hypot(bx - ax, by - ay)
    ux, uy = (bx - ax) / L, (by - ay) / L
    tot = 0.0
    for s in boundary_segs:
        (cx, cy), (dx, dy) = s.coords[0], s.coords[-1]
        sl = math.hypot(dx - cx, dy - cy)
        if sl < 1e-6 or abs((dx - cx) / sl * uy - (dy - cy) / sl * ux) > 0.03:
            continue
        perp = abs(-(cx - ax) * uy + (cy - ay) * ux)
        if perp > tol:
            continue
        t0, t1 = sorted([(cx - ax) * ux + (cy - ay) * uy, (dx - ax) * ux + (dy - ay) * uy])
        tot += max(0.0, min(t1, L) - max(t0, 0.0))
    return min(tot, L)


def _parse_labels(texts):
    """Join stacked height labels ('h=3.02m/' + 'h=2.75m' just below) and parse heights."""
    texts = sorted(texts, key=lambda t: (-t["pt"][1], t["pt"][0]))
    used, labels = set(), []
    for i, t in enumerate(texts):
        if t["handle"] in used:
            continue
        txt, hs = t["text"], [t["handle"]]
        if txt.endswith("/"):
            for u in texts[i + 1:]:
                if u["handle"] not in used and abs(u["pt"][0] - t["pt"][0]) < 0.3 and 0 < t["pt"][1] - u["pt"][1] < 0.6:
                    txt = txt + u["text"]
                    hs.append(u["handle"])
                    used.add(u["handle"])
                    break
        used.add(t["handle"])
        heights = [float(m.replace(",", ".")) for m in H_RE.findall(txt)]
        labels.append({"text": txt, "handles": hs, "pt": t["pt"], "heights": heights,
                       "is_name": not heights})
    return labels


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "space"


def takeoff_measured_dxf(path: str, overrides: dict, source_ref: str) -> dict:
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    k = UNIT.get(int(doc.header.get("$INSUNITS", 6)), None)
    if k is None:
        raise InputError("DXF $INSUNITS not set/unknown; cannot scale", ["set $INSUNITS (4 = mm) in the DXF"])
    amb, assum = [], [f"DXF units: $INSUNITS={doc.header.get('$INSUNITS')} -> x{k} to metres"]
    bvo = _polys(msp, "outline_BVO", k)
    vvo = _polys(msp, "outline_VVO", k)
    cols = _polys(msp, "columns", k)
    walls = _polys(msp, "walls", k)
    stairs = _polys(msp, "stairs", k)
    door_polys = _polys(msp, "doors", k)
    labels = _parse_labels(_texts(msp, "room_labels", k))
    if not vvo:
        raise InputError("no closed polylines on layer outline_VVO", ["outline_VVO"])

    # ---- outers / holes
    outers, holes = [], []
    for h, P in vvo:
        host = [h2 for h2, P2 in vvo if h2 != h and P2.area > P.area and P2.buffer(EPS).contains(P)]
        (holes if host else outers).append((h, P))

    def hole_class(P):
        best, cls = 0.0, "unknown"
        for name, coll in (("column", cols), ("stair", stairs), ("wall", walls)):
            for _, E in coll:
                if E.area > 50 * P.area:
                    continue
                ov = E.intersection(P).area / P.area
                if ov > best:
                    best, cls = ov, name
        return cls if best >= 0.5 else "unknown"
    hole_info = [{"handle": h, "poly": P, "cls": hole_class(P)} for h, P in holes]
    for hi in hole_info:
        if hi["cls"] == "unknown":
            amb.append(f"VVO hole DXF:{hi['handle']} ({hi['poly'].area:.3f} m2) matches no column/stair/wall "
                       "polygon; its edges are counted as wall faces")

    # ---- levels
    if bvo:
        levels = [{"handle": h, "poly": P} for h, P in bvo]
    else:
        levels = [{"handle": None, "poly": unary_union([P for _, P in outers]).convex_hull}]
        amb.append("no outline_BVO: one level assumed, BVO not reported")
    levels.sort(key=lambda L: L["poly"].bounds[0])
    rooms_out, openings_out, columns_out, levels_out = [], [], [], []
    notes_lines = []
    for e in msp.query('LINE[layer=="notes"]'):
        notes_lines.append((e.dxf.handle, LineString([(e.dxf.start[0] * k, e.dxf.start[1] * k),
                                                       (e.dxf.end[0] * k, e.dxf.end[1] * k)])))
    for i, sp in enumerate(overrides.get("splitters", []) or []):
        notes_lines.append((f"override-splitter-{i + 1}", LineString(sp)))
    room_ovr = overrides.get("rooms", {}) or {}
    door_h = overrides.get("door_height")
    win_h = overrides.get("window_height")

    # doors (ARC = leaf); passages = closed polylines on doors layer
    door_items = []
    for e in msp.query('ARC[layer=="doors"]'):
        c = (e.dxf.center[0] * k, e.dxf.center[1] * k)
        r = e.dxf.radius * k
        ends = [(c[0] + r * math.cos(math.radians(a)), c[1] + r * math.sin(math.radians(a)))
                for a in (e.dxf.start_angle, e.dxf.end_angle)]
        door_items.append({"id": f"DXF:{e.dxf.handle}", "kind": "door", "width": r, "c": c, "ends": ends})
    for h, P in door_polys:
        door_items.append({"id": f"DXF:{h}", "kind": "passage", "poly": P})
    win_geoms = [(f"DXF:{e.dxf.handle}", LineString([(e.dxf.start[0] * k, e.dxf.start[1] * k),
                                                     (e.dxf.end[0] * k, e.dxf.end[1] * k)]))
                 for e in msp.query('LINE[layer=="windows"]')]
    win_geoms += [(f"DXF:{h}", P) for h, P in _polys(msp, "windows", k)]
    # group window symbols that overlap (glazing lines inside a frame polygon / parallel pair)
    groups = []
    for wid, g in win_geoms:
        hit = [gr for gr in groups if any(g.buffer(0.25).intersects(x) for _, x in gr)]
        for gr in hit:
            groups.remove(gr)
        groups.append(sum(hit, []) + [(wid, g)])
    windows = []
    for gr in groups:
        u = unary_union([x for _, x in gr])
        mrr = u.minimum_rotated_rectangle
        cs = list(mrr.exterior.coords) if mrr.geom_type == "Polygon" else list(u.coords)
        L = max(Point(a).distance(Point(b)) for a, b in zip(cs, cs[1:])) if len(cs) > 1 else 0
        windows.append({"ids": sorted(w for w, _ in gr), "width": L, "centroid": u.centroid})
    windows.sort(key=lambda w: w["ids"][0])

    for li, LV in enumerate(levels):
        LP = LV["poly"].buffer(EPS)
        L_out = [(h, P) for h, P in outers if LP.contains(P.representative_point())]
        L_holes = [hi for hi in hole_info if LP.contains(hi["poly"].representative_point())]
        L_labels = [lb for lb in labels if LP.contains(Point(lb["pt"]))]
        names = [lb["text"] for lb in sorted(L_labels, key=lambda b: (-b["pt"][1], b["pt"][0])) if lb["is_name"]]
        lname = names[0] if names else f"L{li + 1}"
        lid = _slug(lname)
        if any(x["id"] == lid for x in levels_out):
            lid = f"{lid}-{li + 1}"
        R_outer = unary_union([P for _, P in L_out])
        R = R_outer.difference(unary_union([hi["poly"] for hi in L_holes])) if L_holes else R_outer
        # free-standing elements (inside R, not wrapped by a VVO hole)
        free = []
        for cls, coll in (("column", cols), ("wall", walls)):
            for h, E in coll:
                if E.area < 5.0 and LP.contains(E.representative_point()) and E.intersection(R).area >= 0.9 * E.area:
                    free.append({"handle": h, "cls": cls, "poly": E})
        hole_cols = [hi for hi in L_holes if hi["cls"] == "column"]
        # R boundary segments, classified
        bsegs = []
        for s in _segments(R):
            m = s.interpolate(0.5, normalized=True)
            cls, owner = "wall", None
            for hi in L_holes:
                if hi["poly"].exterior.distance(m) < EPS:
                    cls = {"column": "column", "stair": "stair"}.get(hi["cls"], "wall")
                    owner = hi["handle"]
                    break
            bsegs.append({"seg": s, "cls": cls, "owner": owner})
        Rb = R.boundary
        # ---- spaces -> zones
        spaces = sorted(L_out, key=lambda hp: (-hp[1].centroid.y, hp[1].centroid.x))
        zone_list = []
        for h_sp, SP in spaces:
            SPR = SP.intersection(R) if not SP.intersection(R).is_empty else SP
            sp_labels = [lb for lb in L_labels if SP.buffer(EPS).contains(Point(lb["pt"]))]
            hl = [lb for lb in sp_labels if lb["heights"]]
            cuts = [(hh, ln) for hh, ln in notes_lines if ln.intersects(SP.buffer(0.05))]
            pieces = [SP]
            if cuts:
                ext = []
                for _, ln in cuts:
                    (ax, ay), (bx, by) = ln.coords[0], ln.coords[-1]
                    Ln = ln.length
                    ux, uy = (bx - ax) / Ln, (by - ay) / Ln
                    ext.append(LineString([(ax - ux * 0.01, ay - uy * 0.01), (bx + ux * 0.01, by + uy * 0.01)]))
                # cut the usable region (space minus VVO holes) along the zone lines
                regions = SPR.difference(unary_union(ext).buffer(1e-5))
                regs = [g for g in getattr(regions, "geoms", [regions]) if g.area > 0.05]
                pieces = [SPR.intersection(g.buffer(1.5e-5)) for g in regs] if len(regs) > 1 else [SP]
                if len(regs) > 1:
                    assum.append(f"space DXF:{h_sp} cut into {len(regs)} height regions by zone lines "
                                 + ", ".join(f"DXF:{hh}" if not str(hh).startswith("override") else hh for hh, _ in cuts))
            for pc in pieces:
                pl = [lb for lb in hl if pc.buffer(EPS).contains(Point(lb["pt"]))]
                nl = [lb for lb in sp_labels if lb["is_name"] and pc.buffer(EPS).contains(Point(lb["pt"]))]
                if len(pl) <= 1:
                    zone_list.append({"space": h_sp, "cell": pc, "label": pl[0] if pl else None, "names": nl,
                                      "method": "whole space" if len(pieces) == 1 else "zone-line region"})
                else:
                    vd = voronoi_diagram(MultiPoint([lb["pt"] for lb in pl]), envelope=pc.envelope.buffer(10))
                    for lb in pl:
                        cell = next(c for c in vd.geoms if c.contains(Point(lb["pt"])))
                        zone_list.append({"space": h_sp, "cell": pc.intersection(cell), "label": lb, "names": nl,
                                          "method": "voronoi of height labels"})
                    amb.append(f"space DXF:{h_sp}: {len(pl)} height labels "
                               f"({', '.join(lb['text'] for lb in pl)}) in one region with no zone line; split by "
                               "Voronoi of the label points (boundaries are a guess). Draw zone LINEs on layer "
                               "'notes' or give overrides.splitters to fix")
        # order zones: top->bottom, left->right by label (or cell centroid)
        def zkey(z):
            p = z["label"]["pt"] if z["label"] else (z["cell"].centroid.x, z["cell"].centroid.y)
            return (-p[1], p[0])
        zone_list.sort(key=zkey)
        lvl_rooms = []
        for zi, z in enumerate(zone_list):
            zid = f"{lid}-{zi + 1}"
            cell = z["cell"]
            area = cell.intersection(R).area
            lab = z["label"]
            ov = room_ovr.get(zid, {})
            if "height" in ov:
                H, hsrc, halt = float(ov["height"]), "overrides.rooms." + zid, None
            elif lab:
                H = lab["heights"][0]
                halt = lab["heights"][1:] or None
                hsrc = f"label DXF:{'+'.join(lab['handles'])} '{lab['text']}'"
                if halt:
                    amb.append(f"{zid}: label '{lab['text']}' gives {len(lab['heights'])} heights; walls use "
                               f"{H} m (first). Alternative {halt} m, see quantity notes")
            else:
                same = [lb for lb in labels if lb["heights"] and Point(lb["pt"]).within(
                    next(P for h_, P in L_out if h_ == z["space"]).buffer(EPS))]
                if same:
                    nb = min(same, key=lambda lb: cell.distance(Point(lb["pt"])))
                    H, halt = nb["heights"][0], nb["heights"][1:] or None
                    hsrc = f"no own label; nearest label in the same space DXF:{'+'.join(nb['handles'])} '{nb['text']}'"
                    amb.append(f"{zid}: region has no height label; inherits {H} m from the nearest label "
                               f"'{nb['text']}' ({cell.distance(Point(nb['pt'])):.2f} m away) in the same space. "
                               f"Confirm or set overrides.rooms.{zid}.height")
                else:
                    H, hsrc, halt = None, "no height label", None
                    amb.append(f"{zid}: no height label -> wall/column areas unknown (set overrides.rooms.{zid}.height)")
            zsegs = [b for b in bsegs]
            wall_len = sum(_len_in([b["seg"]], cell) for b in zsegs if b["cls"] == "wall")
            col_len_h = sum(_len_in([b["seg"]], cell) for b in zsegs if b["cls"] == "column")
            stair_len = sum(_len_in([b["seg"]], cell) for b in zsegs if b["cls"] == "stair")
            wall_src = sorted({f"DXF:{b['owner']}" for b in zsegs if b["cls"] == "wall" and b["owner"]
                               and _len_in([b["seg"]], cell) > 0})
            fz = [f for f in free if cell.contains(f["poly"].centroid)]
            free_cols = [f for f in fz if f["cls"] == "column"]
            free_walls = [f for f in fz if f["cls"] == "wall"]

            def exposed(E):
                return E.exterior.difference(Rb.buffer(EPS)).length
            fw_len = sum(exposed(f["poly"]) for f in free_walls)
            fc_len = sum(exposed(f["poly"]) for f in free_cols)
            def owned_len(hh, c):
                return sum(_len_in([b["seg"]], c) for b in bsegs if b["owner"] == hh)
            hc_here = [hi for hi in hole_cols if owned_len(hi["handle"], cell) > 0.5 * owned_len(hi["handle"], R.buffer(1))]
            ncol = len(hc_here) + len(free_cols)
            col_len = col_len_h + fc_len
            wall_face = wall_len + fw_len
            free_fp = sum(f["poly"].area for f in fz)
            nfa = area - free_fp
            perim = wall_face + col_len
            # doors on this zone's boundary
            zb = [b["seg"] for b in zsegs if b["cls"] in ("wall", "column") and b["seg"].intersects(cell.buffer(EPS))]
            zb = [s.intersection(cell.buffer(EPS)) for s in zb]
            zb = [s for s in sum([_segments(x) for x in zb if not x.is_empty and x.length > 0], [])]
            dz, dded = [], 0.0
            for d in door_items:
                if d["kind"] == "door":
                    closed = min(d["ends"], key=lambda p: Rb.distance(Point(p)))
                    line = LineString([d["c"], closed])
                    ded = _parallel_overlap(line, zb, 0.45)
                    width = d["width"]
                else:
                    P = d["poly"]
                    cs = list(P.minimum_rotated_rectangle.exterior.coords)
                    edges = sorted([LineString([a, b]) for a, b in zip(cs, cs[1:])], key=lambda s: -s.length)[:2]
                    width = edges[0].length
                    ded = min(width, max(_parallel_overlap(e_, zb, 0.02) for e_ in edges))
                if ded > 0.05:
                    dz.append((d, ded, width))
                    dded += ded
            dsrc = [d["id"] for d, _, _ in dz]
            wz = [w for w in windows if cell.buffer(0.5).contains(w["centroid"]) and
                  R.boundary.distance(w["centroid"]) < 0.6]
            wsrc = sum([w["ids"] for w in wz], [])
            ww = sum(w["width"] for w in wz)
            src = [f"DXF:{z['space']}"] + [f"DXF:{hi['handle']}" for hi in L_holes if cell.buffer(EPS).intersects(hi["poly"])]
            if lab:
                src += [f"DXF:{h}" for h in lab["handles"]]
            qs = {}
            qs["vvo_area"] = q(area, "m2", f"area(VVO space DXF:{z['space']} minus VVO holes, zone cell: {z['method']})", src)
            qs["net_floor_area"] = q(nfa, "m2", f"vvo {fmt(area)} - free-standing element footprints {fmt(free_fp)}",
                                     src + [f"DXF:{f['handle']}" for f in fz])
            qs["ceiling_area"] = q(nfa, "m2", "= net_floor_area (flat ceiling assumed)", src)
            qs["wall_face_length"] = q(wall_face, "m", f"VVO boundary on walls {fmt(wall_len)} + free wall element faces {fmt(fw_len)}",
                                       src + wall_src + [f"DXF:{f['handle']}" for f in free_walls])
            qs["column_count"] = q(ncol, "un", "VVO holes matching a column + free-standing columns",
                                   [f"DXF:{hi['handle']}" for hi in hc_here] + [f"DXF:{f['handle']}" for f in free_cols])
            qs["column_face_length"] = q(col_len, "m", f"exposed column faces: on VVO holes {fmt(col_len_h)} + free {fmt(fc_len)}",
                                         [f"DXF:{hi['handle']}" for hi in hc_here] + [f"DXF:{f['handle']}" for f in free_cols])
            qs["stair_opening_edge_length"] = q(stair_len, "m", "VVO hole edges matching a stair polygon", src)
            qs["perimeter"] = q(perim, "m", f"wall faces {fmt(wall_face)} + column faces {fmt(col_len)}", src)
            qs["door_count"] = q(len([d for d, _, _ in dz if d["kind"] == "door"]), "un",
                                 "door leaves (ARC) whose closed leaf lies on this zone's boundary", dsrc)
            qs["door_width_total"] = q(dded, "m", " + ".join(f"{fmt(x)} [{d['id']}]" for d, x, _ in dz) or "0", dsrc)
            qs["skirting_length"] = q(perim - dded, "m", f"perimeter {fmt(perim)} - door/passage widths {fmt(dded)}", src + dsrc)
            qs["window_count"] = q(len(wz), "un", "window symbol groups on this zone's boundary", wsrc)
            qs["window_width_total"] = q(ww, "m", " + ".join(f"{fmt(w['width'])} [{'+'.join(w['ids'])}]" for w in wz) or "0", wsrc)
            if H is None:
                for n in ("gross_wall_area", "net_wall_area", "column_face_area", "opening_area", "door_area", "window_area"):
                    qs[n] = q(None, "m2", "unknown: no height for this zone", src)
            else:
                gwa = wall_face * H
                qs["gross_wall_area"] = q(gwa, "m2", f"wall faces {fmt(wall_face)} x height {fmt(H)}", src,
                                          note=(f"with alt height {halt[0]} m: {wall_face * halt[0]:.4f}" if halt else None))
                qs["column_face_area"] = q(col_len * H, "m2", f"column faces {fmt(col_len)} x height {fmt(H)}",
                                           qs["column_face_length"]["sources"])
                da = None if door_h is None else dded * float(door_h)
                wa = None if win_h is None else ww * float(win_h)
                qs["door_area"] = q(da, "m2", (f"door widths {fmt(dded)} x door_height {door_h} (overrides)"
                                               if da is not None else "unknown: door heights not in the DXF"), dsrc)
                qs["window_area"] = q(wa, "m2", (f"window widths {fmt(ww)} x window_height {win_h} (overrides)"
                                                 if wa is not None else "unknown: window heights not in the DXF"), wsrc)
                ded = (da or 0.0) + (wa or 0.0)
                notd = [n for n, v in (("doors", da), ("windows", wa)) if v is None and (dz if n == "doors" else wz)]
                qs["opening_area"] = q(ded, "m2", f"deducted door_area + window_area = {fmt(ded)}"
                                       + (f"; NOT deducted (height unknown): {', '.join(notd)}" if notd else ""), dsrc + wsrc)
                qs["net_wall_area"] = q(gwa - ded, "m2", f"gross {fmt(gwa)} - deducted openings {fmt(ded)}"
                                        + (f" (no deduction for {', '.join(notd)}: heights unknown)" if notd else ""),
                                        src + dsrc + wsrc)
                if notd:
                    amb.append(f"{zid}: net_wall_area does not deduct {', '.join(notd)} (heights not in the DXF; "
                               "set overrides door_height/window_height)")
            name = (z["names"][0]["text"] if z["names"] else lname) + (
                f" h={lab['text'][2:]}" if lab else (
                    f" (h={H} from overrides)" if hsrc.startswith("overrides") else
                    (f" (no label, h={H} inherited)" if H is not None else " (no height)")))
            rec = {"id": zid, "name": name, "level": lid, "space": f"DXF:{z['space']}", "zone_method": z["method"],
                   "height": H, "height_alt": halt, "height_source": hsrc,
                   "net_polygon": [[round(x, 4), round(y, 4)] for x, y in
                                   (cell.intersection(R).geoms[0] if cell.intersection(R).geom_type == "MultiPolygon"
                                    else cell.intersection(R)).exterior.coords[:-1]],
                   "quantities": qs}
            lvl_rooms.append(rec)
            for d, ded_, wdt in dz:
                openings_out.append({"id": d["id"], "kind": d["kind"], "width": round(wdt, 4), "deducted": round(ded_, 4),
                                     "height": door_h, "rooms": [zid]})
            for w in wz:
                openings_out.append({"id": "+".join(w["ids"]), "kind": "window", "width": round(w["width"], 4),
                                     "height": win_h, "rooms": [zid]})
        for hi in hole_cols:
            columns_out.append({"id": f"DXF:{hi['handle']}", "level": lid, "kind": "column (excluded from VVO)",
                                "footprint_area": round(hi["poly"].area, 4)})
        for f in free:
            columns_out.append({"id": f"DXF:{f['handle']}", "level": lid, "kind": f"free-standing {f['cls']} (inside VVO)",
                                "footprint_area": round(f["poly"].area, 4)})
        # thresholds: passage polygons inside the level but outside R (e.g. doorway through a partition)
        thr = [(d["id"], d["poly"]) for d in door_items if d["kind"] == "passage" and LP.contains(d["poly"].centroid)
               and d["poly"].intersection(R).area < 0.5 * d["poly"].area]
        thr_area = sum(P.area for _, P in thr)
        vvo_sum = sum(r["quantities"]["vvo_area"]["value"] for r in lvl_rooms)
        levels_out.append({"id": lid, "name": lname, "bvo_area": round(LV["poly"].area, 4) if LV["handle"] else None,
                           "bvo_source": f"DXF:{LV['handle']}" if LV["handle"] else None,
                           "vvo_area": round(R.area, 4), "vvo_area_check_sum_of_zones": round(vvo_sum, 4),
                           "vvo_area_incl_thresholds": round(R.area + thr_area, 4),
                           "thresholds": [{"id": i, "area": round(P.area, 4)} for i, P in thr],
                           "vvo_formula": f"area(union of {len(L_out)} outer VVO polygons) - {len(L_holes)} VVO holes",
                           "vvo_sources": [f"DXF:{h}" for h, _ in L_out] + [f"DXF:{hi['handle']}" for hi in L_holes],
                           "rooms": [r["id"] for r in lvl_rooms]})
        if thr:
            amb.append(f"level {lid}: passages {', '.join(i for i, _ in thr)} ({thr_area:.3f} m2) lie outside the VVO "
                       "outlines; vvo_area excludes them, vvo_area_incl_thresholds includes them")
        rooms_out += lvl_rooms
    if free_any := [c for c in columns_out if "inside VVO" in c["kind"]]:
        assum.append(f"{len(free_any)} free-standing columns/partitions are inside the VVO (NEN 2580, < 0.5 m2) but "
                     "subtracted from net_floor_area (finishable floor) and their faces added to walls/columns")
    assum += ["VVO/BVO per NEN 2580 as drawn; vvo_area is the NEN figure, net_floor_area the finishable floor",
              "flat ceilings: ceiling_area = net_floor_area (sloped/stepped ceilings are not in a 2D DXF)",
              "skirting runs along walls and exposed column faces, interrupted by door leaves/passages on the boundary",
              "a door is deducted from skirting where its closed leaf is parallel to and within 0.45 m of the zone boundary"]
    return {"rooms": rooms_out, "openings": openings_out, "columns": columns_out, "levels": levels_out,
            "ambiguities": amb, "assumptions": assum}
