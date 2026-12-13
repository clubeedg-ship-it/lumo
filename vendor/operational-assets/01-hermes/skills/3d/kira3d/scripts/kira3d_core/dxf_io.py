"""DXF I/O (ezdxf, DXF R2018).

Layer convention (AIA-style names, all geometry in the drawing unit given by $INSUNITS):

  A-AREA        closed polylines = room WALL-CENTRELINE polygons      (required for import)
  A-AREA-IDEN   TEXT "id|Room name" inside each room polygon           (optional; else room1..n)
  A-WALL        closed polylines = wall footprints                     (export only / thickness hint)
  A-DOOR        ARC per door: centre = hinge point, radius = door width,
                one end on the wall face (closed position), the other inside the room it opens into;
                plus the leaf LINE (export only)
  A-DOOR-IDEN   TEXT "id|h=2100" near the door (optional)
  A-GLAZ        LINE per window along the wall centreline, length = window width
  A-GLAZ-IDEN   TEXT "id|sill=900|h=1400" near the window (optional)
  A-FURN        closed polylines = furniture footprints
  A-FURN-IDEN   TEXT "id:type@facing_deg|h=820|z0=0" inside the footprint
  A-ANNO-DIMS   aligned dimensions of room net width/depth (export only)
  A-ANNO-META   TEXT "KIRA3D|wall_height=2700|exterior_wall_thickness=200|interior_wall_thickness=120"
"""
from __future__ import annotations

import math
import re

import ezdxf
from ezdxf import units as dxfunits
from shapely.geometry import LineString, Point, Polygon

from .catalog import CATALOG

LAYERS = {"A-AREA": 3, "A-AREA-IDEN": 3, "A-WALL": 7, "A-DOOR": 1, "A-DOOR-IDEN": 1, "A-GLAZ": 5,
          "A-GLAZ-IDEN": 5, "A-FURN": 8, "A-FURN-IDEN": 8, "A-ANNO-DIMS": 2, "A-ANNO-META": 9}


# ------------------------------------------------------------------ export
def spec_to_dxf(res: dict, path: str, unit: str = "mm") -> dict:
    k = {"mm": 1000.0, "cm": 100.0, "m": 1.0}[unit]
    doc = ezdxf.new("R2018", setup=True)
    doc.units = {"mm": dxfunits.MM, "cm": dxfunits.CM, "m": dxfunits.M}[unit]
    doc.header["$MEASUREMENT"] = 1
    for name, color in LAYERS.items():
        if name not in doc.layers:
            doc.layers.add(name, color=color)
    msp = doc.modelspace()
    th = 0.12 * k  # text height

    def P(p):
        return (p[0] * k, p[1] * k)

    d = res["defaults"]
    msp.add_text(f"KIRA3D|wall_height={d['wall_height'] * k:g}|exterior_wall_thickness={d['exterior_wall_thickness'] * k:g}"
                 f"|interior_wall_thickness={d['interior_wall_thickness'] * k:g}|name={res['name']}",
                 height=th * 0.6, dxfattribs={"layer": "A-ANNO-META"}).set_placement(
        P((res["envelope_bbox"][0], res["envelope_bbox"][1] - 0.8)))
    n = {"rooms": 0, "walls": 0, "doors": 0, "windows": 0, "furniture": 0, "dims": 0}
    for r in res["rooms"]:
        msp.add_lwpolyline([P(p) for p in r["polygon"]], close=True, dxfattribs={"layer": "A-AREA"})
        c = Polygon(r["net_polygon"]).representative_point()
        msp.add_text(f"{r['id']}|{r['name']}", height=th, dxfattribs={"layer": "A-AREA-IDEN"}).set_placement(
            P((c.x, c.y)))
        msp.add_text(f"{r['net_area']:.2f} m2", height=th * 0.8, dxfattribs={"layer": "A-AREA-IDEN"}).set_placement(
            P((c.x, c.y - 0.25)))
        bx = r["net_bbox"]
        dim = msp.add_aligned_dim(p1=P((bx[0], bx[1])), p2=P((bx[2], bx[1])), distance=0.35 * k,
                                  dxfattribs={"layer": "A-ANNO-DIMS"})
        dim.render()
        dim = msp.add_aligned_dim(p1=P((bx[2], bx[1])), p2=P((bx[2], bx[3])), distance=0.35 * k,
                                  dxfattribs={"layer": "A-ANNO-DIMS"})
        dim.render()
        n["rooms"] += 1
        n["dims"] += 2
    for w in res["walls"]:
        msp.add_lwpolyline([P(p) for p in w["footprint"]], close=True, dxfattribs={"layer": "A-WALL"})
        n["walls"] += 1
    for o in res["openings"]:
        if o["kind"] == "door":
            hx, hy = o["hinge_point"]
            a0, a1 = math.degrees(o["closed_angle"]), math.degrees(o["open_angle"])
            start, end = (a0, a1) if a1 > a0 else (a1, a0)
            msp.add_arc(P((hx, hy)), o["width"] * k, start, end, dxfattribs={"layer": "A-DOOR"})
            tip = (hx + o["width"] * math.cos(o["open_angle"]), hy + o["width"] * math.sin(o["open_angle"]))
            msp.add_line(P((hx, hy)), P(tip), dxfattribs={"layer": "A-DOOR"})
            msp.add_text(f"{o['id']}|h={o['height'] * k:g}", height=th * 0.7,
                         dxfattribs={"layer": "A-DOOR-IDEN"}).set_placement(P(o["center"]))
            n["doors"] += 1
        else:
            ux, uy = o["dir"]
            c = o["center"]
            a = (c[0] - ux * o["width"] / 2, c[1] - uy * o["width"] / 2)
            b = (c[0] + ux * o["width"] / 2, c[1] + uy * o["width"] / 2)
            msp.add_line(P(a), P(b), dxfattribs={"layer": "A-GLAZ"})
            msp.add_text(f"{o['id']}|sill={o['z0'] * k:g}|h={o['height'] * k:g}", height=th * 0.7,
                         dxfattribs={"layer": "A-GLAZ-IDEN"}).set_placement(P(c))
            n["windows"] += 1
    for f in res["furniture"]:
        msp.add_lwpolyline([P(p) for p in f["footprint"]], close=True, dxfattribs={"layer": "A-FURN"})
        msp.add_text(f"{f['id']}:{f['type']}@{f['facing_deg']:g}|w={f['size'][0] * k:g}|d={f['size'][1] * k:g}"
                     f"|h={f['size'][2] * k:g}|z0={f['z0'] * k:g}",
                     height=th * 0.5, dxfattribs={"layer": "A-FURN-IDEN"}).set_placement(P(f["center"]))
        n["furniture"] += 1
    doc.saveas(path)
    return n


# ------------------------------------------------------------------ import helpers
def _unit_factor(doc, override: str | None) -> tuple[float, str]:
    if override:
        return {"mm": 0.001, "cm": 0.01, "m": 1.0}[override], override
    code = doc.header.get("$INSUNITS", 0)
    if code == dxfunits.MM:
        return 0.001, "mm (from $INSUNITS)"
    if code == dxfunits.CM:
        return 0.01, "cm (from $INSUNITS)"
    if code == dxfunits.M:
        return 1.0, "m (from $INSUNITS)"
    # unitless: guess from extents
    xs = []
    for e in doc.modelspace().query("LWPOLYLINE LINE"):
        try:
            if e.dxftype() == "LINE":
                xs += [abs(e.dxf.start.x), abs(e.dxf.end.x)]
            else:
                xs += [abs(p[0]) for p in e.get_points("xy")]
        except Exception:  # noqa: BLE001
            pass
    big = max(xs) if xs else 0
    if big > 300:
        return 0.001, "mm (guessed: unitless drawing, extents > 300)"
    return 1.0, "m (guessed: unitless drawing)"


def _texts(msp, layer):
    out = []
    for e in msp.query(f'TEXT MTEXT[layer=="{layer}"]'):
        txt = e.dxf.text if e.dxftype() == "TEXT" else e.plain_text()
        ins = e.dxf.insert
        out.append((txt.strip(), (ins.x, ins.y)))
    return out


def _kv(parts):
    d = {}
    for p in parts:
        if "=" in p:
            k, v = p.split("=", 1)
            try:
                d[k.strip()] = float(v)
            except ValueError:
                d[k.strip()] = v.strip()
    return d


def _slug(s):
    return re.sub(r"[^A-Za-z0-9_-]+", "-", s.strip()).strip("-").lower() or "room"


def _closed_polys(msp, layer):
    polys = []
    for e in msp.query(f'LWPOLYLINE POLYLINE[layer=="{layer}"]'):
        if e.dxftype() == "LWPOLYLINE":
            pts = [tuple(p) for p in e.get_points("xy")]
            closed = e.closed
        else:
            pts = [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices]
            closed = e.is_closed
        if len(pts) >= 3 and (closed or math.dist(pts[0], pts[-1]) < 1e-6):
            if math.dist(pts[0], pts[-1]) < 1e-6:
                pts = pts[:-1]
            polys.append(pts)
    return polys


# ------------------------------------------------------------------ import
def dxf_to_spec(path: str, units: str | None = None, layers: dict | None = None, defaults: dict | None = None,
                name: str | None = None) -> tuple[dict, dict]:
    L = {"rooms": "A-AREA", "room_labels": "A-AREA-IDEN", "doors": "A-DOOR", "door_labels": "A-DOOR-IDEN",
         "windows": "A-GLAZ", "window_labels": "A-GLAZ-IDEN", "furniture": "A-FURN",
         "furniture_labels": "A-FURN-IDEN", "meta": "A-ANNO-META", "walls": "A-WALL"}
    L.update(layers or {})
    doc = ezdxf.readfile(path)
    auditor = doc.audit()
    msp = doc.modelspace()
    k, unit_note = _unit_factor(doc, units)
    report = {"source": str(path), "dxf_version": doc.dxfversion, "units": unit_note, "audit_errors": len(auditor.errors),
              "warnings": [], "counts": {}}

    def S(p):
        return [round(p[0] * k, 4), round(p[1] * k, 4)]

    spec = {"schema": "kira3d/spec@1", "name": name or "imported plan", "units": "m", "defaults": {},
            "rooms": [], "doors": [], "windows": [], "furniture": [],
            "provenance": {"source": "dxf", "file": str(path), "units": unit_note}}
    # meta
    for txt, _ in _texts(msp, L["meta"]):
        if txt.startswith("KIRA3D"):
            kv = _kv(txt.split("|")[1:])
            for f in ("wall_height", "exterior_wall_thickness", "interior_wall_thickness"):
                if f in kv:
                    spec["defaults"][f] = round(float(kv[f]) * k, 4)
            if "name" in kv and not name:
                spec["name"] = str(kv["name"])
    if defaults:
        spec["defaults"].update(defaults)
    # rooms
    labels = _texts(msp, L["room_labels"])
    rooms_poly = {}
    for i, pts in enumerate(_closed_polys(msp, L["rooms"])):
        poly = Polygon([(x * k, y * k) for x, y in pts])
        rid, rname = f"room{i + 1}", f"Room {i + 1}"
        for txt, ins in labels:
            if re.match(r"^[\d.]+ m2$", txt):
                continue  # area annotation, not a name
            if poly.contains(Point(ins[0] * k, ins[1] * k)):
                parts = txt.split("|")
                rid = _slug(parts[0])
                rname = parts[1] if len(parts) >= 2 else parts[0]
                break
        rect = poly.minimum_rotated_rectangle
        if abs(poly.area - rect.area) < 1e-6 and len(pts) == 4 and all(
                abs(pts[j][0] - pts[(j + 1) % 4][0]) < 1e-9 or abs(pts[j][1] - pts[(j + 1) % 4][1]) < 1e-9
                for j in range(4)):
            minx, miny, maxx, maxy = poly.bounds
            spec["rooms"].append({"id": rid, "name": rname,
                                  "rect": [round(minx, 4), round(miny, 4), round(maxx - minx, 4), round(maxy - miny, 4)]})
        else:
            spec["rooms"].append({"id": rid, "name": rname, "polygon": [[round(x, 4), round(y, 4)] for x, y in
                                                                       poly.exterior.coords[:-1]]})
        rooms_poly[rid] = poly
    if not spec["rooms"]:
        raise ValueError(f"no closed polylines on room layer '{L['rooms']}'. Run dxf_inspect.py and pass --layer-rooms")
    edges = []
    for p in rooms_poly.values():
        c = list(p.exterior.coords)
        edges += [LineString([c[i], c[i + 1]]) for i in range(len(c) - 1)]

    def nearest_edge(pt):
        P_ = Point(pt)
        return min(edges, key=lambda e: e.distance(P_))

    def room_at(pt):
        P_ = Point(pt)
        for rid, p in rooms_poly.items():
            if p.contains(P_):
                return rid
        return "exterior"

    # doors
    dlabels = _texts(msp, L["door_labels"])
    for i, e in enumerate(msp.query(f'ARC[layer=="{L["doors"]}"]')):
        c = (e.dxf.center.x * k, e.dxf.center.y * k)
        r = e.dxf.radius * k
        pa = (c[0] + r * math.cos(math.radians(e.dxf.start_angle)), c[1] + r * math.sin(math.radians(e.dxf.start_angle)))
        pb = (c[0] + r * math.cos(math.radians(e.dxf.end_angle)), c[1] + r * math.sin(math.radians(e.dxf.end_angle)))
        ea, eb = nearest_edge(pa), nearest_edge(pb)
        # closed end = the arc end lying (nearly) parallel-on the wall line through the hinge
        if ea.distance(Point(pa)) <= eb.distance(Point(pb)):
            closed, opened, edge = pa, pb, ea
        else:
            closed, opened, edge = pb, pa, eb
        mid = ((c[0] + closed[0]) / 2, (c[1] + closed[1]) / 2)
        on = edge.interpolate(edge.project(Point(mid)))
        hinge_on = edge.interpolate(edge.project(Point(c)))
        did, h = f"D{i + 1}", None
        for txt, ins in dlabels:
            if math.dist((ins[0] * k, ins[1] * k), (on.x, on.y)) < max(0.6, r):
                parts = txt.split("|")
                did = parts[0]
                kv = _kv(parts[1:])
                h = kv.get("h")
                break
        dd = {"id": did, "at": [round(on.x, 4), round(on.y, 4)], "width": round(r, 4),
              "hinge_at": [round(hinge_on.x, 4), round(hinge_on.y, 4)], "opens_into": room_at(opened)}
        if h:
            dd["height"] = round(float(h) * k, 4)
        spec["doors"].append(dd)
    # windows
    wlabels = _texts(msp, L["window_labels"])
    wlines = []
    for e in msp.query(f'LINE[layer=="{L["windows"]}"]'):
        wlines.append(((e.dxf.start.x * k, e.dxf.start.y * k), (e.dxf.end.x * k, e.dxf.end.y * k)))
    for e in msp.query(f'LWPOLYLINE[layer=="{L["windows"]}"]'):
        pts = [(x * k, y * k) for x, y in e.get_points("xy")]
        segs = list(zip(pts, pts[1:] + ([pts[0]] if e.closed else [])))
        if segs:
            wlines.append(max(segs, key=lambda s: math.dist(*s)))
    for i, (a, b) in enumerate(wlines):
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        edge = nearest_edge(mid)
        on = edge.interpolate(edge.project(Point(mid)))
        wid, kv = f"W{i + 1}", {}
        for txt, ins in wlabels:
            if math.dist((ins[0] * k, ins[1] * k), mid) < 0.6:
                parts = txt.split("|")
                wid = parts[0]
                kv = _kv(parts[1:])
                break
        wd = {"id": wid, "at": [round(on.x, 4), round(on.y, 4)], "width": round(math.dist(a, b), 4)}
        if "sill" in kv:
            wd["sill"] = round(float(kv["sill"]) * k, 4)
        if "h" in kv:
            wd["height"] = round(float(kv["h"]) * k, 4)
        spec["windows"].append(wd)
    # furniture
    flabels = _texts(msp, L["furniture_labels"])
    fpolys = [Polygon([(x * k, y * k) for x, y in pts]) for pts in _closed_polys(msp, L["furniture"])]
    order = sorted(range(len(fpolys)), key=lambda j: fpolys[j].area)  # small items pick labels first
    used = set()
    chosen = {}
    for j in order:
        poly = fpolys[j]
        rr = poly.minimum_rotated_rectangle
        rc = list(rr.exterior.coords)
        dims = sorted([math.dist(rc[0], rc[1]), math.dist(rc[1], rc[2])])
        best = None
        for li, (txt, ins) in enumerate(flabels):
            if li in used:
                continue
            P_ = Point(ins[0] * k, ins[1] * k)
            if not poly.buffer(0.01).contains(P_):
                continue
            kv = _kv(txt.split("|")[1:])
            score = P_.distance(poly.centroid)
            if "w" in kv and "d" in kv:
                ld = sorted([float(kv["w"]) * k, float(kv["d"]) * k])
                score += abs(ld[0] - dims[0]) + abs(ld[1] - dims[1])
            if best is None or score < best[0]:
                best = (score, li)
        if best:
            used.add(best[1])
            chosen[j] = flabels[best[1]][0]
    for i, poly in enumerate(fpolys):
        c = poly.centroid
        label = chosen.get(i)
        fid, ftype, facing, kv = f"F{i + 1}", "box", None, {}
        if label:
            parts = label.split("|")
            m = re.match(r"^([^:]+):([A-Za-z_]+)(?:@(-?[\d.]+))?$", parts[0])
            if m:
                fid, ftype = m.group(1), m.group(2)
                facing = float(m.group(3)) if m.group(3) else None
            kv = _kv(parts[1:])
        if ftype not in CATALOG:
            report["warnings"].append(f"furniture {fid}: unknown type '{ftype}', using box")
            ftype = "box"
        # size along the facing frame
        rr = poly.minimum_rotated_rectangle
        rc = list(rr.exterior.coords)
        e1 = math.dist(rc[0], rc[1])
        e2 = math.dist(rc[1], rc[2])
        if facing is None:
            ang = math.degrees(math.atan2(rc[1][1] - rc[0][1], rc[1][0] - rc[0][0]))
            facing = (ang - 90) if e1 >= e2 else ang
            report["warnings"].append(f"furniture {fid}: no facing in label, inferred {facing:.0f} deg")
        rot = math.radians(facing + 90)
        ux, uy = math.cos(rot), math.sin(rot)
        xs = [(px - c.x) * ux + (py - c.y) * uy for px, py in poly.exterior.coords]
        ys = [-(px - c.x) * uy + (py - c.y) * ux for px, py in poly.exterior.coords]
        h = float(kv["h"]) * k if "h" in kv else CATALOG[ftype][2]
        room = room_at((c.x, c.y))
        fd = {"id": fid, "type": ftype, "room": room, "center": [round(c.x, 4), round(c.y, 4)],
              "facing": round(facing, 3), "size": [round(max(xs) - min(xs), 4), round(max(ys) - min(ys), 4), round(h, 4)]}
        if "z0" in kv and CATALOG[ftype][4] not in ("ceiling",):
            fd["z0"] = round(float(kv["z0"]) * k, 4)
        if room == "exterior":
            report["warnings"].append(f"furniture {fid}: centre outside every room; skipped")
            continue
        spec["furniture"].append(fd)
    for kk in ("rooms", "doors", "windows", "furniture"):
        report["counts"][kk] = len(spec[kk])
    if not spec["defaults"]:
        del spec["defaults"]
    return spec, report


def inspect_dxf(path: str) -> dict:
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    per_layer: dict = {}
    for e in msp:
        per_layer.setdefault(e.dxf.layer, {}).setdefault(e.dxftype(), 0)
        per_layer[e.dxf.layer][e.dxftype()] += 1
    try:
        from ezdxf import bbox
        ext = bbox.extents(msp)
        extents = [round(ext.extmin.x, 3), round(ext.extmin.y, 3), round(ext.extmax.x, 3), round(ext.extmax.y, 3)]
    except Exception:  # noqa: BLE001
        extents = None
    texts = []
    for e in msp.query("TEXT MTEXT"):
        txt = e.dxf.text if e.dxftype() == "TEXT" else e.plain_text()
        texts.append({"layer": e.dxf.layer, "text": txt[:80], "at": [round(e.dxf.insert.x, 3), round(e.dxf.insert.y, 3)]})
    closed = []
    for lay in per_layer:
        for pts in _closed_polys(msp, lay):
            closed.append({"layer": lay, "n": len(pts), "points": [[round(x, 3), round(y, 3)] for x, y in pts][:12]})
    return {"file": str(path), "dxf_version": doc.dxfversion, "insunits": doc.header.get("$INSUNITS", 0),
            "extents": extents, "layers": per_layer, "texts": texts[:200], "closed_polylines": closed[:200],
            "blocks_used": sorted({e.dxf.name for e in msp.query("INSERT")})}
