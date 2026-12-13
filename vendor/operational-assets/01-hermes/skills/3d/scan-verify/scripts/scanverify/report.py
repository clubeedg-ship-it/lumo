"""Report outputs: overlay PNG (Pillow) and report.md."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

COL = {"PASS": (20, 150, 60), "FAIL": (220, 30, 30), "NO_DATA": (150, 150, 150), "LOW_COVERAGE": (230, 150, 0)}


def _font(sz):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf"):
        if Path(p).exists():
            return ImageFont.truetype(p, sz)
    return ImageFont.load_default()


def overlay_png(path, lv, face_res, P2, Z, slice_h, band, title="", px_per_m=None, max_px=2400):
    x0, y0, x1, y1 = lv["bbox"]
    m = 1.0
    x0, y0, x1, y1 = x0 - m, y0 - m, x1 + m, y1 + m
    s = px_per_m or min(max_px / (x1 - x0), max_px / (y1 - y0), 200)
    W, H = int((x1 - x0) * s) + 1, int((y1 - y0) * s) + 90
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)

    def X(p):
        return ((p[0] - x0) * s, (y1 - p[1]) * s + 60)

    sel = np.abs(Z - slice_h) <= band
    pts = P2[sel]
    if len(pts) > 200000:
        pts = pts[np.random.default_rng(0).choice(len(pts), 200000, replace=False)]
    for p in pts:
        a = X(p)
        d.rectangle([a[0] - 1, a[1] - 1, a[0] + 1, a[1] + 1], fill=(60, 110, 230))
    f_small = _font(max(11, min(18, int(s * 0.12))))
    for fr in face_res:
        a, b = X(fr["a"]), X(fr["b"])
        col = COL.get(fr["status"], (0, 0, 0))
        wdt = 3 if fr["status"] in ("PASS", "FAIL") else 1
        d.line([a, b], fill=col, width=wdt)
        if fr["status"] in ("PASS", "FAIL") and fr["plan_length_mm"] >= 500:
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            nx, ny = fr["n"][0], -fr["n"][1]
            short = fr["id"].split(".", 1)[-1]
            lab = f"{short if short.startswith('F') and short[1:].isdigit() else fr['id']} {fr['offset_mm'] / 10:+.1f}"
            d.text((mx + nx * 14 - 20, my + ny * 14 - 6), lab, fill=col, font=f_small)
    f_big = _font(18)
    d.text((10, 8), f"scan-verify overlay {title}: plan faces (green PASS / red FAIL / grey no data) + scan slice "
                    f"{slice_h:.2f}±{band:.2f} m (blue). Labels: face offset in cm, + = wall further out.", fill="black", font=f_big)
    # scale bar 1 m
    bx, by = 20, H - 25
    d.rectangle([bx, by, bx + s, by + 6], fill="black")
    d.text((bx + s + 6, by - 6), "1 m", fill="black", font=f_big)
    img.save(path)
    return str(path)


def write_md(path, r):
    L = []
    L.append(f"# Scan check: {r.get('project') or ''} / level {r['level']}" + (f" / room {r['room']}" if r.get("room") else ""))
    L.append("")
    L.append(f"**Result: {r['status']}** (tolerance ±{r['tolerance_mm']:g} mm). Plan `{r['plan']['path']}`, scan `{r['scan']['path']}`.")
    s = r["summary"]
    L.append(f"Faces checked {s['faces_checked']}/{s['faces_total']}, pass {s['faces_pass']}, fail {len(s['faces_fail'])}"
             f" {s['faces_fail'] or ''}; no data {len(s['faces_no_data'])}. Worst face: "
             f"{s['worst_face']['id'] + ' ' + format(s['worst_face']['offset_mm'], '+.1f') + ' mm' if s['worst_face'] else '-'}.")
    for w in s.get("walls_fail") or []:
        L.append(f"- Wall FAIL {w['wall']}: " + ", ".join(f"{f['id']} {f['offset_mm']:+.1f} mm" for f in w["faces"]))
    sc = r["scale"]
    L.append(f"Scale: {sc['assumed']}; applied {sc['applied_scale']}; plan-fit scale {sc['plan_fit_scale']} "
             f"({'consistent' if sc['true_scale'] else 'NOT consistent'} with true scale).")
    rg = r["registration"]
    L.append(f"Registration: theta {rg['theta_deg']}°, t {rg['t_m']} m, inliers(3 cm) {rg['stats']['inlier_frac_3cm']}, "
             f"rms {rg['stats']['rms_inliers_mm']} mm, ambiguity {rg['ambiguity']}.")
    if r["warnings"]:
        L.append("")
        L.append("Warnings:")
        for w in r["warnings"]:
            L.append(f"- {w}")
    L.append("")
    L.append("## Walls (faces)")
    L.append("Offset = scan minus plan, perpendicular to the face, + = real wall further out (room larger).")
    L.append("")
    L.append("| face | kind | room | plan L mm | scan L mm | offset mm | rot mm | plumb mm/m | coverage | status |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for f in r["faces"]:
        if f["status"] == "NO_DATA" and f["plan_length_mm"] < 300:
            continue
        L.append(f"| {f['id']} | {f['kind']} | {f.get('room') or ''} | {f['plan_length_mm']:.0f} | {f.get('scan_length_mm', '')} | "
                 f"{f.get('offset_mm', '')} | {f.get('rotation_mm_over_length', '')} | {f.get('plumb_mm_per_m', '')} | "
                 f"{f.get('coverage', 0):.0%} | **{f['status']}** |")
    L.append("")
    L.append("## Labelled dimensions")
    L.append("| dim | label | plan mm | scan mm | dev mm | source | status |")
    L.append("|---|---|---|---|---|---|---|")
    for d in r["dims"]:
        L.append(f"| {d['id']} | {d['label']} | {d['plan_mm']:.0f} | {d.get('scan_mm', '')} | {d.get('dev_mm', '')} | {d['source']} | "
                 f"{d['status']}{' (' + d['why'] + ')' if d.get('why') else ''} |")
    if r["controls"]:
        L.append("")
        L.append("## Laser controls")
        for c in r["controls"]:
            L.append(f"- `{c['label']}` = {c['value_mm']} mm -> {c.get('applied_to') or 'not matched'}"
                     + (f", laser − scan {c['laser_minus_scan_mm']:+.1f} mm" if c.get("laser_minus_scan_mm") is not None else ""))
    L.append("")
    L.append("## Ceiling heights")
    for c in r["ceilings"]:
        if c.get("zones"):
            for z in c["zones"]:
                L.append(f"- {c['room']} ({c['name']}) at {z['at']}: label {z['label_h_m']} m, scan {z['scan_h_m']} m ({z['dev_mm']:+.0f} mm)")
        elif "scan_h_m" in c:
            L.append(f"- {c['room']} ({c['name']}): scan {c['scan_h_m']} m" + (f", plan {c['plan_heights'][0]} m ({c['dev_mm']:+.0f} mm)"
                                                                                   if c.get("dev_mm") is not None else ", no plan height"))
        else:
            L.append(f"- {c['room']} ({c['name']}): no ceiling data")
    L.append("")
    L.append("## Openings")
    for fid, items in r["openings"].items():
        for it in items:
            src = it.get("scan") or it.get("roomplan")
            txt = f"- {fid} {it['id']} {it['kind']}: {it['status']}"
            if src:
                txt += f", scan t {src['t0']:.3f}–{src['t1']:.3f} m, sill {src['z0']:.3f} m, head {src['z1']:.3f} m"
            if it.get("note"):
                txt += f" ({it['note']})"
            L.append(txt)
    L.append("")
    L.append("## Proposed corrections (need approval)")
    if not r["proposed_corrections"]:
        L.append("None.")
    for p in r["proposed_corrections"]:
        L.append(f"- {p['face']}: shift {p['shift_mm']:+.1f} mm. {p['reason']}")
    L.append("")
    L.append("Files: `report.json`, `overlay.png`, `corrections.json`, `elevations/`.")
    Path(path).write_text("\n".join(L) + "\n")
