"""Kira3D Blender builder/renderer. Runs INSIDE Blender (headless):

  kira-blender -b --python build_scene.py -- --resolved resolved.json --out DIR \
      [--furnish] [--blend model.blend] [--glb model.glb] \
      [--render draft|final|preview] [--views plan,axo,eye:living]
  kira-blender -b DIR/model.blend --python build_scene.py -- --render-only --out DIR \
      --render preview --views plan,axo

Geometry is generated from the resolved JSON with bmesh (data API, no bpy.ops modelling),
so the run is deterministic. All materials are procedural (no external textures).
Writes DIR/render_report.json and prints a final JSON line.
"""
import json
import math
import os
import sys
import time

import bmesh
import bpy
from mathutils import Matrix, Vector

# --------------------------------------------------------------------------- args
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def _arg(name, default=None, flag=False):
    if flag:
        return name in argv
    if name in argv:
        return argv[argv.index(name) + 1]
    return default


PRESETS = {
    # long_side px, samples, adaptive threshold, path guiding, max bounces
    "preview": dict(long=640, samples=16, adaptive=0.08, guiding=False, bounces=4),
    "draft": dict(long=800, samples=24, adaptive=0.05, guiding=False, bounces=6),
    "final": dict(long=1280, samples=48, adaptive=0.03, guiding=True, bounces=8),
}


# --------------------------------------------------------------------------- utils
def hex_rgba(h, a=1.0):
    h = h.lstrip("#")
    srgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in srgb]
    return (*lin, a)


def kelvin_rgb(k):
    """Approximate blackbody colour (Tanner Helland fit), linear-ish RGB 0..1."""
    t = k / 100.0
    r = 255 if t <= 66 else 329.698727446 * ((t - 60) ** -0.1332047592)
    g = 99.4708025861 * math.log(t) - 161.1195681661 if t <= 66 else 288.1221695283 * ((t - 60) ** -0.0755148492)
    b = 255 if t >= 66 else (0 if t <= 19 else 138.5177312231 * math.log(t - 10) - 305.0447927307)
    return tuple(max(0.0, min(1.0, c / 255)) for c in (r, g, b))


def _seg_dist(px, py, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def point_in_poly(x, y, poly):
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi:
            inside = not inside
        j = i
    return inside


# --------------------------------------------------------------------------- materials
MATS = {}


def _principled(name, rgba, rough, metal=0.0, **kw):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    p = nt.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = rgba
    p.inputs["Roughness"].default_value = rough
    p.inputs["Metallic"].default_value = metal
    for k, v in kw.items():
        p.inputs[k].default_value = v
    m.diffuse_color = rgba
    m["kira_flat"] = list(rgba)
    m["kira_rough"] = rough
    m["kira_metal"] = metal
    return m, nt, p


def _link(nt, a, b):
    nt.links.new(a, b)


def _obj_coords(nt):
    tc = nt.nodes.new("ShaderNodeTexCoord")
    return tc.outputs["Object"]


def mat_floor_planks(name, c1, c2, plank_w=1.2, plank_h=0.18, grout=(0.08, 0.06, 0.05, 1), mortar=0.002, rough=0.45,
                     grain=True):
    m, nt, p = _principled(name, c1, rough)
    co = _obj_coords(nt)
    br = nt.nodes.new("ShaderNodeTexBrick")
    br.inputs["Scale"].default_value = 1.0
    br.inputs["Brick Width"].default_value = plank_w
    br.inputs["Row Height"].default_value = plank_h
    br.inputs["Mortar Size"].default_value = mortar
    br.inputs["Mortar Smooth"].default_value = 0.2
    br.offset = 0.37 if grain else 0.0
    br.inputs["Color1"].default_value = c1
    br.inputs["Color2"].default_value = c2
    br.inputs["Mortar"].default_value = grout
    _link(nt, co, br.inputs["Vector"])
    col = br.outputs["Color"]
    if grain:
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (1.5, 30.0, 1.0)
        _link(nt, co, mp.inputs["Vector"])
        nz = nt.nodes.new("ShaderNodeTexNoise")
        nz.inputs["Scale"].default_value = 3.0
        nz.inputs["Detail"].default_value = 6.0
        _link(nt, mp.outputs["Vector"], nz.inputs["Vector"])
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs["Factor"].default_value = 0.35
        _link(nt, col, mix.inputs[6])
        _link(nt, nz.outputs["Color"], mix.inputs[7])
        col = mix.outputs[2]
    _link(nt, col, p.inputs["Base Color"])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.4
    bump.inputs["Distance"].default_value = 0.002
    _link(nt, br.outputs["Fac"], bump.inputs["Height"])
    _link(nt, bump.outputs["Normal"], p.inputs["Normal"])
    return m


def mat_wood(name, rgba, rough=0.45):
    m, nt, p = _principled(name, rgba, rough)
    co = _obj_coords(nt)
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (2.0, 40.0, 2.0)
    _link(nt, co, mp.inputs["Vector"])
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 2.5
    nz.inputs["Detail"].default_value = 5.0
    _link(nt, mp.outputs["Vector"], nz.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = tuple(c * 0.7 for c in rgba[:3]) + (1,)
    ramp.color_ramp.elements[1].color = tuple(min(1, c * 1.15) for c in rgba[:3]) + (1,)
    _link(nt, nz.outputs["Fac"], ramp.inputs["Fac"])
    _link(nt, ramp.outputs["Color"], p.inputs["Base Color"])
    return m


def mat_fabric(name, rgba):
    m, nt, p = _principled(name, rgba, 0.9)
    p.inputs["Sheen Weight"].default_value = 0.6
    p.inputs["Sheen Roughness"].default_value = 0.4
    co = _obj_coords(nt)
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 180.0
    _link(nt, co, nz.inputs["Vector"])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.15
    _link(nt, nz.outputs["Fac"], bump.inputs["Height"])
    _link(nt, bump.outputs["Normal"], p.inputs["Normal"])
    return m


def mat_rug(name, rgba):
    m, nt, p = _principled(name, rgba, 0.95)
    p.inputs["Sheen Weight"].default_value = 0.8
    co = _obj_coords(nt)
    wv = nt.nodes.new("ShaderNodeTexWave")
    wv.inputs["Scale"].default_value = 6.0
    wv.inputs["Distortion"].default_value = 2.0
    _link(nt, co, wv.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = tuple(c * 0.55 for c in rgba[:3]) + (1,)
    ramp.color_ramp.elements[1].color = tuple(min(1, c * 1.25) for c in rgba[:3]) + (1,)
    _link(nt, wv.outputs["Fac"], ramp.inputs["Fac"])
    _link(nt, ramp.outputs["Color"], p.inputs["Base Color"])
    return m


def mat_glass(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    out = nt.nodes["Material Output"]
    p = nt.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = (0.9, 0.95, 0.97, 1)
    p.inputs["Roughness"].default_value = 0.0
    p.inputs["Transmission Weight"].default_value = 1.0
    p.inputs["IOR"].default_value = 1.45
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    # shadow rays pass straight through glass so daylight reaches the room (arch-viz standard trick)
    _link(nt, lp.outputs["Is Shadow Ray"], mix.inputs["Fac"])
    _link(nt, p.outputs["BSDF"], mix.inputs[1])
    _link(nt, tr.outputs["BSDF"], mix.inputs[2])
    _link(nt, mix.outputs["Shader"], out.inputs["Surface"])
    m.diffuse_color = (0.8, 0.9, 0.95, 0.3)
    m["kira_flat"] = [0.8, 0.9, 0.95, 0.3]
    m["kira_rough"] = 0.0
    m["kira_metal"] = 0.0
    return m


def mat_emit(name, rgb, strength):
    m, nt, p = _principled(name, (*rgb, 1), 0.5)
    p.inputs["Emission Color"].default_value = (*rgb, 1)
    p.inputs["Emission Strength"].default_value = strength
    return m


def mat(key, color=None):
    """Material by palette key (+ optional hex colour override)."""
    k = key if not color else f"{key}:{color}"
    if k in MATS:
        return MATS[k]
    pal = PALETTE.get(key, PALETTE["wood_light"])
    rgba = hex_rgba(color) if color else pal
    if key.startswith("fabric"):
        m = mat_fabric(k, rgba)
    elif key == "rug":
        m = mat_rug(k, rgba)
    elif key.startswith("wood_") and key != "wood_white":
        m = mat_wood(k, rgba)
    elif key == "floor_oak":
        m = mat_floor_planks(k, (0.42, 0.25, 0.13, 1), (0.36, 0.21, 0.11, 1))
    elif key == "floor_tile":
        m = mat_floor_planks(k, (0.62, 0.62, 0.60, 1), (0.60, 0.60, 0.58, 1), plank_w=0.6, plank_h=0.6,
                             grout=(0.35, 0.35, 0.34, 1), mortar=0.004, rough=0.2, grain=False)
    elif key == "floor_concrete":
        m, nt, p = _principled(k, rgba, 0.7)
    elif key == "glass":
        m = mat_glass(k)
    elif key == "metal_black":
        m, _, _ = _principled(k, rgba, 0.35, 1.0)
    elif key == "metal_steel":
        m, _, _ = _principled(k, rgba, 0.25, 1.0)
    elif key == "ceramic":
        m, _, p = _principled(k, rgba, 0.08)
        p.inputs["Coat Weight"].default_value = 0.5
    else:
        m, _, _ = _principled(k, rgba, ROUGH.get(key, 0.5))
    MATS[k] = m
    return m


PALETTE = {
    "fabric": hex_rgba("#6B747A"), "fabric_light": hex_rgba("#E4DFD6"), "wood_light": hex_rgba("#A87B55"),
    "wood_dark": hex_rgba("#4A3426"), "wood_white": hex_rgba("#ECEAE5"), "metal_black": hex_rgba("#151515"),
    "metal_white": hex_rgba("#F0F0F0"), "metal_steel": hex_rgba("#B8BABC"), "ceramic": hex_rgba("#F6F6F4"),
    "rug": hex_rgba("#B9A58C"), "plant": hex_rgba("#3E6B2F"), "floor_oak": hex_rgba("#A87B55"),
    "floor_tile": hex_rgba("#D2D2CE"), "floor_concrete": hex_rgba("#9C9C98"), "floor_carpet": hex_rgba("#9A928A"),
    "wall_paint": hex_rgba("#EDEAE3"), "exterior": hex_rgba("#D9D6D0"), "frame": hex_rgba("#2E2F31"),
    "door_leaf": hex_rgba("#F1EFEA"), "door_entry": hex_rgba("#5A3E2B"), "plinth": hex_rgba("#5C5C5E"),
    "ground": hex_rgba("#D8D5CF"), "pot": hex_rgba("#B5654A"), "screen": hex_rgba("#0A0A0C"),
    "bedding": hex_rgba("#F2F0EC"), "pillow": hex_rgba("#C9B8A3"), "ceiling": hex_rgba("#F4F3F0"),
}
ROUGH = {"wall_paint": 0.9, "exterior": 0.85, "frame": 0.4, "door_leaf": 0.35, "door_entry": 0.4, "plinth": 0.8,
         "ground": 0.9, "pot": 0.7, "screen": 0.15, "bedding": 0.9, "pillow": 0.9, "ceiling": 0.9,
         "metal_white": 0.3, "plant": 0.6, "wood_white": 0.35}


# --------------------------------------------------------------------------- mesh building
class MB:
    """Accumulate parts into one bmesh with per-part material slots."""

    def __init__(self):
        self.bm = bmesh.new()
        self.mats = []

    def _mi(self, m):
        if m not in self.mats:
            self.mats.append(m)
        return self.mats.index(m)

    def _append(self, src, m, smooth=False, matrix=None):
        mi = self._mi(m)
        if matrix is not None:
            bmesh.ops.transform(src, matrix=matrix, verts=src.verts)
        vmap = {v: self.bm.verts.new(v.co) for v in src.verts}
        for f in src.faces:
            nf = self.bm.faces.new([vmap[v] for v in f.verts])
            nf.material_index = mi
            nf.smooth = smooth
        src.free()

    def box(self, x0, y0, z0, x1, y1, z1, m, bevel=0.0, matrix=None):
        if x1 - x0 < 1e-5 or y1 - y0 < 1e-5 or z1 - z0 < 1e-5:
            return
        b = bmesh.new()
        bmesh.ops.create_cube(b, size=1.0)
        S = Matrix.Diagonal((x1 - x0, y1 - y0, z1 - z0, 1.0))
        T = Matrix.Translation(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
        bmesh.ops.transform(b, matrix=T @ S, verts=b.verts)
        if bevel > 0:
            bev = min(bevel, (x1 - x0) / 2.2, (y1 - y0) / 2.2, (z1 - z0) / 2.2)
            bmesh.ops.bevel(b, geom=list(b.edges), offset=bev, segments=3, profile=0.5, affect="EDGES")
        self._append(b, m, smooth=bevel > 0, matrix=matrix)

    def cyl(self, x, y, z0, z1, r, m, r2=None, seg=32, matrix=None):
        b = bmesh.new()
        bmesh.ops.create_cone(b, cap_ends=True, cap_tris=False, segments=seg, radius1=r,
                              radius2=r if r2 is None else r2, depth=z1 - z0)
        bmesh.ops.translate(b, vec=(x, y, (z0 + z1) / 2), verts=b.verts)
        self._append(b, m, smooth=True, matrix=matrix)

    def sphere(self, x, y, z, r, m, sx=1, sy=1, sz=1, subd=3, matrix=None):
        b = bmesh.new()
        bmesh.ops.create_icosphere(b, subdivisions=subd, radius=r)
        bmesh.ops.transform(b, matrix=Matrix.Translation((x, y, z)) @ Matrix.Diagonal((sx, sy, sz, 1)), verts=b.verts)
        self._append(b, m, smooth=True, matrix=matrix)

    def prism(self, poly, z0, z1, m):
        """Vertical extrusion of a simple polygon (list of xy)."""
        b = bmesh.new()
        bot = [b.verts.new((x, y, z0)) for x, y in poly]
        top = [b.verts.new((x, y, z1)) for x, y in poly]
        b.faces.new(list(reversed(bot)))
        b.faces.new(top)
        n = len(poly)
        for i in range(n):
            j = (i + 1) % n
            b.faces.new([bot[i], bot[j], top[j], top[i]])
        bmesh.ops.recalc_face_normals(b, faces=b.faces)
        self._append(b, m)

    def to_object(self, name, coll, matrix=None):
        me = bpy.data.meshes.new(name)
        self.bm.normal_update()
        self.bm.to_mesh(me)
        self.bm.free()
        for m in self.mats:
            me.materials.append(m)
        ob = bpy.data.objects.new(name, me)
        if matrix is not None:
            ob.matrix_world = matrix
        coll.objects.link(ob)
        return ob


# --------------------------------------------------------------------------- scene
def reset():
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for c in list(bpy.data.collections):
        bpy.data.collections.remove(c)
    for blocks in (bpy.data.meshes, bpy.data.materials, bpy.data.lights, bpy.data.cameras):
        for b in list(blocks):
            blocks.remove(b)


def coll(name):
    c = bpy.data.collections.get(name)
    if not c:
        c = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(c)
    return c


def room_of(x, y, rooms):
    for r in rooms:
        if point_in_poly(x, y, r["net_polygon"]):
            return r
    return None


def build_shell(R):
    d = R["defaults"]
    H = d["wall_height"]
    rooms = R["rooms"]
    C = coll("SHELL")
    CC = coll("CEILING")
    by_wall = {}
    for o in R["openings"]:
        by_wall.setdefault(o["wall"], []).append(o)
    room_mats = {r["id"]: mat("wall_paint", r.get("wall_color")) for r in rooms}
    ext_mat = mat("exterior")
    for w in R["walls"]:
        t = w["thickness"]
        L = w["length"]
        ea, eb = w.get("ext_a", t / 2), w.get("ext_b", t / 2)
        ang = math.atan2(w["dir"][1], w["dir"][0])
        M = Matrix.Translation((w["a"][0], w["a"][1], 0)) @ Matrix.Rotation(ang, 4, "Z")
        mb = MB()
        wm = mat("wall_paint")
        ops = sorted(by_wall.get(w["id"], []), key=lambda o: o["s0"])
        cur = -ea
        for o in ops:
            mb.box(cur, -t / 2, 0, o["s0"], t / 2, H, wm)
            if o["z0"] > 0:
                mb.box(o["s0"], -t / 2, 0, o["s1"], t / 2, o["z0"], wm)
            top = o["z0"] + o["height"]
            if top < H - 1e-4:
                mb.box(o["s0"], -t / 2, top, o["s1"], t / 2, H, wm)
            cur = o["s1"]
        mb.box(cur, -t / 2, 0, L + eb, t / 2, H, wm)
        ob = mb.to_object(w["id"], C, M)
        # per-face material by the room each face looks into
        me = ob.data
        slots = {}
        for f in me.polygons:
            n = (M.to_3x3() @ f.normal)
            if abs(n.z) > 0.5:
                continue
            c = M @ f.center
            px, py = c.x + n.x * 0.06, c.y + n.y * 0.06
            r = room_of(px, py, rooms)
            m = room_mats[r["id"]] if r else ext_mat
            if m.name not in slots:
                if m.name not in [s.name for s in me.materials if s]:
                    me.materials.append(m)
                slots[m.name] = [s.name for s in me.materials].index(m.name)
            f.material_index = slots[m.name]
    # openings
    for o in R["openings"]:
        build_opening(o, H)
    # floors, ceilings, skirting
    for r in rooms:
        mb = MB()
        mb.prism(r["net_polygon"], -0.02, 0.0, mat(r["floor"]))
        mb.to_object(f"FLOOR_{r['id']}", C)
        mb = MB()
        mb.prism(r["net_polygon"], H, H + 0.03, mat("ceiling"))
        mb.to_object(f"CEIL_{r['id']}", CC)
        mb = MB()
        sk = mat("wood_white")
        for s in r.get("skirting", []):
            ax, ay = s["a"]
            bx, by = s["b"]
            L = math.hypot(bx - ax, by - ay)
            ang = math.atan2(by - ay, bx - ax)
            M = Matrix.Translation((ax, ay, 0)) @ Matrix.Rotation(ang, 4, "Z")
            mb.box(0, 0, 0, L, 0.014, 0.08, sk, matrix=M)
        if mb.bm.verts:
            mb.to_object(f"SKIRT_{r['id']}", C)
        else:
            mb.bm.free()
    # plinth slab + ground
    mb = MB()
    mb.prism(R["envelope_polygon"], -d.get("slab_thickness", 0.2), -0.02, mat("plinth"))
    mb.to_object("SLAB", C)
    bx = R["envelope_bbox"]
    cx, cy = (bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2
    mb = MB()
    mb.box(cx - 60, cy - 60, -d.get("slab_thickness", 0.2) - 0.01, cx + 60, cy + 60, -d.get("slab_thickness", 0.2),
           mat("ground"))
    mb.to_object("GROUND", coll("ENV"))


def build_opening(o, H):
    C = coll("OPENINGS")
    t = o["thickness"]
    ux, uy = o["dir"]
    ang = math.atan2(uy, ux)
    # wall-local frame: x along wall from s0, y across (centred), z up
    wall_a = (o["center"][0] - ux * o["s"], o["center"][1] - uy * o["s"])
    M = Matrix.Translation((wall_a[0] + ux * o["s0"], wall_a[1] + uy * o["s0"], o["z0"])) @ Matrix.Rotation(ang, 4, "Z")
    W, Hh = o["width"], o["height"]
    mb = MB()
    fr = mat("frame")
    if o["kind"] == "window":
        fw, fd = 0.06, 0.08
        mb.box(0, -fd / 2, 0, W, fd / 2, fw, fr)
        mb.box(0, -fd / 2, Hh - fw, W, fd / 2, Hh, fr)
        mb.box(0, -fd / 2, 0, fw, fd / 2, Hh, fr)
        mb.box(W - fw, -fd / 2, 0, W, fd / 2, Hh, fr)
        if W > 1.4:
            mb.box(W / 2 - fw / 2, -fd / 2, 0, W / 2 + fw / 2, fd / 2, Hh, fr)
        mb.box(fw, -0.005, fw, W - fw, 0.005, Hh - fw, mat("glass"))
        # sills on both faces
        mb.box(-0.03, -t / 2 - 0.04, -0.02, W + 0.03, -fd / 2, 0.0, mat("wood_white"))
        mb.box(-0.03, fd / 2, -0.02, W + 0.03, t / 2 + 0.04, 0.0, mat("wood_white"))
        mb.to_object(f"WIN_{o['id']}", C, M)
    else:
        cw = 0.05
        cas = mat("wood_white")
        mb.box(-cw, -t / 2 - 0.01, 0, 0, t / 2 + 0.01, Hh + cw, cas)
        mb.box(W, -t / 2 - 0.01, 0, W + cw, t / 2 + 0.01, Hh + cw, cas)
        mb.box(0, -t / 2 - 0.01, Hh, W, t / 2 + 0.01, Hh + cw, cas)
        mb.to_object(f"DOORFRAME_{o['id']}", C, M)
        # leaf, opened 75% of its swing, hinged at hinge_point on the swing-side face
        hx, hy = o["hinge_point"]
        a = o["closed_angle"] + (o["open_angle"] - o["closed_angle"]) * 0.82
        lt = 0.04
        sgn = o["swing_sign"]
        lw = W - 0.01
        LM = Matrix.Translation((hx, hy, 0)) @ Matrix.Rotation(a, 4, "Z")
        leaf = MB()
        lm = mat("door_entry") if o.get("opens_into") and any(
            s == "exterior" for s in o["sides"].values()) else mat("door_leaf")
        # leaf thickness grows away from the wall face (into the swing side)
        off = -lt if (math.sin(o["open_angle"] - o["closed_angle"]) > 0) else 0.0
        leaf.box(0.0, off, 0.005, lw, off + lt, Hh - 0.005, lm, bevel=0.003)
        hm = mat("metal_steel")
        leaf.box(lw - 0.17, off - 0.055, 0.99, lw - 0.06, off + lt + 0.055, 1.01, hm)
        leaf.to_object(f"DOOR_{o['id']}", C, LM)


# --------------------------------------------------------------------------- furniture
def build_item(it, H):
    C = coll("FURNITURE_CEILING") if it["layer"] == "ceiling" else coll("FURNITURE")
    w, d, h = it["size"]
    t = it["type"]
    col = it.get("color")
    mm = it["material"]
    M = Matrix.Translation((it["center"][0], it["center"][1], it["z0"])) @ Matrix.Rotation(
        math.radians(it["rotation_deg"]), 4, "Z")
    mb = MB()
    main = mat(mm, col)
    leg = mat("metal_black")
    x0, x1, y0, y1 = -w / 2, w / 2, -d / 2, d / 2  # front is -y
    lights = []
    if t in ("sofa", "armchair"):
        arm = 0.16 if t == "sofa" else 0.15
        seat_h = 0.42
        # parts are staggered by 5-10 mm so no two same-facing faces coincide (see coplanar note below)
        mb.box(x0 + 0.01, y0 + 0.01, 0.07, x1 - 0.01, y1 - 0.01, seat_h - 0.12, main, bevel=0.02)  # base
        mb.box(x0, y1 - 0.2, 0.065, x1, y1, h, main, bevel=0.04)                                   # back
        mb.box(x0 + 0.005, y0, 0.06, x0 + arm, y1 - 0.005, 0.62, main, bevel=0.04)                 # arms
        mb.box(x1 - arm, y0, 0.06, x1 - 0.005, y1 - 0.005, 0.62, main, bevel=0.04)
        n = 3 if (t == "sofa" and w > 1.9) else (2 if t == "sofa" else 1)
        cw = (w - 2 * arm) / n
        for i in range(n):
            cx0 = x0 + arm + i * cw
            mb.box(cx0 + 0.005, y0 + 0.02, seat_h - 0.12, cx0 + cw - 0.005, y1 - 0.2, seat_h, main, bevel=0.05)
            mb.box(cx0 + 0.01, y1 - 0.36, seat_h, cx0 + cw - 0.01, y1 - 0.2, h - 0.08, main, bevel=0.06)
        for lx in (x0 + 0.06, x1 - 0.06):
            for ly in (y0 + 0.06, y1 - 0.06):
                mb.cyl(lx, ly, 0.0, 0.06, 0.02, leg)
    elif t in ("coffee_table", "side_table", "dining_table", "desk"):
        top = 0.035
        mb.box(x0, y0, h - top, x1, y1, h, main, bevel=0.006)
        inset = 0.06
        for lx in (x0 + inset, x1 - inset):
            for ly in (y0 + inset, y1 - inset):
                mb.box(lx - 0.02, ly - 0.02, 0, lx + 0.02, ly + 0.02, h - top, leg if t != "desk" else main)
    elif t == "rug":
        mb.box(x0, y0, 0.0, x1, y1, h, main, bevel=0.004)
    elif t in ("bed", "bed_single"):
        frame_h, matt = 0.30, 0.22
        fm = mat("wood_light")
        mb.box(x0, y0, 0.05, x1, y1 - 0.005, frame_h, fm, bevel=0.01)
        mb.box(x0 + 0.03, y0 + 0.03, frame_h, x1 - 0.03, y1 - 0.06, frame_h + matt, mat("bedding"), bevel=0.05)
        mb.box(x0 - 0.01, y0 - 0.01, frame_h + 0.06, x1 + 0.01, y0 + (d * 0.62), frame_h + matt + 0.05,
               main, bevel=0.05)                                                                     # duvet
        mb.box(x0 + 0.02, y1 - 0.1, 0.06, x1 - 0.02, y1, h, mat("fabric", "#8A8178"), bevel=0.04)      # headboard
        np_ = 2 if w > 1.2 else 1
        pw = (w - 0.2) / np_
        for i in range(np_):
            px0 = x0 + 0.1 + i * pw
            mb.box(px0 + 0.03, y1 - 0.5, frame_h + matt, px0 + pw - 0.03, y1 - 0.13, frame_h + matt + 0.14,
                   mat("pillow"), bevel=0.06)
        for lx in (x0 + 0.05, x1 - 0.05):
            for ly in (y0 + 0.05, y1 - 0.05):
                mb.box(lx - 0.025, ly - 0.025, 0, lx + 0.025, ly + 0.025, 0.05, leg)
    elif t in ("nightstand", "dresser", "tv_unit", "kitchen_counter", "vanity"):
        # kitchen_counter: the carcass stops under the 30 mm worktop, so no two faces are coplanar
        # (coincident same-facing faces shade black in Cycles because the shadow ray hits the twin face).
        # Total height stays h, which matches the catalog height and the IFC footprint prism.
        top_t = 0.03 if t == "kitchen_counter" else 0.0
        mb.box(x0, y0, 0.08, x1, y1, h - top_t, main, bevel=0.004)
        nd = 1 if t == "nightstand" else (2 if t in ("tv_unit", "vanity") else 3)
        dh = (h - 0.12) / (1 if t in ("tv_unit", "kitchen_counter") else nd)
        rows = 1 if t in ("tv_unit", "kitchen_counter") else nd
        cols = nd if t in ("tv_unit", "kitchen_counter") else 1
        for i in range(rows):
            for j in range(cols):
                cw = (w - 0.02) / cols
                fx0 = x0 + 0.01 + j * cw
                fz0 = 0.1 + i * dh
                mb.box(fx0 + 0.005, y0 - 0.01, fz0 + 0.005, fx0 + cw - 0.005, y0, fz0 + dh - 0.01, main, bevel=0.002)
                mb.box(fx0 + cw / 2 - 0.06, y0 - 0.025, fz0 + dh - 0.06, fx0 + cw / 2 + 0.06, y0 - 0.01, fz0 + dh - 0.045,
                       leg)
        for lx in (x0 + 0.04, x1 - 0.04):
            for ly in (y0 + 0.04, y1 - 0.04):
                mb.box(lx - 0.015, ly - 0.015, 0, lx + 0.015, ly + 0.015, 0.08, leg)
        if t == "kitchen_counter":
            mb.box(x0 - 0.01, y0 - 0.02, h - top_t, x1 + 0.01, y1, h, mat("floor_concrete"))
        if t == "vanity":
            mb.box(-0.22, y0 + 0.08, h - 0.02, 0.22, y1 - 0.06, h + 0.12, mat("ceramic"), bevel=0.03)
        if t == "tv_unit":
            mb.box(-0.62, -0.03, h + 0.06, 0.62, 0.0, h + 0.78, mat("screen"), bevel=0.004)
            mb.box(-0.15, -0.08, h, 0.15, 0.08, h + 0.01, leg)
            mb.box(-0.02, -0.015, h + 0.01, 0.02, -0.005, h + 0.07, leg)
    elif t == "wardrobe":
        mb.box(x0, y0 + 0.02, 0, x1, y1, h, main, bevel=0.004)
        nd = max(2, round(w / 0.5))
        dw = (w - 0.01) / nd
        for i in range(nd):
            fx0 = x0 + 0.005 + i * dw
            mb.box(fx0 + 0.003, y0, 0.06, fx0 + dw - 0.003, y0 + 0.02, h - 0.01, main, bevel=0.002)
            hx = fx0 + dw - 0.05 if i % 2 == 0 else fx0 + 0.05
            mb.box(hx - 0.008, y0 - 0.025, h * 0.42, hx + 0.008, y0, h * 0.62, leg)
    elif t == "bookshelf":
        th = 0.025
        mb.box(x0, y0, 0, x0 + th, y1, h, main)
        mb.box(x1 - th, y0, 0, x1, y1, h, main)
        mb.box(x0 + th, y1 - 0.01, 0, x1 - th, y1, h, main)          # back panel between the sides
        ns = max(3, int(h / 0.38))
        for i in range(ns + 1):
            z = i * (h - th) / ns
            mb.box(x0 + th, y0, z, x1 - th, y1 - 0.01, z + th, main)  # shelves between sides, in front of back
            if 0 < i < ns + 1 and i < ns:
                bx = x0 + 0.05
                k = 0
                while bx < x1 - 0.1:
                    bw = 0.03 + 0.012 * ((i * 7 + k * 3) % 4)
                    bh = 0.2 + 0.03 * ((i + k) % 3)
                    mb.box(bx, y0 + 0.05, z + th, bx + bw, y1 - 0.03, z + th + bh,
                           mat("fabric", ["#8B3A3A", "#2F4F6F", "#C9B37E", "#556B2F"][(i + k) % 4]))
                    bx += bw + 0.004
                    k += 1
    elif t == "chair":
        sh = 0.45
        mb.box(x0, y0, sh - 0.04, x1, y1, sh, main, bevel=0.01)
        mb.box(x0, y1 - 0.04, sh, x1, y1, h, main, bevel=0.01)
        for lx in (x0 + 0.03, x1 - 0.03):
            for ly in (y0 + 0.03, y1 - 0.03):
                mb.box(lx - 0.015, ly - 0.015, 0, lx + 0.015, ly + 0.015, sh - 0.04, main)
    elif t == "fridge":
        mb.box(x0, y0, 0, x1, y1, h, main, bevel=0.01)
        mb.box(x0 + 0.05, y0 - 0.04, h * 0.35, x0 + 0.07, y0, h * 0.55, leg)
        mb.box(x0 + 0.05, y0 - 0.04, h * 0.65, x0 + 0.07, y0, h * 0.85, leg)
    elif t == "toilet":
        mb.box(-0.15, y1 - 0.18, 0.4, 0.15, y1, h, main, bevel=0.03)
        mb.cyl(0, -0.05, 0, 0.38, 0.17, main, r2=0.19)
        mb.cyl(0, -0.05, 0.38, 0.41, 0.19, main)
    elif t == "shower_tray":
        mb.box(x0, y0, 0, x1, y1, h, main, bevel=0.01)
        mb.box(x0, y0, h, x0 + 0.008, y1, 2.0, mat("glass"))
    elif t == "bathtub":
        mb.box(x0, y0, 0, x1, y1, h, main, bevel=0.03)
        mb.box(x0 + 0.08, y0 + 0.08, h - 0.35, x1 - 0.08, y1 - 0.08, h - 0.01, mat("glass"))
    elif t == "plant":
        pot = mat("pot")
        mb.cyl(0, 0, 0, 0.36, w * 0.32, pot, r2=w * 0.4)
        lf = mat("plant", col)
        blobs = [(0, 0, 0.75, 0.24), (0.1, 0.05, 0.95, 0.2), (-0.09, -0.06, 1.0, 0.18), (0.04, -0.1, 0.62, 0.18),
                 (-0.06, 0.1, 0.85, 0.19)]
        for bx, by, bz, br in blobs:
            mb.sphere(bx * w / 0.45, by * w / 0.45, bz * h / 1.2, br * w / 0.45, lf, sz=1.15, subd=2)
        mb.cyl(0, 0, 0.3, 0.75 * h / 1.2, 0.012, mat("wood_dark"))
    elif t == "floor_lamp":
        mb.cyl(0, 0, 0, 0.025, 0.15, leg)
        mb.cyl(0, 0, 0.025, h - 0.25, 0.012, leg)
        mb.cyl(0, 0, h - 0.3, h, 0.16, mat("shade_emit"), r2=0.12)
        lights.append(("POINT", (0, 0, h - 0.18), 0.08))
    elif t == "table_lamp":
        mb.cyl(0, 0, 0, 0.02, 0.07, leg)
        mb.cyl(0, 0, 0.02, h - 0.18, 0.01, leg)
        mb.cyl(0, 0, h - 0.2, h, 0.12, mat("shade_emit"), r2=0.09)
        lights.append(("POINT", (0, 0, h - 0.1), 0.05))
    elif t == "pendant_light":
        top_local = H - it["z0"]
        mb.cyl(0, 0, h, top_local - 0.01, 0.004, leg)
        mb.cyl(0, 0, 0.0, h, w / 2, mat("metal_black"), r2=0.05)
        mb.cyl(0, 0, 0.02, 0.03, w / 2 - 0.02, mat("shade_emit"))
        mb.cyl(0, 0, top_local - 0.02, top_local, 0.06, leg)
        lights.append(("POINT", (0, 0, 0.06), 0.06))
    elif t == "ceiling_light":
        mb.cyl(0, 0, 0, h, w / 2, mat("metal_white"))
        mb.cyl(0, 0, -0.005, 0.0, w / 2 - 0.02, mat("panel_emit"))
        lights.append(("AREA", (0, 0, -0.01), w * 0.8))
    else:  # generic box
        mb.box(x0, y0, 0, x1, y1, h, main, bevel=0.01)
    ob = mb.to_object(f"F_{it['id']}", C, M)
    ob["kira_type"] = t
    ob["kira_room"] = it["room"]
    if it.get("light"):
        li = it["light"]
        for kind, pos, size in lights:
            ld = bpy.data.lights.new(f"L_{it['id']}", type=kind)
            ld.energy = li["power_w"]
            ld.color = kelvin_rgb(li["temp_k"])
            if kind == "POINT":
                ld.shadow_soft_size = size
            else:
                ld.shape = "DISK"
                ld.size = size
            lo = bpy.data.objects.new(f"L_{it['id']}", ld)
            lo.matrix_world = M @ Matrix.Translation(pos)
            coll("LIGHTS").objects.link(lo)
    return ob


def emit_mats():
    MATS["shade_emit"] = mat_emit("shade_emit", kelvin_rgb(2900), 4.0)
    MATS["panel_emit"] = mat_emit("panel_emit", kelvin_rgb(3500), 6.0)
    MATS["shade_emit"]["kira_flat"] = [1.0, 0.85, 0.65, 1.0]
    MATS["panel_emit"]["kira_flat"] = [1.0, 0.95, 0.85, 1.0]


# --------------------------------------------------------------------------- world, sun, cameras
def setup_world(R):
    sc = bpy.context.scene
    rd = R.get("render", {})
    # sun from the side with most windows (outward normals), unless specified
    if "sun_azimuth_deg" in rd:
        az = math.radians(rd["sun_azimuth_deg"])
    else:
        sx = sy = 0.0
        walls = {w["id"]: w for w in R["walls"]}
        for o in R["openings"]:
            if o["kind"] != "window":
                continue
            nx, ny = o["normal"]
            # outward = towards exterior side
            if o["sides"].get("+") != "exterior":
                nx, ny = -nx, -ny
            sx += nx * o["width"]
            sy += ny * o["width"]
        az = math.atan2(sy, sx) + math.radians(25) if (sx or sy) else math.radians(225)
    el = math.radians(rd.get("sun_elevation_deg", 38))
    to_sun = Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)))
    world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    sc.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    sky = nt.nodes.new("ShaderNodeTexSky")
    sky.sky_type = "NISHITA"
    sky.sun_disc = False
    sky.sun_elevation = el
    sky.sun_rotation = az - math.pi / 2
    sky.altitude = 100
    sky.air_density = 1.0
    sky.dust_density = 1.5
    bg.inputs["Strength"].default_value = 0.18
    nt.links.new(sky.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    ld = bpy.data.lights.new("SUN", type="SUN")
    ld.energy = 4.0
    ld.angle = math.radians(1.5)
    ld.color = (1.0, 0.95, 0.88)
    so = bpy.data.objects.new("SUN", ld)
    so.rotation_euler = (-to_sun).to_track_quat("-Z", "Y").to_euler()
    coll("LIGHTS").objects.link(so)
    # portals in every window (only help when ceilings are on, i.e. eye views)
    for o in R["openings"]:
        if o["kind"] != "window":
            continue
        nx, ny = o["normal"]
        if o["sides"].get("+") == "exterior":
            nx, ny = -nx, -ny  # point inward
        lp = bpy.data.lights.new(f"PORTAL_{o['id']}", type="AREA")
        lp.shape = "RECTANGLE"
        lp.size = o["width"]
        lp.size_y = o["height"]
        lp.cycles.is_portal = True
        po = bpy.data.objects.new(f"PORTAL_{o['id']}", lp)
        c = Vector((o["center"][0] - nx * (o["thickness"] / 2 + 0.01),
                    o["center"][1] - ny * (o["thickness"] / 2 + 0.01), o["z0"] + o["height"] / 2))
        po.location = c
        inward = Vector((nx, ny, 0))
        po.rotation_euler = inward.to_track_quat("-Z", "Y").to_euler()
        coll("PORTALS").objects.link(po)
    return az


def look_at(ob, target):
    d = Vector(target) - ob.location
    ob.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def make_cameras(R, axo_az_deg):
    bx = R["envelope_bbox"]
    H = R["defaults"]["wall_height"]
    cx, cy = (bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2
    W, D = bx[2] - bx[0], bx[3] - bx[1]
    C = coll("CAMERAS")
    cams = {}
    # plan: orthographic top view
    cd = bpy.data.cameras.new("CAM_plan")
    cd.type = "ORTHO"
    cd.ortho_scale = max(W, D) * 1.08
    cd.clip_end = 200
    co = bpy.data.objects.new("CAM_plan", cd)
    co.location = (cx, cy, H + 20)
    co.rotation_euler = (0, 0, 0)
    C.objects.link(co)
    cams["plan"] = (co, (W * 1.08, D * 1.08))
    # axo: bird's-eye perspective cutaway
    cd = bpy.data.cameras.new("CAM_axo")
    cd.lens = 35
    cd.clip_end = 300
    co = bpy.data.objects.new("CAM_axo", cd)
    az = math.radians(axo_az_deg)
    el = math.radians(58)
    rad = 0.5 * math.sqrt(W * W + D * D + H * H)
    fov = 2 * math.atan(18 / 35 * 9 / 16)
    # Framing: start close, back off until all 8 envelope corners sit inside 88% of the 16:9 frame.
    # (A fixed 0.80 x bounding-sphere distance cropped the far wall top on L-plans.)
    tan_h, tan_v, fill = 18 / 35, 18 / 35 * 9 / 16, 0.88
    corners = [Vector((x, y, z)) for x in (bx[0] - 0.1, bx[2] + 0.1) for y in (bx[1] - 0.1, bx[3] + 0.1)
               for z in (0.0, H)]
    dist = rad / math.sin(fov / 2) * 0.55
    for _ in range(60):
        co.location = (cx + dist * math.cos(el) * math.cos(az), cy + dist * math.cos(el) * math.sin(az),
                       dist * math.sin(el))
        look_at(co, (cx, cy, 0.2))
        inv = (Matrix.Translation(co.location) @ co.rotation_euler.to_matrix().to_4x4()).inverted()
        ok = True
        for c in corners:
            p = inv @ c
            if p.z >= -0.1 or abs(p.x / -p.z) > fill * tan_h or abs(p.y / -p.z) > fill * tan_v:
                ok = False
                break
        if ok:
            break
        dist *= 1.03
    C.objects.link(co)
    cams["axo"] = (co, (16, 9))
    # eye-level per room: score corner + wall-midpoint candidates, keep the best view
    for r in R["rooms"]:
        nb = r["net_bbox"]
        best = None
        items = [f for f in R["furniture"] if f["room"] == r["id"] and f["layer"] != "ceiling"]
        cxr, cyr = (nb[0] + nb[2]) / 2, (nb[1] + nb[3]) / 2
        cands = []
        for (px, py) in ((nb[0], nb[1]), (nb[2], nb[1]), (nb[2], nb[3]), (nb[0], nb[3])):
            ix = px + (0.35 if px == nb[0] else -0.35)
            iy = py + (0.35 if py == nb[1] else -0.35)
            cands.append((ix, iy, nb[0] + nb[2] - px, nb[1] + nb[3] - py))
        for (ix, iy, tx, ty) in ((cxr, nb[1] + 0.3, cxr, nb[3]), (cxr, nb[3] - 0.3, cxr, nb[1]),
                                 (nb[0] + 0.3, cyr, nb[2], cyr), (nb[2] - 0.3, cyr, nb[0], cyr)):
            cands.append((ix, iy, tx, ty))
        doorway = set()
        for o in R["openings"]:
            if o["kind"] == "door" and r["id"] in o["sides"].values():
                sgn = 1 if o["sides"]["+"] == r["id"] else -1
                nx, ny = o["normal"]
                d_in = o["thickness"] / 2 + 0.25
                ix, iy = o["center"][0] + sgn * nx * d_in, o["center"][1] + sgn * ny * d_in
                # look across the room, through the room centre
                tx, ty = cxr + (cxr - ix) * 0.6, cyr + (cyr - iy) * 0.6
                cands.append((ix, iy, tx, ty))
                doorway.add((round(ix, 4), round(iy, 4)))
        override = (R.get("render", {}).get("eye_cameras") or {}).get(r["id"])
        if override:
            cands = [(override["from"][0], override["from"][1], override["to"][0], override["to"][1])]
        for ix, iy, tx, ty in cands:
            if not override and not point_in_poly(ix, iy, r["net_polygon"]):
                continue
            dirv = Vector((tx - ix, ty - iy)).normalized()
            score = 0.0
            blocked = False
            for f in items:
                fx, fy = f["center"]
                v = Vector((fx - ix, fy - iy))
                fp = f["footprint"]
                near = min(_seg_dist(ix, iy, fp[k], fp[(k + 1) % len(fp)]) for k in range(len(fp)))
                tall = f["z0"] + f["size"][2] > 1.2
                if point_in_poly(ix, iy, fp):
                    score -= 100 if tall else 5        # camera standing in/over furniture
                    near = 0.0
                if near < 0.4 and tall:
                    blocked = True
                if v.length > 0.3 and v.normalized().dot(dirv) > math.cos(math.radians(45)):
                    area = f["size"][0] * f["size"][1]
                    score += area * min(1.0, near / 1.5) if near >= 0.9 else -2 * area  # close = clutter
            if blocked:
                score -= 100
            # avoid spots next to a door hinge (the open leaf fills the frame); doorway shots exempt
            for o in R["openings"]:
                if (round(ix, 4), round(iy, 4)) in doorway or override:
                    break
                if o["kind"] == "door" and r["id"] in o["sides"].values():
                    hx, hy = o["hinge_point"]
                    cx_, cy_ = o["center"]
                    if min(math.hypot(hx - ix, hy - iy), math.hypot(cx_ - ix, cy_ - iy)) < 1.2:
                        score -= 50
            # prefer looking towards windows (daylit backdrop is the arch-viz convention for "inviting")
            for o in R["openings"]:
                if o["kind"] == "window" and r["id"] in o["sides"].values():
                    v = Vector((o["center"][0] - ix, o["center"][1] - iy))
                    if v.length > 0.5 and v.normalized().dot(dirv) > 0.5:
                        score += 0.5
            if best is None or score > best[0]:
                best = (score, ix, iy, tx, ty)
        if not best:
            continue
        _, ix, iy, tx, ty = best
        cd = bpy.data.cameras.new(f"CAM_eye_{r['id']}")
        cd.lens = 17
        cd.clip_start = 0.05
        co = bpy.data.objects.new(f"CAM_eye_{r['id']}", cd)
        co.location = (ix, iy, 1.45)
        look_at(co, (tx, ty, 1.05))
        C.objects.link(co)
        cams[f"eye:{r['id']}"] = (co, (16, 9))
    return cams


# --------------------------------------------------------------------------- render
def configure_render(preset_name):
    P = PRESETS[preset_name]
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    cy = sc.cycles
    cy.device = "CPU"
    cy.samples = P["samples"]
    cy.use_adaptive_sampling = True
    cy.adaptive_threshold = P["adaptive"]
    cy.use_denoising = True
    try:
        cy.denoiser = "OPENIMAGEDENOISE"
        cy.denoising_input_passes = "RGB_ALBEDO_NORMAL"
        cy.denoising_prefilter = "ACCURATE" if preset_name == "final" else "FAST"
    except Exception:  # noqa: BLE001
        pass
    cy.max_bounces = P["bounces"]
    cy.diffuse_bounces = min(4, P["bounces"])
    cy.glossy_bounces = 3
    cy.transmission_bounces = 6
    cy.transparent_max_bounces = 8
    cy.sample_clamp_indirect = 10.0
    cy.use_light_tree = True
    try:
        cy.use_guiding = P["guiding"]
        cy.use_surface_guiding = P["guiding"]
        cy.use_volume_guiding = False
    except Exception:  # noqa: BLE001
        pass
    sc.render.threads_mode = "AUTO"
    sc.view_settings.view_transform = "AgX"
    try:
        sc.view_settings.look = "AgX - Medium High Contrast"
    except Exception:  # noqa: BLE001
        pass
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_depth = "8"
    sc.render.film_transparent = False
    return P


def set_ceilings(visible):
    for name in ("CEILING", "PORTALS", "FURNITURE_CEILING"):
        c = bpy.data.collections.get(name)
        if c:
            c.hide_render = not visible


def render_view(view, preset, out_dir, cams_aspect):
    sc = bpy.context.scene
    P = PRESETS[preset]
    cam = bpy.data.objects.get("CAM_" + view.replace(":", "_"))
    if cam is None:
        raise RuntimeError(f"no camera for view '{view}'")
    sc.camera = cam
    aw, ah = cams_aspect.get(view, (16, 9))
    if aw >= ah:
        rx, ry = P["long"], max(int(P["long"] * ah / aw), int(P["long"] * 0.5))
    else:
        ry, rx = P["long"], max(int(P["long"] * aw / ah), int(P["long"] * 0.5))
    sc.render.resolution_x, sc.render.resolution_y = rx, ry
    sc.render.resolution_percentage = 100
    if cam.data.type == "ORTHO":
        cam.data.sensor_fit = "AUTO"
    eye = view.startswith("eye:")
    set_ceilings(eye)
    sc.view_settings.exposure = 0.8 if eye else 0.0
    fn = os.path.join(out_dir, f"{view.replace(':', '_')}_{preset}.png")
    sc.render.filepath = fn
    t0 = time.time()
    bpy.ops.render.render(write_still=True)
    dt = time.time() - t0
    return {"view": view, "preset": preset, "file": fn, "seconds": round(dt, 1), "resolution": [rx, ry],
            "samples": P["samples"], "path_guiding": P["guiding"], "denoiser": "OIDN", "engine": "CYCLES/CPU"}


# --------------------------------------------------------------------------- glTF
def export_glb(path):
    """Export with flat PBR twins of the procedural materials (glTF can't carry node textures)."""
    flat = {}
    swaps = []
    for ob in bpy.data.objects:
        if ob.type != "MESH":
            continue
        for i, slot in enumerate(ob.material_slots):
            m = slot.material
            if not m:
                continue
            if m.name not in flat:
                fm = bpy.data.materials.new(m.name + "__gltf")
                fm.use_nodes = True
                p = fm.node_tree.nodes["Principled BSDF"]
                rgba = list(m.get("kira_flat", m.diffuse_color))
                p.inputs["Base Color"].default_value = rgba
                p.inputs["Roughness"].default_value = float(m.get("kira_rough", 0.5))
                p.inputs["Metallic"].default_value = float(m.get("kira_metal", 0.0))
                if rgba[3] < 1.0:
                    p.inputs["Alpha"].default_value = rgba[3]
                    fm.blend_method = "BLEND" if hasattr(fm, "blend_method") else None
                if m.name in ("shade_emit", "panel_emit"):
                    p.inputs["Emission Color"].default_value = rgba
                    p.inputs["Emission Strength"].default_value = 1.0
                flat[m.name] = fm
            swaps.append((ob, i, m))
            ob.material_slots[i].material = flat[m.name]
    for ob in bpy.data.objects:
        ob.select_set(False)
    skip = {"CEILING", "ENV", "CAMERAS", "LIGHTS", "PORTALS"}
    for c in bpy.data.collections:
        if c.name in skip:
            continue
        for ob in c.objects:
            if ob.type == "MESH":
                ob.select_set(True)
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True, export_apply=True,
                              export_yup=True, export_cameras=False, export_lights=False)
    for ob, i, m in swaps:
        ob.material_slots[i].material = m
    for fm in flat.values():
        bpy.data.materials.remove(fm)


# --------------------------------------------------------------------------- main
def main():
    out_dir = os.path.abspath(_arg("--out", "."))
    os.makedirs(out_dir, exist_ok=True)
    preset = _arg("--render")
    views = [v for v in (_arg("--views", "") or "").split(",") if v]
    report = {"ok": True, "blender": bpy.app.version_string, "renders": [], "outputs": {}}
    t_start = time.time()
    if _arg("--render-only", flag=True):
        cams_aspect = json.loads(bpy.context.scene.get("kira_cam_aspect", "{}"))
    else:
        R = json.load(open(_arg("--resolved")))
        reset()
        emit_mats()
        sc = bpy.context.scene
        sc.unit_settings.system = "METRIC"
        sc.unit_settings.scale_length = 1.0
        build_shell(R)
        furnish = _arg("--furnish", flag=True)
        if furnish:
            for it in R["furniture"]:
                build_item(it, R["defaults"]["wall_height"])
        rd = R.get("render", {})
        sun_az = setup_world(R)
        axo_az = rd.get("axo_azimuth_deg", 235.0)
        cams = make_cameras(R, axo_az)
        cams_aspect = {k: v[1] for k, v in cams.items()}
        sc["kira_cam_aspect"] = json.dumps(cams_aspect)
        sc["kira_views"] = json.dumps(sorted(cams))
        sc.camera = cams["axo"][0]
        configure_render("draft")
        set_ceilings(False)
        report["build_seconds"] = round(time.time() - t_start, 1)
        report["objects"] = len(bpy.data.objects)
        report["furnished"] = furnish
        report["views_available"] = sorted(cams)
        glb = _arg("--glb")
        if glb:
            export_glb(glb)
            report["outputs"]["glb"] = glb
        blend = _arg("--blend")
        if blend:
            bpy.ops.wm.save_as_mainfile(filepath=blend, compress=True)
            report["outputs"]["blend"] = blend
    if preset:
        configure_render(preset)
        if not views:
            views = json.loads(bpy.context.scene.get("kira_views", '["plan","axo"]'))
        for v in views:
            r = render_view(v, preset, out_dir, cams_aspect)
            print(f"KIRA3D render {v} {preset}: {r['seconds']} s", flush=True)
            report["renders"].append(r)
    report["total_seconds"] = round(time.time() - t_start, 1)
    rp = os.path.join(out_dir, "blender_report.json")
    with open(rp, "w") as fh:
        json.dump(report, fh, indent=2)
    print("KIRA3D_RESULT " + json.dumps(report), flush=True)


try:
    main()
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    print("KIRA3D_RESULT " + json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}), flush=True)
    sys.exit(1)
