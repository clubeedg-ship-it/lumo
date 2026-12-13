"""Fast 2D annotated plan PNG (Pillow): walls, openings, door swings, furniture, dims, clash highlights."""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont

from .catalog import MATERIALS


def _font(size):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def draw_plan(res: dict, path: str, highlights: dict | None = None, px_per_m: int = 110, title: str | None = None):
    """highlights: {"furniture": {id: reason}, "polygons": [(coords, rgba)]} drawn in red."""
    hl = highlights or {}
    bx = res["envelope_bbox"]
    m = 1.2
    W = int((bx[2] - bx[0] + 2 * m) * px_per_m)
    H = int((bx[3] - bx[1] + 2 * m) * px_per_m) + 40
    img = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(img, "RGBA")

    def T(p):
        return ((p[0] - bx[0] + m) * px_per_m, H - 40 - (p[1] - bx[1] + m) * px_per_m)

    f_s, f_m, f_l = _font(11), _font(14), _font(18)
    for r in res["rooms"]:
        dr.polygon([T(p) for p in r["net_polygon"]], fill=(246, 240, 230, 255))
    for f in res["furniture"]:
        if f["layer"] == "floor":
            col = MATERIALS.get(f["material"], MATERIALS["rug"])[0]
            dr.polygon([T(p) for p in f["footprint"]], fill=tuple(int(c * 255) for c in col[:3]) + (70,),
                       outline=(150, 130, 110, 255))
    for w in res["walls"]:
        dr.polygon([T(p) for p in w["footprint"]], fill=(40, 40, 42, 255))
    for o in res["openings"]:
        ux, uy = o["dir"]
        nx, ny = o["normal"]
        c = o["center"]
        t = o["thickness"] / 2 + 0.01
        a = (c[0] - ux * o["width"] / 2, c[1] - uy * o["width"] / 2)
        b = (c[0] + ux * o["width"] / 2, c[1] + uy * o["width"] / 2)
        quad = [(a[0] + nx * t, a[1] + ny * t), (b[0] + nx * t, b[1] + ny * t), (b[0] - nx * t, b[1] - ny * t),
                (a[0] - nx * t, a[1] - ny * t)]
        dr.polygon([T(p) for p in quad], fill=(255, 255, 255, 255))
        if o["kind"] == "window":
            for off in (-0.03, 0.03):
                dr.line([T((a[0] + nx * off, a[1] + ny * off)), T((b[0] + nx * off, b[1] + ny * off))],
                        fill=(40, 110, 200, 255), width=3)
            dr.text(T((c[0] + nx * 0.35, c[1] + ny * 0.35)), o["id"], fill=(40, 110, 200), font=f_s, anchor="mm")
        else:
            dr.polygon([T(p) for p in o["swing_polygon"]], fill=(220, 60, 60, 25), outline=(200, 60, 60, 200))
            dr.line([T(o["hinge_point"]), T(o["swing_polygon"][-1])], fill=(200, 60, 60, 255), width=3)
            dr.text(T((c[0] - nx * 0.35, c[1] - ny * 0.35)), o["id"], fill=(200, 60, 60), font=f_s, anchor="mm")
    bad = hl.get("furniture", {})
    for f in res["furniture"]:
        if f["layer"] == "floor":
            continue
        red = f["id"] in bad
        col = MATERIALS.get(f["material"], MATERIALS["wood_light"])[0]
        fill = (230, 40, 40, 150) if red else tuple(int(c * 255) for c in col[:3]) + (150 if f["layer"] != "ceiling" else 40,)
        outline = (200, 0, 0, 255) if red else (60, 60, 60, 255)
        dr.polygon([T(p) for p in f["footprint"]], fill=fill, outline=outline, width=3 if red else 1)
        cx, cy = f["center"]
        # facing tick
        import math
        a = math.radians(f["facing_deg"])
        r = min(f["size"][0], f["size"][1]) / 2
        dr.line([T((cx, cy)), T((cx + math.cos(a) * r, cy + math.sin(a) * r))], fill=(0, 0, 0, 160), width=2)
        if f["layer"] in ("normal",) or red:
            dr.text(T((cx, cy)), f["id"], fill=(0, 0, 0), font=f_s, anchor="mm")
    for poly, rgba in hl.get("polygons", []):
        dr.polygon([T(p) for p in poly], fill=rgba, outline=(255, 0, 0, 255))
    for r in res["rooms"]:
        nb = r["net_bbox"]
        cx, cy = (nb[0] + nb[2]) / 2, (nb[1] + nb[3]) / 2
        dr.text(T((cx, cy)), f"{r['name']}  {r['net_area']:.2f} m²", fill=(30, 30, 30, 255), font=f_m,
                anchor="mm", stroke_width=3, stroke_fill=(255, 255, 255))
        # net dims
        y = nb[1] + 0.12
        dr.line([T((nb[0], y)), T((nb[2], y))], fill=(0, 120, 0, 255), width=1)
        dr.text(T((cx, y + 0.1)), f"{nb[2] - nb[0]:.3f}", fill=(0, 120, 0), font=f_s, anchor="mm")
        x = nb[0] + 0.12
        dr.line([T((x, nb[1])), T((x, nb[3]))], fill=(0, 120, 0, 255), width=1)
        dr.text(T((x + 0.25, cy)), f"{nb[3] - nb[1]:.3f}", fill=(0, 120, 0), font=f_s, anchor="mm")
    dr.text((10, 8), title or res["name"], fill=(0, 0, 0), font=f_l)
    # scale bar 1 m
    sx, sy = 10, H - 22
    dr.rectangle([sx, sy, sx + px_per_m, sy + 6], fill=(0, 0, 0))
    dr.text((sx + px_per_m + 8, sy - 4), "1 m", fill=(0, 0, 0), font=f_s)
    img.save(path)
    return path
