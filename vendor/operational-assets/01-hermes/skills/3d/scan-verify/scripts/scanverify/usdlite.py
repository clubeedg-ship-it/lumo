"""Minimal USD reader/writer without usd-core (Pixar's licence is not OSI-approved; Kira uses OSI tools only).

Reads: .usda text and .usdz archives whose first layer is .usda (Mesh prims: points, faceVertexCounts,
faceVertexIndices, optional `matrix4d xformOp:transform` on the prim or its parent Xform, stage
metersPerUnit / upAxis). Binary crate (.usdc) layers are NOT parsed: callers fall back to room.json / mesh.ply.
Writes: a .usdz (zip, stored, 64-byte aligned) holding one .usda with box meshes (synthetic bundles).
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

import numpy as np


class UsdUnsupported(Exception):
    pass


_NUM = r"[-+0-9.eE]+"


def _nums(s):
    return [float(x) for x in re.findall(_NUM, s)]


def _block_end(text, start):
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(text)


def _xform(body):
    m = re.search(r"matrix4d\s+xformOp:transform\s*=\s*\(\s*(\(.*?\))\s*\)", body, re.S)
    if not m:
        return np.eye(4)
    v = _nums(m.group(1))
    if len(v) != 16:
        return np.eye(4)
    return np.array(v).reshape(4, 4)  # USD row-vector convention: p' = p @ M


def parse_usda(text: str):
    if text.startswith("PXR-USDC"):
        raise UsdUnsupported("binary USDC crate layer")
    head = text[:2000]
    mpu = float(re.search(r"metersPerUnit\s*=\s*(" + _NUM + ")", head).group(1)) if "metersPerUnit" in head else 0.01
    upm = re.search(r'upAxis\s*=\s*"([XYZ])"', head)
    up = (upm.group(1) if upm else "Y").lower()
    Vs, Fs, off = [], [], 0
    # parent Xform transforms (one level) applied to child meshes
    for m in re.finditer(r'def\s+Mesh\s+"[^"]*"[^{]*\{', text):
        s = m.end() - 1
        e = _block_end(text, s)
        body = text[s:e]
        pts = re.search(r"point3f\[\]\s+points\s*=\s*\[(.*?)\]", body, re.S)
        cnt = re.search(r"int\[\]\s+faceVertexCounts\s*=\s*\[(.*?)\]", body, re.S)
        idx = re.search(r"int\[\]\s+faceVertexIndices\s*=\s*\[(.*?)\]", body, re.S)
        if not (pts and cnt and idx):
            continue
        P = np.array(_nums(pts.group(1))).reshape(-1, 3)
        C = [int(v) for v in _nums(cnt.group(1))]
        I = [int(v) for v in _nums(idx.group(1))]
        M = _xform(body)
        # enclosing Xform: its OWN xformOp (text before its first child prim), if the block contains this mesh
        for xm in re.finditer(r'def\s+Xform\s+"[^"]*"[^{]*\{', text[:s]):
            xs = xm.end() - 1
            xe = _block_end(text, xs)
            if xe > e:
                own = text[xs + 1:s]
                cut = own.find("def ")
                M = M @ _xform(own[:cut] if cut >= 0 else own)
        tris, k = [], 0
        for c in C:
            for j in range(1, c - 1):
                tris.append((I[k], I[k + j], I[k + j + 1]))
            k += c
        Ph = np.c_[P, np.ones(len(P))] @ M
        Vs.append(Ph[:, :3])
        Fs.append(np.array(tris, np.int64) + off)
        off += len(P)
    if not Vs:
        raise UsdUnsupported("no Mesh prims with points/faceVertexCounts/faceVertexIndices")
    return np.vstack(Vs) * mpu, np.vstack(Fs), mpu, up


def load_usd_any(path: Path):
    p = Path(path)
    if p.suffix.lower() == ".usdz":
        with zipfile.ZipFile(p) as z:
            layers = [n for n in z.namelist() if n.lower().endswith((".usda", ".usdc", ".usd"))]
            if not layers:
                raise UsdUnsupported("usdz has no USD layer")
            data = z.read(layers[0])
    else:
        data = p.read_bytes()
    if data[:8] == b"PXR-USDC":
        raise UsdUnsupported("binary USDC crate layer (needs usd-core, not OSI-licensed)")
    return parse_usda(data.decode("utf-8", "replace"))


def _fmt(a):
    return ", ".join(f"({x:.5f}, {y:.5f}, {z:.5f})" for x, y, z in a)


def write_usdz_boxes(path: Path, boxes: list[dict], meters_per_unit=1.0):
    """boxes: {"name", "M": 4x4 column-vector world matrix (Y-up, m), "dims": [w,h,d]} -> RoomPlan-like usdz."""
    lines = ["#usda 1.0", "(", f"    metersPerUnit = {meters_per_unit}", '    upAxis = "Y"', '    defaultPrim = "Room"', ")", "",
             'def Xform "Room"', "{"]
    for b in boxes:
        w, h, d = [max(v, 0.005) / 2 for v in b["dims"]]
        P = np.array([[x, y, z] for x in (-w, w) for y in (-h, h) for z in (-d, d)])
        q = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        Mrow = np.array(b["M"]).T  # column-vector -> USD row-vector
        name = re.sub(r"[^A-Za-z0-9_]", "_", b["name"])
        lines += [f'    def Mesh "{name}"', "    {",
                  f"        int[] faceVertexCounts = [{', '.join('4' for _ in q)}]",
                  f"        int[] faceVertexIndices = [{', '.join(str(i) for f in q for i in f)}]",
                  f"        point3f[] points = [{_fmt(P)}]",
                  "        matrix4d xformOp:transform = ( " + ", ".join("(" + ", ".join(f"{v:.6f}" for v in r) + ")" for r in Mrow) + " )",
                  '        uniform token[] xformOpOrder = ["xformOp:transform"]', "    }"]
    lines.append("}")
    data = ("\n".join(lines) + "\n").encode()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        # USDZ: uncompressed, data 64-byte aligned (pad via the extra field)
        zi = zipfile.ZipInfo("room.usda", date_time=(2026, 1, 1, 0, 0, 0))
        hdr = 30 + len(zi.filename)
        pad = (64 - (hdr % 64)) % 64
        if 0 < pad < 4:
            pad += 64
        if pad:
            zi.extra = b"\x00\x00" + (pad - 4).to_bytes(2, "little") + b"\x00" * (pad - 4)
        z.writestr(zi, data)
    return path
