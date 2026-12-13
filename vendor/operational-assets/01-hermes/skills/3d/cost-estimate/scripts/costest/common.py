"""Shared helpers: CLI contract, errors, Decimal maths, quantity records.

CLI contract (Kira3D D7): the last stdout line is one JSON object {"ok": ...}.
Exit 0 ok, 2 input/spec invalid or data missing (fix the files, rerun), 1 tool/runtime error.
"""
from __future__ import annotations

import hashlib
import json
import sys
import traceback
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

QDP = 4  # quantities are stored rounded to 4 decimals (0.1 mm / 1 cm2 level) -- the only rounding before pricing


class InputError(Exception):
    """Bad or incomplete input (spec, price book, quantities). -> exit 2. `.items` lists every problem."""

    def __init__(self, msg: str, items: list | None = None, kind: str = "input_error"):
        super().__init__(msg)
        self.items = items or []
        self.kind = kind


def run_cli(fn):
    try:
        res = fn()
        res.setdefault("ok", True)
        print(json.dumps(res, default=str, ensure_ascii=False))
        sys.exit(0 if res["ok"] else 2)
    except InputError as e:
        print(f"INPUT ERROR: {e}", file=sys.stderr)
        for it in e.items:
            print(f"  - {it}", file=sys.stderr)
        print(json.dumps({"ok": False, "kind": e.kind, "errors": [str(e)], "missing": e.items},
                         default=str, ensure_ascii=False))
        sys.exit(2)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        print(json.dumps({"ok": False, "kind": "error", "errors": [f"{type(e).__name__}: {e}"]}))
        sys.exit(1)


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def rq(v: float) -> float:
    """Round a measured float to the storage precision (QDP decimals)."""
    return round(float(v) + 0.0, QDP) + 0.0


def D(v) -> Decimal:
    """Exact Decimal from a number/str. Floats go through repr so 0.1 -> Decimal('0.1')."""
    if isinstance(v, Decimal):
        return v
    if isinstance(v, float):
        return Decimal(repr(v))
    try:
        return Decimal(str(v).strip())
    except InvalidOperation as e:
        raise InputError(f"not a number: {v!r}") from e


CENT = Decimal("0.01")


def money(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def q(value, unit: str, formula: str, sources: list, note: str | None = None) -> dict:
    """One traceable quantity: value (None = unknown -> pricing it is refused), unit, formula, source element ids."""
    rec = {"value": None if value is None else rq(value), "unit": unit, "formula": formula,
           "sources": sorted(set(map(str, sources)))}
    if note:
        rec["note"] = note
    return rec


def fmt(v: float, nd: int = 4) -> str:
    return f"{v:.{nd}f}"


# Quantity vocabulary (name -> unit). Specs refer to these names.
QUANTITY_UNITS = {
    "net_floor_area": "m2", "vvo_area": "m2", "gross_floor_area": "m2", "ceiling_area": "m2",
    "perimeter": "m", "skirting_length": "m", "wall_face_length": "m",
    "gross_wall_area": "m2", "opening_area": "m2", "net_wall_area": "m2",
    "door_count": "un", "door_width_total": "m", "door_area": "m2",
    "window_count": "un", "window_width_total": "m", "window_area": "m2",
    "column_count": "un", "column_face_length": "m", "column_face_area": "m2",
    "stair_opening_edge_length": "m",
}
