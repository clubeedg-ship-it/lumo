"""scan-check pipeline: plan + scan -> report.json/report.md/overlay.png/corrections.json/elevations."""
from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

import numpy as np

from . import analyze as A
from .planmodel import load_plan
from .scanio import ScanError, estimate_normals, load_scan, read_controls, sample_points


class CheckError(Exception):
    """Invalid input for the check (exit 2)."""


# ------------------------------------------------------------------ controls / scale refs
def parse_ref(s: str):
    """'label=value_mm' -> {'label', 'value_mm'}."""
    if "=" not in s:
        raise CheckError(f"scale/control ref {s!r}: expected label=value_mm")
    lab, v = s.rsplit("=", 1)
    return {"label": lab.strip(), "value_mm": float(v.replace(",", ".")), "note": "cli"}


def load_refs(items):
    out = []
    for it in items or []:
        p = Path(it)
        if p.exists() and p.suffix.lower() == ".csv":
            out += read_controls(p.read_text(encoding="utf-8-sig"))
        else:
            out.append(parse_ref(it))
    return out


def _wall_pair(label, faces_by_id):
    m = re.match(r"^(?:walls?:)?([^|]+)\|([^|]+)$", label)
    if not m:
        return None
    a, b = m.group(1).strip(), m.group(2).strip()
    if a in faces_by_id and b in faces_by_id:
        return faces_by_id[a], faces_by_id[b]
    return None


def wall_distance(fa, fb, models):
    """Scan distance between two (anti)parallel faces, measured along fa's normal at fa's midpoint."""
    ma, mb = models.get(fa["id"]), models.get(fb["id"])
    if ma is None or mb is None:
        return None, None
    na, nb = np.array(fa["n"]), np.array(fb["n"])
    pa = (np.array(fa["a"]) + np.array(fa["b"])) / 2
    pb_mid = (np.array(fb["a"]) + np.array(fb["b"])) / 2
    plan = abs((pb_mid - pa) @ na)
    # point on scan lines nearest the measuring ray
    qa = pa + na * A.face_offset_at(ma, pa)
    ray_hit = pa + na * ((pb_mid - pa) @ na)  # foot point on fb's plan line
    qb = ray_hit + nb * A.face_offset_at(mb, ray_hit)
    return abs((qb - qa) @ na), plan


def shadow_offsets(f, faces, search):
    """Offsets (along f's normal, + into free space) of other same-orientation plan faces overlapping f within search."""
    a = np.array(f["a"])
    n = np.array(f["n"])
    u = (np.array(f["b"]) - a) / f["length"]
    out = []
    for g in faces:
        if g is f or float(np.dot(n, g["n"])) < 0.99:
            continue
        d = float((np.array(g["a"]) - a) @ n)
        if abs(d) < 0.005 or abs(d) > search:
            continue
        tb = sorted([float((np.array(g["a"]) - a) @ u), float((np.array(g["b"]) - a) @ u)])
        if min(f["length"], tb[1]) - max(0.0, tb[0]) > 0.05:
            out.append(d)
    return out


# ------------------------------------------------------------------ main
def run_check(plan_path, scan_path, out_dir, level=None, room=None, tol_mm=20.0, slice_h=1.0, slice_band=0.20,
              search=0.30, up=None, units_scale=None, scale_refs=None, controls=None, elevations=True,
              elev_scale=50, density=700.0, project=None, min_face_len=0.30, log=print):
    t_start = time.time()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    warnings = []
    plan = load_plan(str(plan_path))
    try:
        scan = load_scan(str(scan_path), up=up, units_scale=units_scale, workdir=out / "bundle")
    except ScanError as e:
        raise CheckError(str(e)) from e
    warnings += scan.get("warnings", [])
    man = scan.get("manifest") or {}
    # ---- level / room selection
    lv_names = list(plan["levels"])
    want = level or man.get("level")
    if want is None:
        if len(lv_names) > 1:
            raise CheckError(f"plan has levels {lv_names}; pass --level")
        lvn = lv_names[0]
    else:
        lvn = next((n for n in lv_names if n.lower() == str(want).lower()), None) or \
            next((n for n in lv_names if str(want).lower() in n.lower() or n.lower() in str(want).lower()), None)
        if lvn is None:
            if len(lv_names) == 1:
                lvn = lv_names[0]
                warnings.append(f"level {want!r} not in plan; using the only level {lvn!r}")
            else:
                raise CheckError(f"level {want!r} not found in plan; levels are {lv_names}")
    lv = plan["levels"][lvn]
    want_room = room or man.get("room")
    room_id = None
    if want_room:
        room_id = next((r["id"] for r in lv["rooms"] if want_room.lower() in (r["id"].lower(), str(r["name"]).lower())), None)
        if room_id is None and want_room.lower() not in ("all", "level", "whole", lvn.lower()):
            warnings.append(f"room {want_room!r} not found on level {lvn}; checking the whole level")
    faces_all = lv["faces"]
    reg_faces = [f for f in faces_all if f["length"] >= min_face_len and (room_id is None or f.get("room") == room_id)]
    if len(reg_faces) < 3:
        raise CheckError("fewer than 3 plan faces to register against")
    log(f"plan: {plan['source']['type']} level {lvn}: {len(faces_all)} faces, {len(lv['dims'])} dims, {len(lv['rooms'])} rooms")
    # ---- points
    V, F = scan["V"], scan["F"]
    ext = V.max(0) - V.min(0)
    if units_scale is None and ext.max() > 200:
        k = 0.001 if ext.max() > 2000 else 0.01
        warnings.append(f"scan extent {ext.max():.0f} units: assuming {'mm' if k == 0.001 else 'cm'}; pass --units-scale to override")
        V = V * k
    P, Nrm, signed = sample_points(V, F, scan.get("N"), density=density)
    if Nrm is None:
        Nrm = estimate_normals(P)
        signed = False
        warnings.append("point cloud without normals: unsigned PCA normals (thin partitions may be ambiguous)")
    log(f"scan: {scan['meta'].get('format')} {scan['meta'].get('vertices')} verts, {len(P)} samples, up={scan['up_used']} ({scan['up_reason']})")
    # ---- level the scan
    R, zf, linfo = A.level(P, Nrm, signed)
    Pl = P @ R.T
    Pl[:, 2] -= zf
    Nl = Nrm @ R.T
    if signed and (Nl[:, 2] > 0.9).sum() < (Nl[:, 2] < -0.9).sum() * 0.2:
        warnings.append("few upward floor normals: mesh winding may be inverted")
    refs = load_refs(scale_refs)
    ctrl = list(scan.get("controls") or []) + load_refs(controls)
    faces_by_id = {f["id"]: f for f in faces_all}

    def slice_pts(Pl, Nl):
        wall = np.abs(Nl[:, 2]) < 0.3
        m = wall & (np.abs(Pl[:, 2] - slice_h) <= slice_band)
        n2 = Nl[m][:, :2]
        nn = np.linalg.norm(n2, axis=1)
        return Pl[m][:, :2], n2 / nn[:, None], m

    # ---- scale prior
    s0 = 1.0
    if refs:
        # unknown scale (photogrammetry): first guess from footprint extents, each measured in its own
        # dominant-wall frame (an axis-aligned box of a rotated scan would inflate the scan's size)
        p2, n2_, _ = slice_pts(Pl, Nl)
        fa = np.array([f["a"] for f in reg_faces] + [f["b"] for f in reg_faces])
        Af, Uf, Nf_, Lf = A.face_arrays(reg_faces)
        thp = A._dominant_angle(np.arctan2(Nf_[:, 1], Nf_[:, 0]), Lf)
        ths = A._dominant_angle(np.arctan2(n2_[:, 1], n2_[:, 0]), np.ones(len(n2_)))
        fr_ = fa @ A.rot2(-thp).T
        sr_ = p2 @ A.rot2(-ths).T
        ep = fr_.max(0) - fr_.min(0)
        es = np.percentile(sr_, 99.5, 0) - np.percentile(sr_, 0.5, 0)
        s0 = float(np.linalg.norm(ep) / np.linalg.norm(es)) if np.linalg.norm(es) > 0 else 1.0
    scale_info = {"assumed": "metric (LiDAR / RoomPlan / metric export)" if not refs else "unknown: solved from --scale-ref",
                  "prior": round(s0, 5)}
    applied = 1.0
    for rnd in range(3 if refs else 1):
        p2, n2, _ = slice_pts(Pl, Nl)
        if len(p2) < 200:
            raise CheckError(f"only {len(p2)} wall samples in the slice at {slice_h} m ± {slice_band}: wrong up axis or units?")
        reg = A.register(p2, n2, reg_faces, signed=signed, s0=s0, estimate_scale=bool(refs))
        if refs and rnd == 0:
            # the size prior can be a few % off (partial scans): keep the best of a small sweep
            for f_ in (0.94, 1.06, 0.88, 1.12):
                if reg["stats"]["inlier_frac_3cm"] >= 0.6:
                    break
                r2 = A.register(p2, n2, reg_faces, signed=signed, s0=s0 * f_, estimate_scale=True)
                if r2["stats"]["inlier_frac_3cm"] > reg["stats"]["inlier_frac_3cm"]:
                    reg = r2
            scale_info["prior_sweep_best_inliers"] = reg["stats"]["inlier_frac_3cm"]
        if not refs:
            break
        # fit faces in the current (similarity) frame, then solve scale from refs
        th, t, s = reg["theta"], np.array(reg["t"]), reg["s"]
        Q = s * Pl[:, :2] @ A.rot2(th).T + t
        Nq = (Nl[:, :2] * (-1 if reg["normals_flipped"] else 1)) @ A.rot2(th).T
        Zq = Pl[:, 2] * s
        models = {}
        for f in faces_all:
            fr, mdl = A.fit_face(f, Q, Nq, Zq, signed, search=search, h_band=(slice_h - slice_band, slice_h + slice_band),
                                 exclude_r=shadow_offsets(f, faces_all, search))
            if mdl is not None:
                models[f["id"]] = mdl
        ks, used = [], []
        for r_ in refs:
            pr = _wall_pair(r_["label"], faces_by_id)
            if pr:
                dist, planv = wall_distance(pr[0], pr[1], models)
                if dist:
                    ks.append(r_["value_mm"] / 1000 / dist)
                    used.append({"ref": r_["label"], "value_mm": r_["value_mm"], "scan_mm_at_current_scale": round(dist * 1000, 2)})
                continue
            m = re.match(r"^pair:([^;]+);([^;=]+)$", r_["label"])
            if m:
                p1 = np.array([float(v) for v in m.group(1).split(",")])
                pq = np.array([float(v) for v in m.group(2).split(",")])
                d_raw = np.linalg.norm(pq - p1) * (units_scale or 1.0)
                ks.append(r_["value_mm"] / 1000 / (d_raw * applied * s))
                used.append({"ref": r_["label"], "value_mm": r_["value_mm"], "scan_raw": round(float(d_raw), 5)})
                continue
            m = re.match(r"^(?:height|ceiling)(?::(.+))?$", r_["label"])
            if m:
                down = Nl[:, 2] < -0.9
                if down.sum() > 50:
                    hz = float(np.median(Zq[down]))
                    ks.append(r_["value_mm"] / 1000 / hz)
                    used.append({"ref": r_["label"], "value_mm": r_["value_mm"], "scan_mm_at_current_scale": round(hz * 1000, 2)})
        if not ks:
            raise CheckError("--scale-ref given but none of the references could be measured in the scan "
                             "(use FACE_A|FACE_B=mm with face ids from a first run, pair:x,y,z;x,y,z=mm, or height=mm)")
        kk = float(np.median(ks)) * s
        applied *= kk
        Pl = Pl * kk
        s0 = 1.0
        scale_info.update({"refs_used": used, "per_ref_factor": [round(v * s, 6) for v in ks],
                           "spread_pct": round((max(ks) - min(ks)) / np.median(ks) * 100, 4) if len(ks) > 1 else 0.0})
        if abs(kk - 1) < 2e-5:
            refs_done = True  # noqa: F841
            break
    if refs:
        p2, n2, _ = slice_pts(Pl, Nl)
        reg = A.register(p2, n2, reg_faces, signed=signed, s0=1.0, estimate_scale=False)
    scale_info["applied_scale"] = round(applied, 6)
    # similarity fit after rigid registration: does the scan's size agree with the plan?
    p2, n2, _ = slice_pts(Pl, Nl)
    regs = A.register(p2, n2 * (-1 if reg["normals_flipped"] else 1), reg_faces, signed=signed,
                      init=(reg["theta"], reg["t"]), estimate_scale=True, flip=False)
    scale_info["plan_fit_scale"] = round(regs["s"], 5)
    scale_info["true_scale"] = bool(abs(regs["s"] - 1) <= 0.01)
    if not scale_info["true_scale"]:
        warnings.append(f"scan size differs from plan by {(regs['s'] - 1) * 100:+.2f} % overall: unscaled scan (photogrammetry) "
                        f"or a uniformly wrong plan scale. Supply --scale-ref / laser controls before trusting deviations.")
    if reg["normals_flipped"]:
        Nl = -Nl
        warnings.append("scan normals were inverted (mesh winding); flipped")
    th, t = reg["theta"], np.array(reg["t"])
    Rot = A.rot2(th)
    P2 = Pl[:, :2] @ Rot.T + t
    N2raw = Nl[:, :2] @ Rot.T
    nn = np.linalg.norm(N2raw, axis=1)
    N2 = np.where(nn[:, None] > 1e-9, N2raw / np.maximum(nn, 1e-9)[:, None], 0)
    Z = Pl[:, 2]
    log(f"registration: theta={math.degrees(th) % 360:.3f} deg t=({t[0]:.3f},{t[1]:.3f}) inliers={reg['stats']['inlier_frac_3cm']}")
    # ---- faces
    tol = tol_mm / 1000
    face_res, models = [], {}
    for f in faces_all:
        fr, mdl = A.fit_face(f, P2, N2, Z, signed, search=search, h_band=(slice_h - slice_band, slice_h + slice_band),
                             exclude_r=shadow_offsets(f, faces_all, search))
        fr.update({"kind": f["kind"], "room": f.get("room"), "plan_length_mm": round(f["length"] * 1000, 1),
                   "a": f["a"], "b": f["b"], "n": f["n"]})
        if mdl is not None:
            models[f["id"]] = mdl
            if fr["coverage"] < 0.15:
                fr["status"] = "LOW_COVERAGE"
            else:
                fr["status"] = "PASS" if abs(fr["offset_mm"]) <= tol_mm else "FAIL"
        face_res.append(fr)
    # scan length of each face: intersections with neighbouring faces' scan lines (same ring)
    for fr, f in zip(face_res, faces_all):
        if f["id"] not in models:
            continue
        mdl = models[f["id"]]
        ends = []
        for end in ("a", "b"):
            P = np.array(f[end])
            nb = [g for g in A.faces_through(P, faces_all, tol=0.002) if g["id"] != f["id"] and g["id"] in models
                  and abs(np.array(g["n"]) @ np.array(f["n"])) < 0.95]
            q = P + np.array(f["n"]) * A.face_offset_at(mdl, P)
            if nb:
                g = nb[0]
                rows = np.array([f["n"], g["n"]])
                rhs = np.array([A.face_offset_at(mdl, P), A.face_offset_at(models[g["id"]], P)])
                q = P + np.linalg.lstsq(rows, rhs, rcond=None)[0]
            ends.append((q, bool(nb)))
        fr["scan_length_mm"] = round(float(np.linalg.norm(ends[1][0] - ends[0][0])) * 1000, 1)
        fr["length_from_neighbours"] = ends[0][1] and ends[1][1]
    # ---- dims
    dim_res = []
    for d in lv["dims"]:
        val, why, used = A.measure_dim(d, faces_all, models)
        rec = {"id": d["id"], "label": d["label"], "plan_mm": round(d["plan_value"] * 1000, 1), "scaled": d["scaled"],
               "faces": used, "source": "scan"}
        if val is None:
            rec.update({"status": "NOT_MEASURED", "why": why})
        else:
            rec["scan_mm"] = round(val * 1000, 1)
            rec["dev_mm"] = round((val - d["plan_value"]) * 1000, 1)
            rec["status"] = "PASS" if abs(rec["dev_mm"]) <= tol_mm else "FAIL"
            if d["scaled"]:
                rec["status"] = "INFO_" + rec["status"]
        if d.get("target"):
            rec["target_mm"] = round(d["target"] * 1000, 1)
        dim_res.append(rec)
    # ---- controls (laser) override
    ctrl_res = []
    for c in ctrl:
        lab = c["label"]
        rec = {"label": lab, "value_mm": c["value_mm"], "note": c.get("note", ""), "applied_to": None}
        dr = next((x for x in dim_res if x["id"].lower() == lab.lower() or x["label"].lower() == lab.lower()), None)
        if dr is None:
            m = re.match(r"^dim:(.+)$", lab)
            if m:
                try:
                    v = float(m.group(1)) * (1000 if float(m.group(1)) < 100 else 1)
                    cands = [x for x in dim_res if abs(x["plan_mm"] - v) <= 5]
                    dr = cands[0] if len(cands) == 1 else None
                except ValueError:
                    dr = None
        if dr is not None:
            rec["applied_to"] = dr["id"]
            rec["scan_mm"] = dr.get("scan_mm")
            dr["scan_value_before_control_mm"] = dr.get("scan_mm")
            dr["scan_mm"] = c["value_mm"]
            dr["dev_mm"] = round(c["value_mm"] - dr["plan_mm"], 1)
            dr["status"] = ("INFO_" if dr["scaled"] else "") + ("PASS" if abs(dr["dev_mm"]) <= tol_mm else "FAIL")
            dr["source"] = "laser control"
            if rec["scan_mm"] is not None:
                rec["laser_minus_scan_mm"] = round(c["value_mm"] - rec["scan_mm"], 1)
        else:
            pr = _wall_pair(lab, faces_by_id)
            if pr:
                dist, planv = wall_distance(pr[0], pr[1], models)
                rec.update({"applied_to": "wall pair", "plan_mm": round(planv * 1000, 1) if planv else None,
                            "scan_mm": round(dist * 1000, 1) if dist else None,
                            "dev_mm": round(c["value_mm"] - planv * 1000, 1) if planv else None})
                if rec["dev_mm"] is not None:
                    rec["status"] = "PASS" if abs(rec["dev_mm"]) <= tol_mm else "FAIL"
        ctrl_res.append(rec)
    # ---- ceilings
    ceil = A.ceilings(lv["rooms"], P2, Nl[:, 2], Z, faces_all)
    for c in ctrl:
        m = re.match(r"^(?:height|ceiling):(.+)$", c["label"])
        if m:
            key = m.group(1).strip().lower()
            for cr in ceil:
                if key in (cr["room"].lower(), str(cr["name"]).lower()):
                    cr["laser_h_m"] = c["value_mm"] / 1000
                    cr["scan_h_m_before_control"] = cr.get("scan_h_m")
                    cr["scan_h_m"] = c["value_mm"] / 1000
    # ---- openings (gaps on faces + RoomPlan items) matched with plan openings
    plan_open = {}
    for o in lv["openings"]:
        plan_open.setdefault(o["face"], []).append(o)
    rp_open = []
    for o in scan.get("roomplan_openings") or []:
        c = np.array(o["center_zup"]) * applied
        c = c @ R.T
        c[2] -= zf
        xy = Rot @ c[:2] + t
        ax = Rot @ (np.array(o["axis_zup"]) @ R.T)[:2]
        hh = (o["z1"] - o["z0"]) * applied
        o = {**o, "z0": float(c[2] - hh / 2), "z1": float(c[2] + hh / 2)}  # heights in the levelled frame
        rp_open.append({**o, "xy": xy, "dir": ax / max(np.linalg.norm(ax), 1e-9)})
    open_res = {}
    for f, fr in zip(faces_all, face_res):
        if f["id"] not in models or f["length"] < 0.6:
            continue
        hc, nc = A.ceiling_near_face(f, P2, Nl[:, 2], Z, default=None)
        H = hc or f.get("height") or lv.get("default_height", 2.6)
        fr["scan_height_mm"] = round(hc * 1000, 1) if hc else None
        gaps = A.detect_openings(f, models[f["id"]], P2, N2, Z, H, signed)
        a = np.array(f["a"])
        u = (np.array(f["b"]) - a) / f["length"]
        items = []
        for o in plan_open.get(f["id"], []):
            items.append({"id": o["id"], "kind": o["kind"], "plan": {k: o[k] for k in ("t0", "t1", "z0", "z1")}, "scan": None,
                          "roomplan": None})
        for o in rp_open:
            dn = abs((o["xy"] - a) @ np.array(f["n"]))
            tm = (o["xy"] - a) @ u
            if dn < 0.25 and -0.1 < tm < f["length"] + 0.1 and abs(o["dir"] @ u) > 0.9:
                rec = {"t0": round(tm - o["width"] / 2, 4), "t1": round(tm + o["width"] / 2, 4), "z0": round(o["z0"], 4),
                       "z1": round(o["z1"], 4), "kind": o["kind"]}
                hit = next((it for it in items if it["plan"] and min(it["plan"]["t1"], rec["t1"]) - max(it["plan"]["t0"], rec["t0"])
                            > 0.5 * min(it["plan"]["t1"] - it["plan"]["t0"], rec["t1"] - rec["t0"])), None)
                if hit:
                    hit["roomplan"] = rec
                else:
                    items.append({"id": f"{f['id']}.rp{len(items) + 1}", "kind": o["kind"], "plan": None, "scan": None, "roomplan": rec})
        for gp in gaps:
            hit = None
            for it in items:
                ref = it["plan"] or it["roomplan"]
                if ref and min(ref["t1"], gp["t1"]) - max(ref["t0"], gp["t0"]) > 0.5 * min(ref["t1"] - ref["t0"], gp["t1"] - gp["t0"]):
                    hit = it
                    break
            if hit:
                hit["scan"] = gp
            else:
                items.append({"id": f"{f['id']}.gap{len(items) + 1}", "kind": "gap", "plan": None, "scan": gp, "roomplan": None,
                              "note": "unplanned opening OR unscanned patch: check photos / rescan"})
        for it in items:
            src = it["scan"] or it["roomplan"]
            if it["plan"] and src:
                it["status"] = "MATCHED"
                it["dev_mm"] = {k: (round((src[k] - it["plan"][k]) * 1000, 1) if it["plan"][k] is not None else None)
                                for k in ("t0", "t1", "z0", "z1")}
            elif it["plan"]:
                it["status"] = "PLAN_ONLY (not seen in scan)"
            else:
                it["status"] = "SCAN_ONLY"
        if items:
            open_res[f["id"]] = items
    # ---- corrections proposal
    props = []
    for fr in face_res:
        if fr["status"] == "FAIL":
            props.append({"face": fr["id"], "shift_mm": fr["offset_mm"], "direction": "outward (+) / inward (-) along the face",
                          "reason": f"scan face is {fr['offset_mm']:+.1f} mm from the plan (tol ±{tol_mm:g}); coverage {fr['coverage']:.0%}, "
                                    f"rotation {fr['rotation_mm_over_length']:+.1f} mm over length, noise sd {fr['noise_sd_mm']} mm",
                          "approved": False})
    checked = [fr for fr in face_res if fr["status"] in ("PASS", "FAIL")]
    fails = [fr for fr in checked if fr["status"] == "FAIL"]
    # group failing faces that are the two sides of one physical wall (anti-parallel, < 0.6 m apart, overlapping)
    walls_fail, used_ = [], set()
    for fr in fails:
        if fr["id"] in used_:
            continue
        grp = [fr]
        used_.add(fr["id"])
        a1, n1 = np.array(fr["a"]), np.array(fr["n"])
        u1 = (np.array(fr["b"]) - a1) / max(np.linalg.norm(np.array(fr["b"]) - a1), 1e-9)
        for g in fails:
            if g["id"] in used_ or float(np.dot(n1, g["n"])) > -0.99:
                continue
            dist = abs(float((np.array(g["a"]) - a1) @ n1))
            ta = sorted([0.0, float((np.array(fr["b"]) - a1) @ u1)])
            tb = sorted([float((np.array(g["a"]) - a1) @ u1), float((np.array(g["b"]) - a1) @ u1)])
            ov = min(ta[1], tb[1]) - max(ta[0], tb[0])
            if dist < 0.6 and ov > 0.5 * min(ta[1] - ta[0], tb[1] - tb[0]):
                grp.append(g)
                used_.add(g["id"])
        sp = next((f["ref"].get("wall") for f in faces_all if f["id"] == fr["id"]), None)
        walls_fail.append({"wall": sp or " + ".join(x["id"] for x in grp),
                           "faces": [{"id": x["id"], "offset_mm": x["offset_mm"]} for x in grp],
                           "moved_mm_along_first_face_normal": round(float(np.mean(
                               [x["offset_mm"] * (1 if np.dot(n1, x["n"]) > 0 else -1) for x in grp])), 1)})
    dim_fails = [d for d in dim_res if d["status"] == "FAIL"]
    worst = max(checked, key=lambda fr: abs(fr["offset_mm"]), default=None)
    status = "FAIL" if (fails or dim_fails) else ("PASS" if checked else "NO_DATA")
    report = {
        "schema": "kira3d/scan-verify-report@1", "status": status, "tolerance_mm": tol_mm,
        "project": project or man.get("project"), "level": lvn, "room": room_id, "plan": plan["source"],
        "scan": {"path": str(scan_path), "meta": scan["meta"], "manifest": man or None, "up_used": scan["up_used"],
                 "up_reason": scan["up_reason"], "samples": int(len(P)), "signed_normals": bool(signed),
                 "roomplan_items": len(scan.get("roomplan") or [])},
        "levelling": linfo, "scale": scale_info,
        "registration": {"theta_deg": round(math.degrees(th) % 360, 4), "t_m": [round(v, 4) for v in t],
                         "stats": reg["stats"], "ambiguity": reg["ambiguity"], "candidates": reg["candidates"],
                         "coarse": reg["coarse"], "note": "plan = R(theta) * scan_levelled_xy + t"},
        "slice": {"height_m": slice_h, "band_m": slice_band, "search_m": search},
        "summary": {"faces_total": len(face_res), "faces_checked": len(checked), "faces_pass": len(checked) - len(fails),
                    "faces_fail": [fr["id"] for fr in fails], "walls_fail": walls_fail,
                    "faces_no_data": [fr["id"] for fr in face_res if fr["status"] in ("NO_DATA", "LOW_COVERAGE")],
                    "dims_fail": [d["id"] for d in dim_fails],
                    "worst_face": {"id": worst["id"], "offset_mm": worst["offset_mm"]} if worst else None},
        "faces": face_res, "dims": dim_res, "controls": ctrl_res, "ceilings": ceil, "openings": open_res,
        "proposed_corrections": props, "warnings": warnings,
        "transform": {"R3": R.tolist(), "z_floor": zf, "scale": applied, "theta": th, "t": t.tolist()},
        "runtime_s": None,
    }
    (out / "corrections.json").write_text(json.dumps({"report": str(out / "report.json"), "plan": str(plan_path),
                                                      "level": lvn, "corrections": props,
                                                      "how": "set approved=true for corrections you accept (or edit shift_mm), then: "
                                                             "kira3d scan-correct --report <report.json> --approve corrections.json"},
                                                     indent=1))
    # ---- outputs
    from .report import overlay_png, write_md
    overlay_png(out / "overlay.png", lv, face_res, P2, Z, slice_h, slice_band, title=f"{report['project'] or ''} {lvn}")
    if elevations:
        from .elevations import make_elevations
        report["elevations"] = make_elevations(out / "elevations", lv, face_res, open_res, ceil, scale=elev_scale,
                                               meta={"project": report["project"], "level": lvn, "plan": str(plan_path),
                                                     "scan": Path(scan_path).name, "tol": tol_mm})
    report["runtime_s"] = round(time.time() - t_start, 1)
    (out / "report.json").write_text(json.dumps(report, indent=1, default=float))
    write_md(out / "report.md", report)
    return report
