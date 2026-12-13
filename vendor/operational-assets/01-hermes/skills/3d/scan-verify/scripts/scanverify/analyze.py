"""Scan analysis: level -> slice -> register (2D rigid / similarity) -> per-face fit -> dims, ceilings, openings.

Conventions
  * plan frame: metres, plan XY, Z up, floor at z = 0 after levelling
  * face normal n points INTO free space; reported offsets are OUTWARD-positive:
      offset_mm > 0  -> the real wall is further out than drawn (room larger)
      offset_mm < 0  -> the real wall is further in (room smaller)
"""
from __future__ import annotations

import math

import numpy as np


# ------------------------------------------------------------------ levelling
def _peaks(vals, w=None, bin_=0.02, min_frac=0.2):
    if len(vals) == 0:
        return []
    if float(vals.max() - vals.min()) < 1e-9:
        return [(float(vals[0]), float(len(vals)))]
    lo, hi = vals.min() - 2 * bin_, vals.max() + 2 * bin_
    nb = max(3, int(math.ceil((hi - lo) / bin_)))
    h, edges = np.histogram(vals, bins=nb, range=(lo, hi), weights=w)
    k = np.array([1, 2, 3, 2, 1], float)
    hs = np.convolve(h, k / k.sum(), mode="same")
    mx = hs.max()
    out = []
    for i in range(1, len(hs) - 1):
        if hs[i] >= hs[i - 1] and hs[i] > hs[i + 1] and hs[i] >= min_frac * mx:
            out.append(((edges[i] + edges[i + 1]) / 2, hs[i]))
    return out


def _rot_a_to_b(a, b):
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    if np.linalg.norm(v) < 1e-12:
        return np.eye(3) if c > 0 else np.diag([1, -1, -1.0])
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx * (1 / (1 + c))


def level(P, N, signed=True):
    """Return (R, z_floor, info): rotate so the floor plane normal is +Z, floor at z = 0 after P@R.T - z."""
    info = {}
    R = np.eye(3)
    upm = (N[:, 2] > 0.9) if signed else (np.abs(N[:, 2]) > 0.9)
    if upm.sum() < max(50, 0.02 * len(P)):
        # parametric input without a floor (e.g. RoomPlan USDZ wall boxes): ARKit/RoomPlan is gravity-aligned,
        # so keep the orientation and put the floor at the lowest geometry
        zf = float(np.percentile(P[:, 2], 0.5))
        return R, zf, {"floor": "no floor surface in scan: gravity-aligned input assumed, floor = lowest geometry",
                       "floor_levels_m": [0.0], "floor_samples": int(upm.sum())}
    for it in range(2):
        Pr = P @ R.T
        Nr = N @ R.T
        if signed:
            up = Nr[:, 2] > 0.9
        else:
            up = np.abs(Nr[:, 2]) > 0.9
        if up.sum() < 50:
            raise ValueError("no floor found (fewer than 50 upward-facing samples)")
        pk = _peaks(Pr[up, 2], bin_=0.02, min_frac=0.15)
        zf = min(pk, key=lambda t: t[0])[0]
        sel = up & (np.abs(Pr[:, 2] - zf) < 0.05)
        Q = Pr[sel]
        c = Q.mean(0)
        _, _, vt = np.linalg.svd(Q - c, full_matrices=False)
        n = vt[2] if vt[2][2] > 0 else -vt[2]
        R = _rot_a_to_b(n, np.array([0, 0, 1.0])) @ R
        info["floor_tilt_deg_pass%d" % it] = round(math.degrees(math.acos(min(1, abs(n[2])))), 4)
    Pr = P @ R.T
    Nr = N @ R.T
    up = (Nr[:, 2] > 0.9) if signed else (np.abs(Nr[:, 2]) > 0.9)
    pk = _peaks(Pr[up, 2], bin_=0.01, min_frac=0.15)
    zf0 = min(pk, key=lambda t: t[0])[0]
    sel = up & (np.abs(Pr[:, 2] - zf0) < 0.03)
    zf = float(np.median(Pr[sel, 2]))
    info["floor_levels_m"] = [round(p[0] - zf, 3) for p in pk]
    info["floor_samples"] = int(sel.sum())
    return R, zf, info


# ------------------------------------------------------------------ geometry helpers
def face_arrays(faces):
    A = np.array([f["a"] for f in faces], float)
    B = np.array([f["b"] for f in faces], float)
    L = np.linalg.norm(B - A, axis=1)
    U = (B - A) / L[:, None]
    Nf = np.array([f["n"] for f in faces], float)
    return A, U, Nf, L


def rot2(th):
    c, s = math.cos(th), math.sin(th)
    return np.array([[c, -s], [s, c]])


def _associate(p, n2, A, U, Nf, L, signed, cutoff, min_cos=0.8):
    """Nearest compatible face for each point -> (idx, residual_along_n, dist) ; idx = -1 if none."""
    N = len(p)
    best_d = np.full(N, np.inf)
    best_i = np.full(N, -1)
    best_r = np.zeros(N)
    for k in range(len(A)):
        d = p - A[k]
        t = d @ U[k]
        r = d @ Nf[k]
        tc = np.clip(t, 0, L[k])
        dist = np.hypot(t - tc, r)
        cs = n2 @ Nf[k]
        ok = (cs > min_cos) if signed else (np.abs(cs) > min_cos)
        dist = np.where(ok, dist, np.inf)
        m = dist < best_d
        best_d[m] = dist[m]
        best_i[m] = k
        best_r[m] = r[m]
    best_i[best_d > cutoff] = -1
    return best_i, best_r, best_d


def _raster(pts, x0, y0, cell, shape):
    ix = ((pts[:, 0] - x0) / cell).astype(int)
    iy = ((pts[:, 1] - y0) / cell).astype(int)
    ok = (ix >= 0) & (iy >= 0) & (ix < shape[0]) & (iy < shape[1])
    g = np.zeros(shape)
    np.add.at(g, (ix[ok], iy[ok]), 1.0)
    return g


def _blur(g):
    k = np.array([1, 2, 1], float) / 4
    for ax in (0, 1):
        g = np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), ax, g)
    return g


def _dominant_angle(angles, weights):
    """Mode of angles modulo 90 degrees (radians in, radians out)."""
    a = np.mod(angles, math.pi / 2)
    nb = 180
    h, _ = np.histogram(a, bins=nb, range=(0, math.pi / 2), weights=weights)
    k = np.exp(-0.5 * (np.arange(-4, 5) / 1.5) ** 2)
    hp = np.r_[h[-4:], h, h[:4]]
    hs = np.convolve(hp, k, mode="same")[4:-4]
    i = int(np.argmax(hs))
    # sub-bin refinement: weighted mean of angles near the mode
    c = (i + 0.5) * (math.pi / 2) / nb
    d = np.mod(a - c + math.pi / 4, math.pi / 2) - math.pi / 4
    m = np.abs(d) < math.radians(2)
    if weights is not None and m.any():
        return c + float(np.average(d[m], weights=weights[m]))
    return c + (float(np.mean(d[m])) if m.any() else 0.0)


# ------------------------------------------------------------------ registration
def icp(p, n2, faces, th0, t0, s0=1.0, signed=True, estimate_scale=False,
        schedule=(0.6, 0.35, 0.2, 0.12, 0.07, 0.045, 0.03), iters=4):
    A, U, Nf, L = face_arrays(faces)
    th, t, s = th0, np.array(t0, float), s0
    stats = {}
    for c in schedule:
        for _ in range(iters):
            R = rot2(th)
            q = s * p @ R.T + t
            nq = n2 @ R.T
            idx, r, dist = _associate(q, nq, A, U, Nf, L, signed, cutoff=max(2 * c, 0.1))
            m = idx >= 0
            if m.sum() < 30:
                break
            nn = Nf[idx[m]]
            rr = r[m]
            u = np.abs(rr) / c
            w = np.where(u < 1, (1 - u ** 2) ** 2, 0.0)
            dR = np.array([[-math.sin(th), -math.cos(th)], [math.cos(th), -math.sin(th)]])
            Jth = np.einsum("ij,ij->i", nn, s * p[m] @ dR.T)
            cols = [Jth, nn[:, 0], nn[:, 1]]
            if estimate_scale:
                cols.append(np.einsum("ij,ij->i", nn, p[m] @ R.T))
            J = np.stack(cols, 1)
            H = J.T @ (J * w[:, None]) + 1e-9 * np.eye(J.shape[1])
            g = J.T @ (w * rr)
            dx = -np.linalg.solve(H, g)
            th += dx[0]
            t = t + dx[1:3]
            if estimate_scale:
                s += dx[3]
            if np.abs(dx).max() < 1e-7:
                break
    R = rot2(th)
    q = s * p @ R.T + t
    idx, r, dist = _associate(q, n2 @ R.T, A, U, Nf, L, signed, cutoff=0.10)
    m = idx >= 0
    inl = m & (np.abs(r) < 0.03)
    stats = {"inlier_frac_3cm": round(float(inl.mean()), 4), "assoc_frac_10cm": round(float(m.mean()), 4),
             "rms_inliers_mm": round(float(np.sqrt(np.mean(r[inl] ** 2)) * 1000), 2) if inl.any() else None,
             "n_points": int(len(p))}
    return th, t, s, stats


def coarse(p, n2, faces, s0=1.0, cell=0.05):
    """Candidate (theta, t) from dominant-angle alignment (4 x 90 deg) + FFT cross-correlation of rasters."""
    A, U, Nf, L = face_arrays(faces)
    ang_s = np.arctan2(n2[:, 1], n2[:, 0])
    ang_p = np.arctan2(Nf[:, 1], Nf[:, 0])
    th_s = _dominant_angle(ang_s, np.ones(len(ang_s)))
    th_p = _dominant_angle(ang_p, L)
    # plan raster
    samp = []
    for k in range(len(A)):
        nn = max(2, int(L[k] / 0.02))
        tt = np.linspace(0, L[k], nn)
        samp.append(A[k] + tt[:, None] * U[k])
    sp = np.vstack(samp)
    cands = []
    for k in range(4):
        th = th_p - th_s + k * math.pi / 2
        q = s0 * p @ rot2(th).T
        x0 = min(sp[:, 0].min(), 0) - 1
        lo = np.minimum(sp.min(0), 0) - 1
        span = (sp.max(0) - sp.min(0)) + (q.max(0) - q.min(0)) + 2
        shape = tuple(int(2 ** math.ceil(math.log2(v / cell + 1))) for v in span)
        gp = _blur(_raster(sp - sp.min(0) + 1, 0, 0, cell, shape))
        qs = q - q.min(0) + 1
        gs = _blur(np.minimum(_raster(qs, 0, 0, cell, shape), 5))
        cc = np.fft.irfft2(np.fft.rfft2(gp) * np.conj(np.fft.rfft2(gs)), s=shape)
        i, j = np.unravel_index(np.argmax(cc), cc.shape)
        sx = i if i < shape[0] // 2 else i - shape[0]
        sy = j if j < shape[1] // 2 else j - shape[1]
        # q_shifted = qs + shift*cell  -> lands on (sp - min + 1)
        t = np.array([sx * cell, sy * cell]) + sp.min(0) - 1 - q.min(0) + 1
        cands.append((float(cc[i, j]), th, t))
        del x0, lo
    cands.sort(key=lambda c: -c[0])
    return cands, {"theta_scan_deg": round(math.degrees(th_s), 3), "theta_plan_deg": round(math.degrees(th_p), 3)}


def register(p, n2, faces, signed=True, s0=1.0, estimate_scale=False, init=None, flip=None, max_pts=12000):
    """Robust 2D registration of slice points to plan faces. Returns dict with theta, t, s, stats, normals_flipped.

    Candidates (4 x 90 deg from the dominant-angle alignment, each with normals as-is and flipped) are screened
    with a short ICP; only the best one gets the full annealed ICP.
    """
    rng = np.random.default_rng(1)
    if len(p) > max_pts:
        idx = rng.choice(len(p), max_pts, replace=False)
        p, n2 = p[idx], n2[idx]
    if init is not None:
        cands = [(0.0, init[0], np.array(init[1]))]
        cinfo = {"init": "given"}
    else:
        cands, cinfo = coarse(p, n2, faces, s0=s0)
    flips = (flip,) if flip is not None else ((False, True) if signed else (False,))
    tried = []
    for score, th, t in cands[:4]:
        for fl in flips:
            nn = -n2 if fl else n2
            if len(cands) == 1 and len(flips) == 1:
                th1, t1, s1, st = th, t, s0, {"inlier_frac_3cm": 1.0}
            else:
                th1, t1, s1, st = icp(p, nn, faces, th, t, s0, signed=signed, estimate_scale=False,
                                      schedule=(0.6, 0.35, 0.2, 0.1), iters=2)
            tried.append({"score": st["inlier_frac_3cm"], "theta": th1, "t": t1, "s": s1, "flip": fl, "coarse_score": score})
    best = max(tried, key=lambda d: d["score"])
    nn = -n2 if best["flip"] else n2
    th, t, s, st = icp(p, nn, faces, best["theta"], best["t"], best["s"], signed=signed, estimate_scale=estimate_scale,
                       schedule=(0.2, 0.1, 0.06, 0.04, 0.03))
    scores = sorted(d["score"] for d in tried)
    second = scores[-2] if len(scores) > 1 else 0
    return {"theta": th, "t": t.tolist(), "s": s, "stats": st, "normals_flipped": best["flip"], "coarse": cinfo,
            "ambiguity": round(float(second / best["score"]), 3) if best["score"] > 0 else None,
            "candidates": [{"theta_deg": round(math.degrees(d["theta"]) % 360, 3), "inliers": d["score"], "flip": d["flip"]}
                           for d in tried]}


# ------------------------------------------------------------------ face fitting
def fit_face(f, P2, N2, Z, signed, search=0.30, h_band=(0.8, 1.2), z_ref=None, min_pts=20, exclude_r=()):
    a = np.array(f["a"])
    n = np.array(f["n"])
    u = np.array([f["b"][0] - a[0], f["b"][1] - a[1]]) / f["length"]
    L = f["length"]
    margin = min(0.15, 0.2 * L)
    b_ = a + u * L
    lo = np.minimum(a, b_) - search - 0.06
    hi = np.maximum(a, b_) + search + 0.06
    idx = np.flatnonzero((P2[:, 0] > lo[0]) & (P2[:, 0] < hi[0]) & (P2[:, 1] > lo[1]) & (P2[:, 1] < hi[1]))
    P2, N2, Z = P2[idx], N2[idx], Z[idx]
    d = P2 - a
    t = d @ u
    r = d @ n  # + into free space
    cs = N2 @ n
    ok_n = (cs > 0.85) if signed else (np.abs(cs) > 0.85)
    base = ok_n & (t > margin) & (t < L - margin) & (np.abs(r) < search)
    band = base & (Z >= h_band[0]) & (Z <= h_band[1])
    out = {"id": f["id"], "n_points": int(band.sum())}
    if band.sum() < min_pts:
        out.update({"status": "NO_DATA", "coverage": 0.0})
        return out, None
    pk = _peaks(r[band], bin_=0.01, min_frac=0.25)
    pk = [p for p in pk if p[1] >= 3]
    # a peak lying on ANOTHER plan face of the same orientation belongs to that face (e.g. the wall behind a column)
    pk = [p for p in pk if all(abs(p[0] - x) > 0.03 for x in exclude_r)]
    if not pk:
        out.update({"status": "NO_DATA", "coverage": 0.0})
        return out, None
    peak = min(pk, key=lambda q: abs(q[0]))[0]
    m = band & (np.abs(r - peak) < 0.03)
    tc = t - L / 2
    for _ in range(3):
        X = np.c_[np.ones(m.sum()), tc[m]]
        coef, *_ = np.linalg.lstsq(X, r[m], rcond=None)
        res = r - (coef[0] + coef[1] * tc)
        sd = max(0.003, float(np.std(res[m])))
        m = band & (np.abs(res) < min(0.025, 2.5 * sd))
        if m.sum() < min_pts:
            break
    if m.sum() < min_pts:
        out.update({"status": "NO_DATA", "coverage": 0.0})
        return out, None
    nb = max(1, int((L - 2 * margin) / 0.05))
    hb, _ = np.histogram(t[m], bins=nb, range=(margin, L - margin))
    cov = float((hb > 0).mean())
    c0, c1 = float(coef[0]), float(coef[1])
    sd = float(np.std(res[m]))
    # plumb: same face window, low and high bands of all wall points
    wall = base & (np.abs(res) < 0.04)
    full = ok_n & (t > -0.05) & (t < L + 0.05) & (np.abs(r) < search) & (np.abs(res) < 0.04)
    plumb = None
    if Z[wall].size:
        zt = np.percentile(Z[wall], 98)
        lo_m = wall & (Z > 0.2) & (Z < 0.6)
        hi_m = wall & (Z > zt - 0.6) & (Z < zt - 0.2)
        if lo_m.sum() > 15 and hi_m.sum() > 15 and zt > 1.2:
            dz = float(np.median(Z[hi_m]) - np.median(Z[lo_m]))
            plumb = (float(np.median(res[hi_m]) - np.median(res[lo_m]))) * -1 * (1.0 / max(dz, 1e-6))  # m per m
    out.update({"status": "OK", "offset_mm": round(-c0 * 1000, 1), "rotation_mm_over_length": round(-c1 * L * 1000, 1),
                "offset_start_mm": round(-(c0 - c1 * L / 2) * 1000, 1), "offset_end_mm": round(-(c0 + c1 * L / 2) * 1000, 1),
                "noise_sd_mm": round(sd * 1000, 1), "coverage": round(cov, 3), "n_inliers": int(m.sum()),
                "plumb_mm_per_m": round(plumb * 1000, 1) if plumb is not None else None})
    model = {"c0": c0, "c1": c1, "a": a, "u": u, "n": n, "L": L, "idx": idx, "wall_mask": wall, "full_mask": full,
             "res": res}
    return out, model


def face_offset_at(model, pt):
    """Signed displacement (along n, + into free space) of the scan line at plan point pt."""
    tc = (np.array(pt) - model["a"]) @ model["u"] - model["L"] / 2
    return model["c0"] + model["c1"] * tc


# ------------------------------------------------------------------ dims
def faces_through(pt, faces, tol=0.003):
    out = []
    for f in faces:
        a = np.array(f["a"])
        u = np.array([f["b"][0] - a[0], f["b"][1] - a[1]]) / f["length"]
        d = np.array(pt) - a
        t = d @ u
        if -tol <= t <= f["length"] + tol and abs(d @ np.array(f["n"])) <= tol:
            out.append(f)
    return out


def measure_dim(dim, faces, models):
    """Scan value of a plan dimension from fitted face lines. Returns (value_m or None, why, faces used)."""
    u = np.array(dim["u"])
    pts = []
    used = []
    for key in ("p1", "p2"):
        P = np.array(dim[key])
        fs = faces_through(P, faces)
        if not fs:
            return None, f"{key} is not on any scanned face", used
        rows, rhs = [], []
        for f in fs:
            n = np.array(f["n"])
            mdl = models.get(f["id"])
            contributes = abs(n @ u) > 0.3 or dim["kind"] == "aligned"
            if mdl is None:
                if contributes and abs(n @ u) > 0.3:
                    return None, f"face {f['id']} at {key} has no scan data", used
                continue
            rows.append(n)
            rhs.append(face_offset_at(mdl, P))
            used.append(f["id"])
        if not rows:
            delta = np.zeros(2)
        elif len(rows) == 1:
            delta = rows[0] * rhs[0]
        else:
            Mx = np.array(rows)
            delta, *_ = np.linalg.lstsq(Mx, np.array(rhs), rcond=None)
        pts.append(P + delta)
    if dim["kind"] == "linear":
        val = abs((pts[1] - pts[0]) @ u)
    else:
        val = float(np.linalg.norm(pts[1] - pts[0]))
    return float(val), "ok", sorted(set(used))


# ------------------------------------------------------------------ ceilings
def ceilings(rooms, P2, Nz, Z, faces):
    from shapely.geometry import Point, Polygon
    from shapely import contains_xy
    out = []
    down = Nz < -0.9
    upm = Nz > 0.9
    for r in rooms:
        poly = Polygon(r["polygon"]).buffer(-0.10)
        if poly.is_empty:
            continue
        inside = contains_xy(poly, P2[:, 0], P2[:, 1])
        c = inside & down
        fl = inside & upm
        rec = {"room": r["id"], "name": r["name"], "plan_heights": r["heights"], "n_ceiling": int(c.sum())}
        if fl.sum() > 30:
            rec["floor_offset_mm"] = round(float(np.median(Z[fl])) * 1000, 1)
        if c.sum() > 30:
            zc = Z[c]
            pk = _peaks(zc, bin_=0.01, min_frac=0.1)
            rec["ceiling_levels_m"] = sorted({round(p[0], 3) for p in pk})
            rec["ceiling_median_m"] = round(float(np.median(zc)), 4)
            fz = rec.get("floor_offset_mm", 0.0) / 1000
            # per height-label zone (nearest label)
            if r.get("labels"):
                labs = np.array([[lab["x"], lab["y"]] for lab in r["labels"]])
                pc = P2[c]
                dd = ((pc[:, None, :] - labs[None]) ** 2).sum(-1)
                near = np.argmin(dd, 1)
                zones = []
                for i, lab in enumerate(r["labels"]):
                    zz = zc[near == i]
                    if len(zz) > 30:
                        v = float(np.median(zz)) - fz
                        zones.append({"label_h_m": lab["h"], "at": [round(lab["x"], 3), round(lab["y"], 3)],
                                      "scan_h_m": round(v, 4), "dev_mm": round((v - lab["h"]) * 1000, 1)})
                rec["zones"] = zones
            else:
                v = float(np.median(zc)) - fz
                rec["scan_h_m"] = round(v, 4)
                if r["heights"]:
                    rec["dev_mm"] = round((v - r["heights"][0]) * 1000, 1)
        out.append(rec)
    return out


def ceiling_near_face(f, P2, Nz, Z, default=None):
    a = np.array(f["a"])
    n = np.array(f["n"])
    u = np.array([f["b"][0] - a[0], f["b"][1] - a[1]]) / f["length"]
    d = P2 - a
    t = d @ u
    r = d @ n
    m = (Nz < -0.9) & (t > 0) & (t < f["length"]) & (r > 0.05) & (r < 0.8)
    if m.sum() > 30:
        return float(np.median(Z[m])), int(m.sum())
    return default, 0


# ------------------------------------------------------------------ openings on a face
def detect_openings(f, model, P2, N2, Z, height, signed, cell=0.10, min_area=0.12):
    """Gaps in the scanned wall surface -> candidate openings with refined jambs, sill and head."""
    a, u, L = model["a"], model["u"], model["L"]
    P2, Z = P2[model["idx"]], Z[model["idx"]]
    t = (P2 - a) @ u
    m = model["full_mask"] & (t >= 0) & (t <= L)
    tt, zz = t[m], Z[m]
    H = height
    nt, nz = max(1, int(round(L / cell))), max(1, int(round(H / cell)))
    g, _, _ = np.histogram2d(tt, zz, bins=(nt, nz), range=((0, L), (0, H)))
    empty = g == 0
    # ignore the outermost columns (corner shadows) and the top row (ceiling junction)
    empty[0, :] = empty[-1, :] = False
    seen = np.zeros_like(empty)
    found = []
    for i in range(nt):
        for j in range(nz):
            if not empty[i, j] or seen[i, j]:
                continue
            stack = [(i, j)]
            seen[i, j] = True
            cells = []
            while stack:
                x, y = stack.pop()
                cells.append((x, y))
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    X, Y = x + dx, y + dy
                    if 0 <= X < nt and 0 <= Y < nz and empty[X, Y] and not seen[X, Y]:
                        seen[X, Y] = True
                        stack.append((X, Y))
            cells = np.array(cells)
            area = len(cells) * cell * cell
            i0, j0 = cells.min(0)
            i1, j1 = cells.max(0) + 1
            fill = len(cells) / ((i1 - i0) * (j1 - j0))
            w_, h_ = (i1 - i0) * cell, (j1 - j0) * cell
            if area < min_area or w_ < 0.25 or h_ < 0.25:
                continue
            t0, t1, z0, z1 = i0 * cell, i1 * cell, j0 * cell, min(j1 * cell, H)
            tcn, zcn = (t0 + t1) / 2, (z0 + z1) / 2
            # refine edges from raw points next to the gap: walk from the solid side until density collapses
            def edge(vals, start, stop, default):
                """Solid material from `start` towards `stop`; returns where the wall surface ends."""
                lo, hi = min(start, stop), max(start, stop)
                v = vals[(vals >= lo) & (vals <= hi)]
                if v.size < 10:
                    return default
                nb = max(3, int(round((hi - lo) / 0.01)))
                h, e = np.histogram(v, bins=nb, range=(lo, hi))
                if stop < start:
                    h, e = h[::-1], e[::-1]
                # density reference from bins that the coarse grid says are solid (between start and default)
                sgn0 = 1.0 if stop >= start else -1.0
                centres = (e[:-1] + e[1:]) / 2
                solid = sgn0 * (centres - default) < -0.005
                ref = np.median(h[solid]) if solid.sum() >= 3 else np.median(h[: max(3, nb // 4)])
                if ref <= 0:
                    return default
                thr = 0.3 * ref
                for i in range(len(h) - 3):
                    if h[i + 1] < thr and h[i + 2] < thr and h[i + 3] < thr:
                        ea = float(e[i + 1])
                        sgn = 1.0 if stop >= start else -1.0
                        # points of the solid run just before the edge: robust extreme toward the gap
                        near = v[(sgn * (v - ea) > -0.03) & (sgn * (v - ea) < 0.02)]
                        if near.size >= 5:
                            return float(np.percentile(near, 85 if sgn > 0 else 15))
                        return ea
                return default
            band_t = (tt > t0 + 0.06) & (tt < t1 - 0.06)
            band_z = (zz > z0 + 0.06) & (zz < z1 - 0.06)
            z0r = edge(zz[band_t], max(0.0, z0 - 0.3), zcn, z0) if z0 > 0.05 else 0.0
            z1r = edge(zz[band_t], min(H, z1 + 0.3), zcn, z1) if j1 < nz else z1
            t0r = edge(tt[band_z], max(0.0, t0 - 0.3), tcn, t0)
            t1r = edge(tt[band_z], min(L, t1 + 0.3), tcn, t1)
            found.append({"t0": round(t0r, 4), "t1": round(t1r, 4), "z0": round(max(0.0, z0r), 4), "z1": round(z1r, 4),
                          "width": round(t1r - t0r, 4), "fill": round(fill, 3), "area_m2": round(area, 3),
                          "touches_floor": bool(j0 == 0), "touches_top": bool(j1 >= nz)})
    return found
