"""Model verification: numeric hard gates + advisory checks (kira3d verify)."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from shapely.geometry import Polygon, box
from shapely.ops import unary_union
from shapely import affinity

TOL = 0.01  # 1 cm model-vs-spec tolerance

FRONT_CLEARANCE = {"wardrobe": 0.6, "dresser": 0.6, "kitchen_counter": 0.9, "fridge": 0.9, "desk": 0.6,
                   "toilet": 0.5, "vanity": 0.6, "bookshelf": 0.5}


class Report:
    def __init__(self):
        self.checks = []

    def add(self, cid, ok, detail, severity="error", data=None):
        st = "pass" if ok else ("fail" if severity == "error" else "warn")
        self.checks.append({"id": cid, "status": st, "severity": severity, "detail": detail, **({"data": data} if data else {})})
        return ok

    def skip(self, cid, detail):
        self.checks.append({"id": cid, "status": "skip", "severity": "info", "detail": detail})


def _poly(pts):
    return Polygon(pts)


# ----------------------------------------------------------------- spec-level
def check_targets(res, R: Report):
    for r in res["rooms"]:
        t = r.get("target")
        if not t:
            continue
        tol = t.get("tol", 0.02)
        for key in ("net_width", "net_depth"):
            if key in t:
                got = r[key]
                R.add(f"target.{r['id']}.{key}", abs(got - t[key]) <= tol + 1e-9,
                      f"{r['id']} {key}: model {got:.3f} m vs target {t[key]:.3f} ±{tol:.3f}",
                      data={"model": got, "target": t[key], "tol": tol})
        if "net_area_m2" in t:
            tola = t.get("tol_area_m2", max(0.25, 0.03 * t["net_area_m2"]))
            R.add(f"target.{r['id']}.net_area", abs(r["net_area"] - t["net_area_m2"]) <= tola,
                  f"{r['id']} net area {r['net_area']:.2f} m2 vs target {t['net_area_m2']:.2f} ±{tola:.2f}")


def check_clashes(res, R: Report):
    """Returns highlight dict for the 2D plan."""
    hl = {"furniture": {}, "polygons": []}
    walls = [(w["id"], _poly(w["footprint"])) for w in res["walls"]]
    rooms = {r["id"]: _poly(r["net_polygon"]) for r in res["rooms"]}
    items = res["furniture"]
    fps = {f["id"]: _poly(f["footprint"]) for f in items}
    H = res["defaults"]["wall_height"]
    n_wall = n_room = n_pair = n_door = 0
    for f in items:
        fp = fps[f["id"]]
        for wid, wp in walls:
            a = fp.intersection(wp).area
            if a > 1e-4:
                n_wall += 1
                hl["furniture"][f["id"]] = f"clashes {wid}"
                hl["polygons"].append((list(fp.intersection(wp).envelope.exterior.coords), (255, 0, 0, 120)))
                R.add(f"clash.wall.{f['id']}", False, f"{f['id']} ({f['type']}) penetrates {wid} by {a:.3f} m2",
                      data={"item": f["id"], "wall": wid, "area_m2": round(a, 4)})
        room = rooms.get(f["room"])
        if room is not None and not room.buffer(0.005).contains(fp):
            n_room += 1
            hl["furniture"].setdefault(f["id"], "outside room")
            outside = fp.difference(room).area
            R.add(f"room.contains.{f['id']}", False,
                  f"{f['id']} is not fully inside room '{f['room']}' ({outside:.3f} m2 outside)")
        if f["z0"] + f["size"][2] > H + 1e-6:
            R.add(f"height.{f['id']}", False, f"{f['id']} top {f['z0'] + f['size'][2]:.2f} m exceeds ceiling {H} m")
    solid = [f for f in items if f["layer"] == "normal"]
    for i, a in enumerate(solid):
        for b in solid[i + 1:]:
            inter = fps[a["id"]].intersection(fps[b["id"]]).area
            if inter <= 1e-4:
                continue
            za = (a["z0"], a["z0"] + a["size"][2])
            zb = (b["z0"], b["z0"] + b["size"][2])
            if za[0] < zb[1] - 1e-4 and zb[0] < za[1] - 1e-4:
                n_pair += 1
                hl["furniture"][a["id"]] = f"overlaps {b['id']}"
                hl["furniture"][b["id"]] = f"overlaps {a['id']}"
                R.add(f"clash.pair.{a['id']}.{b['id']}", False,
                      f"{a['id']} and {b['id']} overlap ({inter:.3f} m2 in plan, z-ranges intersect)")
    # items standing on others must be supported
    for f in items:
        if f["layer"] != "on_top":
            continue
        sup = [g for g in solid if fps[g["id"]].buffer(0.01).contains(fps[f["id"]].centroid)
               and abs(g["z0"] + g["size"][2] - f["z0"]) <= 0.05]
        R.add(f"support.{f['id']}", bool(sup),
              f"{f['id']} at z0={f['z0']:.2f} " + (f"stands on {sup[0]['id']}" if sup else "is floating (no supporting item top at that height)"),
              severity="warn")
    for o in res["openings"]:
        if o["kind"] != "door":
            continue
        for key, label in (("swing_polygon", "swing"), ("approach_polygon", "approach")):
            zone = _poly(o[key])
            for f in items:
                if f["layer"] in ("ceiling",) or f["z0"] >= o["height"]:
                    continue
                if f["layer"] == "floor" and f["size"][2] < 0.03:
                    continue  # thin rugs don't block a door (warn-free by convention)
                a = zone.intersection(fps[f["id"]]).area
                if a > 1e-4:
                    n_door += 1
                    hl["furniture"][f["id"]] = f"blocks door {o['id']} {label}"
                    hl["polygons"].append((list(zone.exterior.coords), (255, 0, 0, 60)))
                    R.add(f"door.{label}.{o['id']}.{f['id']}", False,
                          f"{f['id']} blocks the {label} zone of door {o['id']} ({a:.3f} m2)")
    R.add("clash.summary", n_wall + n_room + n_pair + n_door == 0,
          f"walls:{n_wall} outside-room:{n_room} furniture-pairs:{n_pair} door-zones:{n_door}")
    # advisory: windows blocked by tall items
    for o in res["openings"]:
        if o["kind"] != "window":
            continue
        ux, uy = o["dir"]
        nx, ny = o["normal"]
        c = o["center"]
        for sgn in (1, -1):
            if o["sides"]["+" if sgn == 1 else "-"] == "exterior":
                continue
            t0, t1 = o["thickness"] / 2, o["thickness"] / 2 + 0.3
            pts = []
            for s, d in ((-1, t0), (1, t0), (1, t1), (-1, t1)):
                pts.append((c[0] + ux * s * o["width"] / 2 + sgn * nx * d, c[1] + uy * s * o["width"] / 2 + sgn * ny * d))
            zone = Polygon(pts)
            for f in items:
                if f["layer"] != "normal":
                    continue
                if f["z0"] + f["size"][2] > o["z0"] + 0.05 and zone.intersection(fps[f["id"]]).area > 1e-3:
                    R.add(f"window.blocked.{o['id']}.{f['id']}", False,
                          f"{f['id']} (top {f['z0'] + f['size'][2]:.2f} m) stands in front of window {o['id']} (sill {o['z0']:.2f} m)",
                          severity="warn")
    # advisory: front clearance
    obstacles = [(g["id"], fps[g["id"]]) for g in solid] + walls
    for f in solid:
        c = FRONT_CLEARANCE.get(f["type"])
        if not c:
            continue
        w, d = f["size"][0], f["size"][1]
        strip = box(-w / 2, -d / 2 - c, w / 2, -d / 2 - 0.01)
        strip = affinity.translate(affinity.rotate(strip, f["rotation_deg"], origin=(0, 0)), *f["center"])
        hits = [oid for oid, op in obstacles if oid != f["id"] and strip.intersection(op).area > 1e-3]
        R.add(f"clearance.front.{f['id']}", not hits,
              f"{f['id']} front clearance {c:.2f} m " + (f"obstructed by {hits}" if hits else "free"), severity="warn")
    return hl


# ----------------------------------------------------------------- IFC
def _shape(settings, el):
    import ifcopenshell.geom
    sh = ifcopenshell.geom.create_shape(settings, el)
    v = np.array(sh.geometry.verts).reshape(-1, 3)
    faces = np.array(sh.geometry.faces).reshape(-1, 3)
    return v, faces


def check_ifc(res, ifc_path, R: Report):
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.validate
    if not Path(ifc_path).exists():
        R.add("ifc.exists", False, f"missing {ifc_path}")
        return {}
    f = ifcopenshell.open(str(ifc_path))
    R.add("ifc.open", True, f"opened {ifc_path} schema {f.schema}")
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log)
    R.add("ifc.validate", len(log.statements) == 0, f"ifcopenshell.validate issues: {len(log.statements)}",
          data={"issues": log.statements[:10]} if log.statements else None)
    counts = {k: len(f.by_type(k)) for k in ("IfcWall", "IfcDoor", "IfcWindow", "IfcSpace", "IfcOpeningElement",
                                              "IfcSlab", "IfcFurniture", "IfcLightFixture")}
    got_furn = counts["IfcFurniture"] + counts["IfcLightFixture"]
    exp = res["counts"]
    for k in ("IfcWall", "IfcDoor", "IfcWindow", "IfcSpace"):
        R.add(f"ifc.count.{k}", counts[k] == exp[k], f"{k}: ifc {counts[k]} vs spec {exp[k]}")
    R.add("ifc.count.furniture", got_furn == exp["IfcFurniture"],
          f"IfcFurniture+IfcLightFixture: ifc {got_furn} vs spec {exp['IfcFurniture']}")
    st = ifcopenshell.geom.settings()
    st.set("use-world-coords", True)
    H = res["defaults"]["wall_height"]
    # spaces
    spaces = {s.Name: s for s in f.by_type("IfcSpace")}
    for r in res["rooms"]:
        s = spaces.get(r["id"])
        if s is None:
            R.add(f"ifc.space.{r['id']}", False, f"IfcSpace '{r['id']}' missing")
            continue
        v, fc = _shape(st, s)
        zmin = v[:, 2].min()
        tri = [Polygon(v[t][:, :2]) for t in fc if np.all(np.abs(v[t][:, 2] - zmin) < 1e-6)]
        area = sum(p.area for p in tri)
        bb = [v[:, 0].min(), v[:, 1].min(), v[:, 0].max(), v[:, 1].max()]
        db = max(abs(a - b) for a, b in zip(bb, r["net_bbox"]))
        dh = abs((v[:, 2].max() - zmin) - H)
        R.add(f"ifc.space.{r['id']}", db <= TOL and abs(area - r["net_area"]) <= 0.02 and dh <= TOL,
              f"{r['id']}: ifc net {bb[2] - bb[0]:.3f}x{bb[3] - bb[1]:.3f} m, area {area:.3f} m2, h {v[:, 2].max() - zmin:.3f} "
              f"| spec {r['net_width']:.3f}x{r['net_depth']:.3f}, area {r['net_area']:.3f}, h {H:.3f} (max bbox dev {db * 1000:.1f} mm)")
    # walls
    walls = {w.Name: w for w in f.by_type("IfcWall")}
    for w in res["walls"]:
        el = walls.get(w["id"])
        if el is None:
            R.add(f"ifc.wall.{w['id']}", False, f"IfcWall {w['id']} missing")
            continue
        v, _ = _shape(st, el)
        ux, uy = w["dir"]
        nx, ny = w["normal"]
        along = v[:, 0] * ux + v[:, 1] * uy
        across = v[:, 0] * nx + v[:, 1] * ny
        L = along.max() - along.min()
        T = across.max() - across.min()
        expL = w["length"] + w.get("ext_a", 0) + w.get("ext_b", 0)
        hz = v[:, 2].max() - v[:, 2].min()
        ok = abs(L - expL) <= TOL and abs(T - w["thickness"]) <= TOL and abs(hz - H) <= TOL
        R.add(f"ifc.wall.{w['id']}", ok, f"{w['id']}: ifc L={L:.3f} t={T:.3f} h={hz:.3f} | spec L={expL:.3f} t={w['thickness']:.3f} h={H:.3f}")
    # openings
    els = {e.Name: e for e in f.by_type("IfcDoor") + f.by_type("IfcWindow")}
    for o in res["openings"]:
        el = els.get(o["id"])
        if el is None:
            R.add(f"ifc.opening.{o['id']}", False, f"{o['kind']} {o['id']} missing in IFC")
            continue
        okw = abs(float(el.OverallWidth) - o["width"]) <= TOL and abs(float(el.OverallHeight) - o["height"]) <= TOL
        v, _ = _shape(st, el)
        ux, uy = o["dir"]
        along = v[:, 0] * ux + v[:, 1] * uy
        c_along = (along.min() + along.max()) / 2
        exp_along = o["center"][0] * ux + o["center"][1] * uy
        z0 = v[:, 2].min()
        okp = abs(c_along - exp_along) <= 0.02 and abs(z0 - o["z0"]) <= 0.03
        fill = bool(el.FillsVoids)
        R.add(f"ifc.opening.{o['id']}", okw and okp and fill,
              f"{o['id']}: OverallWidth {float(el.OverallWidth):.3f} OverallHeight {float(el.OverallHeight):.3f} "
              f"| spec {o['width']:.3f}x{o['height']:.3f}; centre offset {abs(c_along - exp_along) * 1000:.1f} mm; "
              f"bottom z {z0:.3f} vs {o['z0']:.3f}; fills void: {fill}")
    # furniture
    fu = {e.Name: e for e in f.by_type("IfcFurniture") + f.by_type("IfcLightFixture")}
    worst = 0.0
    bad = []
    for it in res["furniture"]:
        el = fu.get(it["id"])
        if el is None:
            bad.append(f"{it['id']} missing")
            continue
        v, _ = _shape(st, el)
        fb = Polygon(it["footprint"]).bounds
        dev = max(abs(a - b) for a, b in zip([v[:, 0].min(), v[:, 1].min(), v[:, 0].max(), v[:, 1].max()], fb))
        dz = abs(v[:, 2].min() - it["z0"])
        worst = max(worst, dev, dz)
        if dev > TOL or dz > TOL:
            bad.append(f"{it['id']} dev {dev * 1000:.1f} mm")
    if res["furniture"]:
        R.add("ifc.furniture.placement", not bad, f"furniture footprints vs spec: worst {worst * 1000:.1f} mm" +
              (f"; problems: {bad}" if bad else ""))
    return counts


# ----------------------------------------------------------------- GLB
def check_glb(res, glb_path, R: Report):
    import trimesh
    if not Path(glb_path).exists():
        R.skip("glb.load", f"no GLB at {glb_path}")
        return None
    sc = trimesh.load(str(glb_path), force="scene")
    geoms = len(sc.geometry)
    b = sc.bounds  # glTF Y-up: (x, z_up, -y)
    xmin, xmax = b[0][0], b[1][0]
    ymin, ymax = -b[1][2], -b[0][2]
    zmin, zmax = b[0][1], b[1][1]
    e = res["envelope_bbox"]
    H = res["defaults"]["wall_height"]
    dxy = max(abs(xmin - e[0]), abs(ymin - e[1]), abs(xmax - e[2]), abs(ymax - e[3]))
    ok = geoms > 0 and dxy <= 0.06 and abs(zmax - H) <= 0.05
    R.add("glb.load", ok, f"trimesh loaded {geoms} meshes; bounds x[{xmin:.3f},{xmax:.3f}] y[{ymin:.3f},{ymax:.3f}] "
                          f"z[{zmin:.3f},{zmax:.3f}] vs envelope {e} h {H} (max xy dev {dxy * 1000:.0f} mm; sills/casings protrude ≤60 mm)")
    return {"meshes": geoms, "bounds_zup": [[xmin, ymin, zmin], [xmax, ymax, zmax]]}
