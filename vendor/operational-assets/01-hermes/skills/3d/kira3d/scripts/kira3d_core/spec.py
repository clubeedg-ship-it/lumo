"""Kira3D spec: load, validate, resolve into explicit geometry.

Spec format (JSON or YAML, metres) is documented in
~/.hermes/skills/3d/kira3d/references/spec-format.md and the JSON Schema
in schema.py.  `resolve()` turns the human/LLM-friendly spec into a fully
explicit model (wall runs, openings snapped to walls, door swing sectors,
net room polygons, furniture footprints) that every other tool consumes.
Pure Python + shapely: no Blender needed.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import jsonschema
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union
from shapely import affinity

from .catalog import CATALOG, FLOORS, PENDANT_DROP
from .schema import SPEC_SCHEMA

EPS = 1e-4
SNAP = 1e-3  # 1 mm grid for segment identity

DEFAULTS = {
    "wall_height": 2.7,
    "exterior_wall_thickness": 0.20,
    "interior_wall_thickness": 0.12,
    "slab_thickness": 0.20,
    "door_height": 2.10,
    "window_height": 1.20,
    "window_sill": 0.90,
    "floor": "oak",
    "wall_color": "#EDEAE3",
}


class SpecError(Exception):
    """Invalid spec (exit code 2)."""


def _read(p: Path) -> dict:
    if not p.exists():
        raise SpecError(f"file not found: {p}")
    txt = p.read_text()
    try:
        if p.suffix.lower() in (".yaml", ".yml"):
            import yaml
            return yaml.safe_load(txt)
        return json.loads(txt)
    except Exception as e:  # noqa: BLE001
        raise SpecError(f"cannot parse {p}: {e}") from e


def _scale_lengths(spec: dict, k: float) -> None:
    """In-place multiply every length field by k (used for mm -> m)."""
    def xy(v):
        return [float(v[0]) * k, float(v[1]) * k]
    d = spec.get("defaults", {})
    for f in ("wall_height", "exterior_wall_thickness", "interior_wall_thickness", "slab_thickness",
              "door_height", "window_height", "window_sill"):
        if f in d:
            d[f] = float(d[f]) * k
    for r in spec.get("rooms", []):
        if "polygon" in r:
            r["polygon"] = [xy(p) for p in r["polygon"]]
        if "rect" in r:
            r["rect"] = [float(v) * k for v in r["rect"]]
        t = r.get("target")
        if t:
            for f in ("net_width", "net_depth", "tol"):
                if f in t:
                    t[f] = float(t[f]) * k
    for w in spec.get("extra_walls", []):
        w["a"], w["b"] = xy(w["a"]), xy(w["b"])
        if "thickness" in w:
            w["thickness"] = float(w["thickness"]) * k
    for cam in (spec.get("render", {}).get("eye_cameras") or {}).values():
        cam["from"], cam["to"] = xy(cam["from"]), xy(cam["to"])
    for coll in ("doors", "windows"):
        for o in spec.get(coll, []):
            o["at"] = xy(o["at"])
            if "hinge_at" in o:
                o["hinge_at"] = xy(o["hinge_at"])
            for f in ("width", "height", "sill"):
                if f in o:
                    o[f] = float(o[f]) * k
    for f in spec.get("furniture", []):
        for key in ("center", "offset"):
            if key in f:
                f[key] = xy(f[key])
        if "size" in f:
            f["size"] = [float(v) * k for v in f["size"]]
        for key in ("z0", "drop_adjust"):
            if key in f:
                f[key] = float(f[key]) * k
        if "anchor" in f and "gap" in f["anchor"]:
            f["anchor"]["gap"] = float(f["anchor"]["gap"]) * k


def load_spec(path: str | Path, layout: str | Path | None = None) -> dict:
    """Load plan spec (+ optional layout file holding `furniture`), convert to metres, validate.

    A layout file is {"units": "mm"|"m", "furniture": [...]} and replaces/extends
    the plan's furniture list (same id -> layout wins).
    """
    spec = _read(Path(path))
    if not isinstance(spec, dict):
        raise SpecError("spec must be a JSON/YAML object")
    validate(spec)  # structure check before unit scaling
    if spec.get("units", "m") == "mm":
        _scale_lengths(spec, 0.001)
    spec["units"] = "m"
    if layout:
        lay = _read(Path(layout))
        if not isinstance(lay, dict) or "furniture" not in lay:
            raise SpecError("layout file must be an object with a 'furniture' list")
        tmp = {"furniture": lay["furniture"]}
        validate({"rooms": [{"id": "x", "rect": [0, 0, 1, 1]}], "furniture": tmp["furniture"]})
        if lay.get("units", "m") == "mm":
            _scale_lengths(tmp, 0.001)
        by_id = {f["id"]: f for f in spec.get("furniture", [])}
        for f in tmp["furniture"]:
            by_id[f["id"]] = f
        spec["furniture"] = list(by_id.values())
    validate(spec)
    return spec


def validate(spec: dict) -> None:
    v = jsonschema.Draft202012Validator(SPEC_SCHEMA)
    errs = sorted(v.iter_errors(spec), key=lambda e: list(e.path))
    if errs:
        msgs = [f"{'/'.join(str(x) for x in e.path) or '<root>'}: {e.message}" for e in errs[:20]]
        raise SpecError("schema validation failed:\n  " + "\n  ".join(msgs))
    ids = [r["id"] for r in spec["rooms"]]
    for coll in ("doors", "windows", "furniture"):
        ids += [x["id"] for x in spec.get(coll, [])]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        raise SpecError(f"duplicate ids: {sorted(dup)}")


# ---------------------------------------------------------------- helpers
def _rnd(v: float) -> float:
    return round(v / SNAP) * SNAP


def _pt(p):
    return (_rnd(p[0]), _rnd(p[1]))


def room_polygon(room: dict) -> Polygon:
    if "polygon" in room:
        pts = [tuple(map(float, p)) for p in room["polygon"]]
    else:
        x, y, w, d = map(float, room["rect"])
        pts = [(x, y), (x + w, y), (x + w, y + d), (x, y + d)]
    poly = Polygon(pts)
    if not poly.is_valid or poly.area <= EPS:
        raise SpecError(f"room {room['id']}: polygon invalid or zero area")
    if not poly.exterior.is_ccw:
        poly = Polygon(list(poly.exterior.coords)[::-1])
    return poly


def _edges(poly: Polygon):
    c = list(poly.exterior.coords)[:-1]
    # drop collinear duplicate vertices
    return [(c[i], c[(i + 1) % len(c)]) for i in range(len(c))]


def _line_key(a, b):
    """Identity of the infinite line through a,b: (unit dir normalised, offset)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    ux, uy = dx / L, dy / L
    if ux < -EPS or (abs(ux) <= EPS and uy < 0):
        ux, uy = -ux, -uy
    off = -uy * a[0] + ux * a[1]
    return (round(ux, 4) + 0.0, round(uy, 4) + 0.0, round(off, 3) + 0.0), (ux, uy)


# ---------------------------------------------------------------- walls
def derive_walls(rooms: list[dict], polys: dict, d: dict, extra_walls: list[dict]) -> list[dict]:
    """Room centreline polygons -> merged straight wall runs.

    1. every room edge is split at every other room vertex lying on it (atomic pieces)
    2. atomic pieces are counted: shared by >=2 rooms -> interior, else exterior
    3. contiguous collinear pieces merge into one run; run thickness = max of parts
    """
    edges = []  # (a, b, room_id)
    for r in rooms:
        for a, b in _edges(polys[r["id"]]):
            edges.append((a, b, r["id"]))
    verts = {_pt(a) for a, _, _ in edges} | {_pt(b) for _, b, _ in edges}
    atoms: dict = {}
    for a, b, rid in edges:
        seg = LineString([a, b])
        L = seg.length
        ts = {0.0, L}
        for v in verts:
            if seg.distance(Point(v)) < 2 * SNAP:
                t = seg.project(Point(v))
                if SNAP < t < L - SNAP:
                    ts.add(t)
        ts = sorted(ts)
        for t0, t1 in zip(ts, ts[1:]):
            p0 = _pt(seg.interpolate(t0).coords[0])
            p1 = _pt(seg.interpolate(t1).coords[0])
            k = tuple(sorted([p0, p1]))
            atoms.setdefault(k, set()).add(rid)
    for i, w in enumerate(extra_walls):
        k = tuple(sorted([_pt(w["a"]), _pt(w["b"])]))
        atoms.setdefault(k, set()).add(f"__extra{i}")

    ext_t = d["exterior_wall_thickness"]
    int_t = d["interior_wall_thickness"]
    lines: dict = {}
    for (p0, p1), rids in atoms.items():
        key, (ux, uy) = _line_key(p0, p1)
        t0 = p0[0] * ux + p0[1] * uy
        t1 = p1[0] * ux + p1[1] * uy
        if t0 > t1:
            t0, t1 = t1, t0
        real = {r for r in rids if not r.startswith("__extra")}
        extra = [extra_walls[int(r[7:])] for r in rids if r.startswith("__extra")]
        if extra:
            th = max(float(e.get("thickness", int_t)) for e in extra)
            kind = "partition"
        else:
            kind = "interior" if len(real) >= 2 else "exterior"
            th = int_t if kind == "interior" else ext_t
        lines.setdefault(key, {"u": (ux, uy), "parts": []})["parts"].append((t0, t1, th, kind, real))

    walls = []
    for key, ln in lines.items():
        ux, uy = ln["u"]
        off = key[2]
        parts = sorted(ln["parts"])
        runs = []
        for p in parts:
            if runs and abs(runs[-1][1] - p[0]) < 2 * SNAP:
                r = runs[-1]
                kinds = r[3] | {p[3]}
                runs[-1] = (r[0], p[1], max(r[2], p[2]), kinds, r[4] | p[4])
            else:
                runs.append((p[0], p[1], p[2], {p[3]}, set(p[4])))
        for t0, t1, th, kinds, rids in runs:
            # point = t*u + off*n, n = (-uy, ux)
            nx, ny = -uy, ux
            a = (t0 * ux + off * nx, t0 * uy + off * ny)
            b = (t1 * ux + off * nx, t1 * uy + off * ny)
            kind = "exterior" if "exterior" in kinds else ("interior" if "interior" in kinds else "partition")
            walls.append({"a": [round(a[0], 4), round(a[1], 4)], "b": [round(b[0], 4), round(b[1], 4)],
                          "thickness": th, "kind": kind, "rooms": sorted(rids)})
    # deterministic order: by min y then min x then angle
    walls.sort(key=lambda w: (round(min(w["a"][1], w["b"][1]), 3), round(min(w["a"][0], w["b"][0]), 3),
                              round(max(w["a"][1], w["b"][1]), 3), round(max(w["a"][0], w["b"][0]), 3)))
    H = d["wall_height"]
    for i, w in enumerate(walls):
        ax, ay = w["a"]
        bx, by = w["b"]
        L = math.hypot(bx - ax, by - ay)
        w["id"] = f"WALL{i + 1:02d}"
        w["length"] = round(L, 4)
        w["height"] = H
        w["dir"] = [(bx - ax) / L, (by - ay) / L]
        w["normal"] = [-(by - ay) / L, (bx - ax) / L]
    _junction_extents(walls)
    for w in walls:
        w["footprint"] = list(wall_footprint(w).exterior.coords)[:-1]
    return walls


def _junction_extents(walls: list[dict]) -> None:
    """Per-end extension (+) / trim (-) so wall solids never overlap (clean corners, no z-fighting).

    L-corner: the earlier wall extends by the other's half-thickness and covers the corner square;
    the later wall stops at the earlier wall's face.  T-junction: the butting wall stops at the
    through-wall's face.  Free end: no extension.
    """
    for i, w in enumerate(walls):
        for end in ("a", "b"):
            P = Point(w[end])
            ext = 0.0
            for j, o in enumerate(walls):
                if j == i:
                    continue
                seg = LineString([o["a"], o["b"]])
                if seg.distance(P) > 2 * SNAP:
                    continue
                at_end = P.distance(Point(o["a"])) < 2 * SNAP or P.distance(Point(o["b"])) < 2 * SNAP
                # collinear neighbours (same line, different thickness) just meet
                cross = abs(w["dir"][0] * o["dir"][1] - w["dir"][1] * o["dir"][0])
                if cross < 1e-3:
                    continue
                if at_end:
                    cand = o["thickness"] / 2 if i < j else -o["thickness"] / 2
                else:
                    cand = -o["thickness"] / 2
                # trimming wins over extending if several walls meet here
                ext = cand if (ext == 0.0 or cand < ext) else ext
            w["ext_" + end] = round(ext, 4)


def wall_footprint(w: dict, extend: bool = True) -> Polygon:
    ax, ay = w["a"]
    bx, by = w["b"]
    L = math.hypot(bx - ax, by - ay)
    ux, uy = (bx - ax) / L, (by - ay) / L
    nx, ny = -uy, ux
    h = w["thickness"] / 2
    ea = w.get("ext_a", h) if extend else 0.0
    eb = w.get("ext_b", h) if extend else 0.0
    p0 = (ax - ux * ea, ay - uy * ea)
    p1 = (bx + ux * eb, by + uy * eb)
    return Polygon([(p0[0] + nx * h, p0[1] + ny * h), (p1[0] + nx * h, p1[1] + ny * h),
                    (p1[0] - nx * h, p1[1] - ny * h), (p0[0] - nx * h, p0[1] - ny * h)])


# ---------------------------------------------------------------- openings
def _snap_to_wall(at, walls, what):
    p = Point(at)
    best = None
    for w in walls:
        dist = LineString([w["a"], w["b"]]).distance(p)
        if best is None or dist < best[0]:
            best = (dist, w)
    if best is None or best[0] > max(0.3, best[1]["thickness"]):
        raise SpecError(f"{what}: 'at' {at} is not on any wall centreline (nearest {best[0] if best else None:.3f} m)")
    w = best[1]
    s = LineString([w["a"], w["b"]]).project(p)
    return w, s


def _room_at(pt, polys) -> str | None:
    P = Point(pt)
    for rid, poly in polys.items():
        if poly.contains(P):
            return rid
    return None


def _sector(cx, cy, r, a0, a1, n=24):
    pts = [(cx, cy)]
    for i in range(n + 1):
        a = a0 + (a1 - a0) * i / n
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return Polygon(pts)


def derive_openings(spec, walls, polys, d):
    out = []
    for kind, coll in (("door", spec.get("doors", [])), ("window", spec.get("windows", []))):
        for o in coll:
            w, s = _snap_to_wall(o["at"], walls, f"{kind} {o['id']}")
            width = float(o["width"])
            s0, s1 = s - width / 2, s + width / 2
            margin = w["thickness"] / 2 + 0.05
            # allowed range excludes the perpendicular wall mass at each end
            if s0 < -1e-6 or s1 > w["length"] + 1e-6:
                raise SpecError(f"{kind} {o['id']}: opening ({width} m) runs past the end of {w['id']} "
                                f"(length {w['length']} m, centre at s={s:.3f})")
            ux, uy = w["dir"]
            nx, ny = w["normal"]
            ax, ay = w["a"]
            c = (ax + ux * s, ay + uy * s)
            if kind == "door":
                z0 = 0.0
                h = float(o.get("height", d["door_height"]))
            else:
                z0 = float(o.get("sill", d["window_sill"]))
                h = float(o.get("height", d["window_height"]))
            if z0 + h > w["height"] + 1e-6:
                raise SpecError(f"{kind} {o['id']}: top {z0 + h:.2f} m exceeds wall height {w['height']} m")
            rec = {"id": o["id"], "kind": kind, "wall": w["id"], "s": round(s, 4), "s0": round(s0, 4),
                   "s1": round(s1, 4), "center": [round(c[0], 4), round(c[1], 4)], "width": width,
                   "height": h, "z0": z0, "dir": [ux, uy], "normal": [nx, ny],
                   "thickness": w["thickness"], "near_end_margin_ok": bool(s0 >= margin and s1 <= w["length"] - margin)}
            side = {}
            for sgn in (1, -1):
                probe = (c[0] + sgn * nx * (w["thickness"] / 2 + 0.2), c[1] + sgn * ny * (w["thickness"] / 2 + 0.2))
                side[sgn] = _room_at(probe, polys) or "exterior"
            rec["sides"] = {"+": side[1], "-": side[-1]}
            if kind == "door":
                into = o.get("opens_into") or (side[1] if side[1] != "exterior" else side[-1])
                if into not in (side[1], side[-1]):
                    raise SpecError(f"door {o['id']}: opens_into '{into}' is not adjacent; sides are {side[1]} / {side[-1]}")
                sgn = 1 if side[1] == into else -1
                hinge = o.get("hinge", "min")
                if "hinge_at" in o:
                    hp = Point(o["hinge_at"])
                    p0 = Point(ax + ux * s0, ay + uy * s0)
                    p1 = Point(ax + ux * s1, ay + uy * s1)
                    hinge = "min" if hp.distance(p0) <= hp.distance(p1) else "max"
                hs = s0 if hinge == "min" else s1
                face = w["thickness"] / 2
                hx, hy = ax + ux * hs + sgn * nx * face, ay + uy * hs + sgn * ny * face
                # leaf closed direction (from hinge toward the other jamb) and open direction (into room)
                closed_dir = math.atan2(uy, ux) if hinge == "min" else math.atan2(-uy, -ux)
                open_dir = math.atan2(sgn * ny, sgn * nx)
                da = (open_dir - closed_dir + math.pi) % (2 * math.pi) - math.pi
                sector = _sector(hx, hy, width, closed_dir, closed_dir + da)
                rec.update({"opens_into": into, "hinge": hinge, "hinge_point": [round(hx, 4), round(hy, 4)],
                            "swing_sign": sgn, "closed_angle": closed_dir, "open_angle": closed_dir + da,
                            "swing_polygon": [list(map(lambda v: round(v, 4), p)) for p in sector.exterior.coords[:-1]]})
                # approach zone on the other side (0.6 m deep, door width)
                osg = -sgn
                ap = Polygon([(ax + ux * s0 + osg * nx * face, ay + uy * s0 + osg * ny * face),
                              (ax + ux * s1 + osg * nx * face, ay + uy * s1 + osg * ny * face),
                              (ax + ux * s1 + osg * nx * (face + 0.6), ay + uy * s1 + osg * ny * (face + 0.6)),
                              (ax + ux * s0 + osg * nx * (face + 0.6), ay + uy * s0 + osg * ny * (face + 0.6))])
                rec["approach_polygon"] = [list(map(lambda v: round(v, 4), p)) for p in ap.exterior.coords[:-1]]
            out.append(rec)
    # overlapping openings on one wall
    by_wall = {}
    for o in out:
        by_wall.setdefault(o["wall"], []).append(o)
    for wid, os_ in by_wall.items():
        os_.sort(key=lambda o: o["s0"])
        for a, b in zip(os_, os_[1:]):
            if b["s0"] < a["s1"] - 1e-6:
                raise SpecError(f"openings {a['id']} and {b['id']} overlap on {wid}")
    return out


# ---------------------------------------------------------------- furniture
FACING = {"N": 90.0, "E": 0.0, "S": -90.0, "W": 180.0}


def _facing_deg(f):
    v = f if f is not None else "S"
    if isinstance(v, str):
        if v.upper() not in FACING:
            raise SpecError(f"facing must be N/E/S/W or degrees, got {v}")
        return FACING[v.upper()]
    return float(v)


def footprint(center, size, rot_deg) -> Polygon:
    w, dd = size[0], size[1]
    p = box(-w / 2, -dd / 2, w / 2, dd / 2)
    p = affinity.rotate(p, rot_deg, origin=(0, 0))
    return affinity.translate(p, center[0], center[1])


def derive_furniture(spec, rooms_r, d):
    out = []
    H = d["wall_height"]
    rooms_by = {r["id"]: r for r in rooms_r}
    for f in spec.get("furniture", []):
        t = f["type"]
        if t not in CATALOG:
            raise SpecError(f"furniture {f['id']}: unknown type '{t}'. Known: {sorted(CATALOG)}")
        cw, cd, ch, cz, layer, mat, light = CATALOG[t]
        size = [float(x) for x in f.get("size", [cw, cd, ch])]
        rid = f["room"]
        if rid not in rooms_by:
            raise SpecError(f"furniture {f['id']}: unknown room '{rid}'")
        nb = rooms_by[rid]["net_bbox"]  # minx, miny, maxx, maxy
        facing = None
        if "center" in f:
            center = [float(f["center"][0]), float(f["center"][1])]
            facing = _facing_deg(f.get("facing"))
        elif "anchor" in f:
            an = f["anchor"]
            wall = an["wall"].upper()
            along = float(an.get("along", 0.5))
            gap = float(an.get("gap", 0.02))
            w, dep = size[0], size[1]
            if wall in ("N", "NORTH"):
                facing = -90.0
                center = [nb[0] + w / 2 + along * (nb[2] - nb[0] - w), nb[3] - gap - dep / 2]
            elif wall in ("S", "SOUTH"):
                facing = 90.0
                center = [nb[0] + w / 2 + along * (nb[2] - nb[0] - w), nb[1] + gap + dep / 2]
            elif wall in ("E", "EAST"):
                facing = 180.0
                center = [nb[2] - gap - dep / 2, nb[1] + w / 2 + along * (nb[3] - nb[1] - w)]
            elif wall in ("W", "WEST"):
                facing = 0.0
                center = [nb[0] + gap + dep / 2, nb[1] + w / 2 + along * (nb[3] - nb[1] - w)]
            else:
                raise SpecError(f"furniture {f['id']}: anchor.wall must be N/E/S/W")
            if "facing" in f:
                facing = _facing_deg(f["facing"])
        else:
            off = f.get("offset", [0, 0])
            center = [(nb[0] + nb[2]) / 2 + float(off[0]), (nb[1] + nb[3]) / 2 + float(off[1])]
            facing = _facing_deg(f.get("facing"))
        rot = facing + 90.0  # local front (-Y) -> facing direction
        if t == "pendant_light":
            z0 = H - PENDANT_DROP - size[2] + float(f.get("drop_adjust", 0.0))
        elif t == "ceiling_light":
            z0 = H - size[2]
        else:
            z0 = float(f.get("z0", cz))
        fp = footprint(center, size, rot)
        li = None
        if light:
            li = dict(light)
            if "power_w" in f:
                li["power_w"] = float(f["power_w"])
            if "temp_k" in f:
                li["temp_k"] = float(f["temp_k"])
        out.append({"id": f["id"], "type": t, "room": rid, "center": [round(center[0], 4), round(center[1], 4)],
                    "size": size, "facing_deg": facing % 360, "rotation_deg": rot % 360, "z0": round(z0, 4),
                    "layer": layer, "material": f.get("material", mat), "color": f.get("color"),
                    "light": li, "footprint": [list(map(lambda v: round(v, 4), p)) for p in fp.exterior.coords[:-1]]})
    return out


# ---------------------------------------------------------------- resolve
def resolve(spec: dict) -> dict:
    d = dict(DEFAULTS)
    d.update(spec.get("defaults", {}))
    polys = {r["id"]: room_polygon(r) for r in spec["rooms"]}
    # rooms must not overlap (centreline polygons may only touch)
    ids = list(polys)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            inter = polys[a].intersection(polys[b]).area
            if inter > 1e-4:
                raise SpecError(f"rooms {a} and {b} overlap by {inter:.4f} m2 (centreline polygons must only share edges)")
    walls = derive_walls(spec["rooms"], polys, d, spec.get("extra_walls", []))
    wall_union = unary_union([wall_footprint(w) for w in walls])
    rooms_r = []
    for r in spec["rooms"]:
        net = polys[r["id"]].difference(wall_union)
        if net.geom_type == "MultiPolygon":
            net = max(net.geoms, key=lambda g: g.area)
        net = net.simplify(1e-4)
        mb = net.bounds
        rooms_r.append({
            "id": r["id"], "name": r.get("name", r["id"]),
            "polygon": [list(p) for p in polys[r["id"]].exterior.coords[:-1]],
            "net_polygon": [[round(x, 4), round(y, 4)] for x, y in net.exterior.coords[:-1]],
            "net_area": round(net.area, 4), "gross_area": round(polys[r["id"]].area, 4),
            "net_bbox": [round(v, 4) for v in mb],
            "net_width": round(mb[2] - mb[0], 4), "net_depth": round(mb[3] - mb[1], 4),
            "floor": FLOORS.get(r.get("floor", d["floor"]), "floor_oak"),
            "wall_color": r.get("wall_color", d["wall_color"]),
            "target": r.get("target"),
        })
    openings = derive_openings(spec, walls, polys, d)
    furniture = derive_furniture(spec, rooms_r, d)
    env = unary_union([polys[i] for i in ids] + [wall_footprint(w) for w in walls])
    # decor precomputation for the Blender builder (no shapely inside Blender)
    walls_by = {w["id"]: w for w in walls}
    door_cuts = []
    for o in openings:
        if o["kind"] != "door":
            continue
        w = walls_by[o["wall"]]
        ux, uy = w["dir"]
        nx, ny = w["normal"]
        ax, ay = w["a"]
        h = w["thickness"] / 2 + 0.1
        p0 = (ax + ux * o["s0"], ay + uy * o["s0"])
        p1 = (ax + ux * o["s1"], ay + uy * o["s1"])
        door_cuts.append(Polygon([(p0[0] + nx * h, p0[1] + ny * h), (p1[0] + nx * h, p1[1] + ny * h),
                                  (p1[0] - nx * h, p1[1] - ny * h), (p0[0] - nx * h, p0[1] - ny * h)]))
    cut = unary_union(door_cuts) if door_cuts else None
    for r in rooms_r:
        net = Polygon(r["net_polygon"])
        segs = []
        ring = list(net.exterior.coords)
        if not net.exterior.is_ccw:
            ring = ring[::-1]
        for a, b in zip(ring, ring[1:]):
            ls = LineString([a, b])
            if ls.length < 0.05:
                continue
            dx, dy = (b[0] - a[0]) / ls.length, (b[1] - a[1]) / ls.length
            inward = (-dy, dx)  # CCW ring -> interior on the left
            parts = ls.difference(cut) if cut is not None else ls
            geoms = getattr(parts, "geoms", [parts])
            for g in geoms:
                if g.is_empty or g.length < 0.05:
                    continue
                c = list(g.coords)
                segs.append({"a": [round(c[0][0], 4), round(c[0][1], 4)], "b": [round(c[-1][0], 4), round(c[-1][1], 4)],
                             "inward": [round(inward[0], 6), round(inward[1], 6)]})
        r["skirting"] = segs
    if env.geom_type == "MultiPolygon":
        env = max(env.geoms, key=lambda g: g.area)
    return {
        "schema": "kira3d/resolved@1",
        "name": spec.get("name", "kira3d-model"),
        "defaults": d,
        "rooms": rooms_r,
        "walls": walls,
        "openings": openings,
        "furniture": furniture,
        "envelope_bbox": [round(v, 4) for v in env.bounds],
        "envelope_polygon": [[round(x, 4), round(y, 4)] for x, y in env.exterior.coords[:-1]],
        "render": spec.get("render", {}),
        "counts": {"IfcWall": len(walls), "IfcDoor": sum(o["kind"] == "door" for o in openings),
                   "IfcWindow": sum(o["kind"] == "window" for o in openings), "IfcSpace": len(rooms_r),
                   "IfcFurniture": len(furniture)},
    }


def summary_lines(res: dict) -> list[str]:
    out = [f"model '{res['name']}': {len(res['rooms'])} rooms, {len(res['walls'])} walls, "
           f"{res['counts']['IfcDoor']} doors, {res['counts']['IfcWindow']} windows, {len(res['furniture'])} furniture"]
    for r in res["rooms"]:
        out.append(f"  room {r['id']:<12} net {r['net_width']:.3f} x {r['net_depth']:.3f} m  "
                   f"net area {r['net_area']:.2f} m2  bbox {r['net_bbox']}")
    for w in res["walls"]:
        out.append(f"  {w['id']} {w['kind']:<9} {w['a']} -> {w['b']}  L={w['length']:.3f} t={w['thickness']}")
    return out
