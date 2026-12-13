"""Wall elevations: one DXF (model space in mm + paperspace A3 layout at a fixed scale) and one vector PDF per wall.

Viewed from the room (the face normal points at the viewer). x = 0 at the viewer's left end.
Content: wall outline (length x height, layer E-WALL, blue), floor line, ceiling line, openings with width, sill
and head heights (scan-measured when available, plan-only dashed, unexplained scan gaps hatched orange),
DIMENSION entities, title block with scale, source and check status, and a scale bar.
PDF: ezdxf drawing add-on + PyMuPDF backend, page = A3 landscape, layout scale 1:1 paper (no fit-to-page).
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

A3 = (420.0, 297.0)
STD_SCALES = (20, 25, 50, 100, 200)


def _items_for(face_id, open_res):
    out = []
    for it in open_res.get(face_id, []):
        if it["kind"] == "gap":
            src, how = it["scan"], "gap"
        elif it.get("scan"):
            src, how = it["scan"], "scan"
        elif it.get("roomplan"):
            src, how = it["roomplan"], "roomplan"
        else:
            src, how = it["plan"], "plan"
        out.append({"id": it["id"], "kind": it["kind"], "how": how, "t0": src["t0"], "t1": src["t1"],
                    "z0": src.get("z0"), "z1": src.get("z1"), "status": it["status"]})
    return out


def choose_scale(L, H, wanted, avail=(390.0, 205.0)):
    for s in sorted(set([wanted] + [x for x in STD_SCALES if x >= wanted])):
        if (L + 1200) / s <= avail[0] and (H + 1300) / s <= avail[1]:
            return s
    return STD_SCALES[-1]


def make_elevation(path_dxf: Path, f: dict, fr: dict, items: list, ceil_h_mm, meta: dict, scale=50, room_name=""):
    import ezdxf
    from ezdxf.enums import TextEntityAlignment
    plan_L = f["plan_length_mm"]
    L = fr.get("scan_length_mm") if fr.get("length_from_neighbours") and fr.get("scan_length_mm") else plan_L
    L_src = "scan (between neighbouring scanned faces)" if L != plan_L else "plan"
    H = ceil_h_mm or (f.get("plan_height_mm"))
    H_src = "scan ceiling" if ceil_h_mm else "plan"
    if not H:
        H, H_src = 2600.0, "default (no plan/scan height)"
    S = choose_scale(L, H, scale)
    n = np.array(f["n"])
    u = (np.array(f["b"]) - np.array(f["a"])) / (plan_L / 1000)
    right = np.array([-n[1], n[0]])
    mirror = float(u @ right) < 0

    def X(t_m):
        x = t_m * 1000 * (L / plan_L)
        return L - x if mirror else x

    doc = ezdxf.new("R2018", setup=True)
    doc.units = ezdxf.units.MM
    doc.header["$MEASUREMENT"] = 1
    for name, col, lt in (("E-WALL", 5, "CONTINUOUS"), ("E-FLOOR", 7, "CONTINUOUS"), ("E-CEIL", 3, "DASHED"),
                          ("E-OPEN", 1, "CONTINUOUS"), ("E-OPEN-PLAN", 8, "DASHED"), ("E-GAP", 30, "CONTINUOUS"),
                          ("E-DIMS", 7, "CONTINUOUS"), ("E-TEXT", 7, "CONTINUOUS"), ("E-TITLE", 7, "CONTINUOUS"),
                          ("E-VPORT", 7, "CONTINUOUS")):
        doc.layers.add(name, color=col, linetype=lt if lt in doc.linetypes else "CONTINUOUS")
    doc.layers.get("E-VPORT").off()
    msp = doc.modelspace()
    ov = {"dimlfac": 1.0, "dimtxt": 2.2 * S, "dimasz": 2.0 * S, "dimexe": 1.0 * S, "dimexo": 1.0 * S, "dimgap": 0.8 * S, "dimdec": 0,
          "dimtad": 1, "dimclrt": 7}
    th = 2.5 * S
    msp.add_lwpolyline([(0, 0), (L, 0), (L, H), (0, H)], close=True, dxfattribs={"layer": "E-WALL", "lineweight": 50})
    msp.add_line((-300, 0), (L + 300, 0), dxfattribs={"layer": "E-FLOOR", "lineweight": 70})
    msp.add_line((-300, H), (L + 300, H), dxfattribs={"layer": "E-CEIL", "ltscale": S / 10})
    msp.add_text(f"ceiling +{H:.0f}", height=th * 0.8, dxfattribs={"layer": "E-TEXT"}).set_placement(
        (L + 350, H), align=TextEntityAlignment.MIDDLE_LEFT)
    msp.add_text("floor ±0", height=th * 0.8, dxfattribs={"layer": "E-TEXT"}).set_placement(
        (L + 350, 0), align=TextEntityAlignment.MIDDLE_LEFT)
    dims = 0
    d = msp.add_linear_dim(base=(0, -6 * S), p1=(0, 0), p2=(L, 0), dimstyle="EZDXF", override=ov, dxfattribs={"layer": "E-DIMS"})
    d.render()
    dims += 1
    d = msp.add_linear_dim(base=(-8 * S, 0), p1=(0, 0), p2=(0, H), angle=90, dimstyle="EZDXF", override=ov,
                           dxfattribs={"layer": "E-DIMS"})
    d.render()
    dims += 1
    rows = []
    chain = [0.0, L]
    for k, it in enumerate(sorted(items, key=lambda i: X((i["t0"] + i["t1"]) / 2))):
        xa, xb = sorted((X(it["t0"]), X(it["t1"])))
        z0 = it["z0"] * 1000 if it["z0"] is not None else None
        z1 = it["z1"] * 1000 if it["z1"] is not None else None
        lay = {"scan": "E-OPEN", "roomplan": "E-OPEN", "plan": "E-OPEN-PLAN", "gap": "E-GAP"}[it["how"]]
        za = z0 if z0 is not None else 0.0
        zb = z1 if z1 is not None else min(H, za + 2100)
        msp.add_lwpolyline([(xa, za), (xb, za), (xb, zb), (xa, zb)], close=True, dxfattribs={"layer": lay, "lineweight": 35})
        if it["how"] == "gap":
            hatch = msp.add_hatch(color=30, dxfattribs={"layer": "E-GAP"})
            hatch.set_pattern_fill("ANSI31", scale=S / 2)
            hatch.paths.add_polyline_path([(xa, za), (xb, za), (xb, zb), (xa, zb)], is_closed=True)
        elif it["kind"] == "door":
            msp.add_lwpolyline([(xa, za), ((xa + xb) / 2, zb), (xb, za)], dxfattribs={"layer": lay, "linetype": "DASHED", "ltscale": S / 20})
        # width above the opening, sill + head on its right side
        d = msp.add_linear_dim(base=(0, zb + 3 * S), p1=(xa, zb), p2=(xb, zb), dimstyle="EZDXF", override=ov,
                               dxfattribs={"layer": "E-DIMS"})
        d.render()
        dims += 1
        if z0 is not None and z0 > 5:
            d = msp.add_linear_dim(base=(xb + 3 * S, 0), p1=(xb, 0), p2=(xb, z0), angle=90, dimstyle="EZDXF", override=ov,
                                   dxfattribs={"layer": "E-DIMS"})
            d.render()
            dims += 1
        if z1 is not None:
            d = msp.add_linear_dim(base=(xb + 7 * S, 0), p1=(xb, 0), p2=(xb, z1), angle=90, dimstyle="EZDXF", override=ov,
                                   dxfattribs={"layer": "E-DIMS"})
            d.render()
            dims += 1
        chain += [xa, xb]
        lab = it["id"].split(".")[-1]
        txt = (f"{lab} {it['kind']} ({it['how']})\\Pw {xb - xa:.0f}\\P"
               f"sill {'?' if z0 is None else f'{z0:.0f}'}\\Phead {'?' if z1 is None else f'{z1:.0f}'}")
        mt = msp.add_mtext(txt, dxfattribs={"layer": "E-TEXT", "char_height": min(th * 0.7, max(0.12 * (xb - xa), 60)),
                                            "width": max(xb - xa - 40, 200)})
        mt.set_location(((xa + xb) / 2, (za + zb) / 2), attachment_point=5)
        rows.append({"id": it["id"], "kind": it["kind"], "source": it["how"], "x0_mm": round(xa, 1), "x1_mm": round(xb, 1),
                     "width_mm": round(xb - xa, 1), "sill_mm": round(z0, 1) if z0 is not None else None,
                     "head_mm": round(z1, 1) if z1 is not None else None, "status": it["status"]})
    # chain of opening positions along the bottom
    ch = sorted(set(round(c, 1) for c in chain))
    for a_, b_ in zip(ch, ch[1:]):
        if b_ - a_ > 50 and len(ch) > 2:
            d = msp.add_linear_dim(base=(0, -3 * S), p1=(a_, 0), p2=(b_, 0), dimstyle="EZDXF", override=ov,
                                   dxfattribs={"layer": "E-DIMS"})
            d.render()
            dims += 1
    # ---- paperspace A3 at 1:S
    lay = doc.layouts.new(f"A3 1-{S}")
    lay.page_setup(size=A3, margins=(0, 0, 0, 0), units="mm", scale=(1, 1))
    lay.add_lwpolyline([(10, 10), (410, 10), (410, 287), (10, 287)], close=True, dxfattribs={"layer": "E-TITLE", "lineweight": 50})
    lay.add_line((10, 52), (410, 52), dxfattribs={"layer": "E-TITLE"})
    vw, vh = 390.0, 228.0
    cx_m = L / 2 + 2 * S
    cy_m = H / 2 + 0.5 * S
    vp = lay.add_viewport(center=(210, 52 + 3 + vh / 2), size=(vw, vh), view_center_point=(cx_m, cy_m), view_height=vh * S,
                          dxfattribs={"layer": "E-VPORT"})
    vp.dxf.status = 2
    stat = fr.get("status")
    off = fr.get("offset_mm")
    lines = [
        (f"ELEVATION {f['id']}  -  {meta.get('project') or ''} / {meta.get('level')} / {room_name}", 5.0),
        (f"Viewed from the room. Scale 1:{S} on A3 (print at 100 %). Dimensions in mm.", 3.0),
        (f"Wall length {L:.0f} mm ({L_src}); plan {plan_L:.0f} mm. Height floor-ceiling {H:.0f} mm ({H_src}).", 3.0),
        (f"Scan check: {stat}" + (f", face offset {off:+.1f} mm (tol ±{meta.get('tol', 20):g})" if off is not None else "")
         + f". Plan: {Path(meta.get('plan', '')).name}  Scan: {meta.get('scan', '')}", 3.0),
        (f"Red = measured in scan, grey dashed = plan only (not seen), orange hatched = unexplained gap. "
         f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} by kira3d scan-verify.", 2.5),
    ]
    y = 46
    for txt, hgt in lines:
        lay.add_text(txt, height=hgt, dxfattribs={"layer": "E-TITLE"}).set_placement((14, y))
        y -= hgt + 3.2
    # scale bar: 5 segments of 1 m
    seg = 1000.0 / S
    x0, y0 = 300.0, 20.0
    for i in range(5):
        pts = [(x0 + i * seg, y0), (x0 + (i + 1) * seg, y0), (x0 + (i + 1) * seg, y0 + 2.5), (x0 + i * seg, y0 + 2.5)]
        if i % 2 == 0:
            lay.add_solid([pts[0], pts[1], pts[3], pts[2]], dxfattribs={"layer": "E-TITLE", "color": 7})
        lay.add_lwpolyline(pts, close=True, dxfattribs={"layer": "E-TITLE"})
    lay.add_text(f"0      1      2      3      4      5 m   (1:{S})", height=2.5, dxfattribs={"layer": "E-TITLE"}).set_placement((x0, y0 + 4))
    doc.saveas(path_dxf)
    aud = ezdxf.readfile(path_dxf).audit()
    return {"face": f["id"], "dxf": str(path_dxf), "layout": f"A3 1-{S}", "scale": S, "length_mm": round(L, 1),
            "length_source": L_src, "height_mm": round(H, 1), "height_source": H_src, "mirrored": mirror,
            "openings": rows, "dimensions": dims, "audit_errors": len(aud.errors), "audit_fixes": len(aud.fixes)}


def render_pdf(path_dxf: Path, path_pdf: Path, layout_name: str):
    import ezdxf
    from ezdxf.addons.drawing import Frontend, RenderContext, config, layout, pymupdf
    doc = ezdxf.readfile(path_dxf)
    psp = doc.paperspace(layout_name)
    ctx = RenderContext(doc)
    ctx.set_current_layout(psp)
    cfg = config.Configuration(background_policy=config.BackgroundPolicy.WHITE, color_policy=config.ColorPolicy.COLOR,
                               lineweight_policy=config.LineweightPolicy.ABSOLUTE, lineweight_scaling=1.0, min_lineweight=0.13,
                               hatch_policy=config.HatchPolicy.NORMAL)
    be = pymupdf.PyMuPdfBackend()
    Frontend(ctx, be, config=cfg).draw_layout(psp, finalize=True)
    page = layout.Page(A3[0], A3[1], layout.Units.mm, margins=layout.Margins.all(0))
    data = be.get_pdf_bytes(page, settings=layout.Settings(scale=1, fit_page=False))
    Path(path_pdf).write_bytes(data)
    return str(path_pdf)


def measure_pdf_scale(path_pdf: Path, length_mm: float, height_mm: float, nominal: int):
    """Scale measured from the PDF's own vector paths: the blue E-WALL rectangle vs model size."""
    import pymupdf as fitz
    PT = 25.4 / 72
    doc = fitz.open(str(path_pdf))
    page = doc[0]
    best = None
    for dr in page.get_drawings():
        c = dr.get("color")
        if c and c[2] > 0.9 and c[0] < 0.1 and c[1] < 0.1:
            r = dr["rect"]
            if best is None or r.width * r.height > best.width * best.height:
                best = r
    vector = len(page.get_drawings()) > 10 and not page.get_images()
    if best is None:
        return {"ok": False, "why": "blue wall outline not found", "vector": vector}
    w, h = best.width * PT, best.height * PT
    sx, sy = length_mm / w, height_mm / h
    return {"ok": True, "vector": bool(vector), "page_mm": [round(page.rect.width * PT, 2), round(page.rect.height * PT, 2)],
            "wall_paper_mm": [round(w, 3), round(h, 3)], "scale_x": round(sx, 3), "scale_y": round(sy, 3),
            "dev_x_pct": round((sx / nominal - 1) * 100, 3), "dev_y_pct": round((sy / nominal - 1) * 100, 3),
            "within_0_5pct": bool(abs(sx / nominal - 1) <= 0.005 and abs(sy / nominal - 1) <= 0.005)}


def _render_job(dxf, pdf, layout_name):
    render_pdf(Path(dxf), Path(pdf), layout_name)
    return pdf


def make_elevations(out_dir: Path, lv, face_res, open_res, ceil, scale=50, meta=None, min_len_mm=1000.0):
    import pymupdf as fitz
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = meta or {}
    rooms = {r["id"]: r["name"] for r in lv["rooms"]}
    faces = {f["id"]: f for f in lv["faces"]}
    res = []
    jobs = []
    k = 0
    for fr in face_res:
        f = faces[fr["id"]]
        if fr["plan_length_mm"] < min_len_mm:
            continue
        if f["kind"] == "solid" and fr["status"] not in ("PASS", "FAIL"):
            continue
        k += 1
        fd = dict(fr)
        fd["plan_height_mm"] = (f.get("height") or lv.get("default_height") or 2.6) * 1000
        items = _items_for(fr["id"], open_res)
        if not items:  # faces too short / no data for detection: draw plan openings
            for o in lv["openings"]:
                if o["face"] == fr["id"]:
                    items.append({"id": o["id"], "kind": o["kind"], "how": "plan", "t0": o["t0"], "t1": o["t1"],
                                  "z0": o["z0"], "z1": o["z1"], "status": "PLAN_ONLY (no scan data)"})
        name = f"E{k:02d}_{fr['id'].replace('.', '_')}"
        e = make_elevation(out_dir / f"{name}.dxf", fd, fr, items, fr.get("scan_height_mm"), meta, scale=scale,
                           room_name=rooms.get(f.get("room"), f.get("room") or ""))
        e["pdf"] = str(out_dir / f"{name}.pdf")
        res.append(e)
        jobs.append((e["dxf"], e["pdf"], e["layout"]))
    # PDF rendering is the slow part: use the CPU cores
    import multiprocessing as mp
    if len(jobs) > 1:
        with mp.get_context("fork").Pool(min(4, os.cpu_count() or 1)) as pool:
            pool.starmap(_render_job, jobs)
    else:
        for j in jobs:
            _render_job(*j)
    merged = fitz.open()
    for e in res:
        e["pdf_scale"] = measure_pdf_scale(Path(e["pdf"]), e["length_mm"], e["height_mm"], e["scale"])
        merged.insert_pdf(fitz.open(e["pdf"]))
    if res:
        merged.save(str(out_dir / "elevations.pdf"))
    (out_dir / "elevations.json").write_text(json.dumps(res, indent=1))
    return {"count": len(res), "dir": str(out_dir), "combined_pdf": str(out_dir / "elevations.pdf") if res else None,
            "audit_errors_total": sum(e["audit_errors"] for e in res),
            "pdf_scale_max_dev_pct": max((max(abs(e["pdf_scale"].get("dev_x_pct", 99)), abs(e["pdf_scale"].get("dev_y_pct", 99)))
                                          for e in res), default=None),
            "items": [{"face": e["face"], "pdf": e["pdf"], "dxf": e["dxf"], "scale": e["scale"]} for e in res]}
