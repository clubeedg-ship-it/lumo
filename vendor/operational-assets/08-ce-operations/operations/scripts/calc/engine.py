"""Tom Dix parametric calculation engine.

Three measurement PRIMITIVES, all priced from network/prices.yaml:

  1. LINEAR (m)   -- moulding, corner profiles, skirting.
  2. AREA   (m2)  -- tiles / flooring (whole boxes) and paint (litres).
  3. COUNT  (unit)-- sockets, fixtures.

Design rules (non-negotiable):
  * Waste factors and prices come ONLY from prices.yaml. Nothing is hardcoded.
  * If a material price is null in prices.yaml, material_cost is None and the
    caller must render it as 'unpriced - needs live quote'. We NEVER fabricate
    a number.
  * Every takeoff returns the same shaped dict:
        {net, waste_pct, gross_qty, unit, buy_qty, material_cost}
    - net:           pre-waste quantity in the base unit (m / m2 / units)
    - waste_pct:     waste fraction applied (0.0 for count/paint)
    - gross_qty:     net * (1 + waste_pct)   (== net where no waste)
    - unit:          base measurement unit (m, m2, unit, L, tube, box...)
    - buy_qty:       purchasable quantity (whole stock lengths / boxes / tubes /
                     litres rounded up / raw units)
    - material_cost: buy_qty * unit_price, or None when unpriced.
"""
from __future__ import annotations

import math
import os
from typing import Iterable, Optional

import miniyaml

_DEFAULT_PRICES = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "network", "prices.yaml")
)

_cache: dict[str, dict] = {}


def load_prices(path: Optional[str] = None) -> dict:
    """Load and cache the price config. Always the source of truth."""
    p = os.path.abspath(path or _DEFAULT_PRICES)
    if p not in _cache:
        _cache[p] = miniyaml.load(p)
    return _cache[p]


def _waste_pct(prices: dict, waste_key: Optional[str]) -> float:
    if waste_key is None:
        return 0.0
    wf = prices.get("waste_factors", {})
    if waste_key not in wf:
        raise KeyError(
            f"waste key {waste_key!r} not in prices.yaml waste_factors "
            f"(have: {sorted(wf)})"
        )
    val = wf[waste_key]
    if val is None:
        raise ValueError(f"waste factor {waste_key!r} is null in prices.yaml")
    return float(val)


def _unit_price(prices: dict, material_key: Optional[str]) -> tuple[Optional[float], str]:
    """Return (price_or_None, unit). price None => unpriced, needs live quote."""
    if material_key is None:
        return None, ""
    mats = prices.get("materials", {})
    if material_key not in mats:
        raise KeyError(
            f"material {material_key!r} not in prices.yaml materials "
            f"(have: {sorted(mats)})"
        )
    m = mats[material_key]
    if not isinstance(m, dict):
        raise ValueError(f"material {material_key!r} malformed in prices.yaml")
    return m.get("price"), m.get("unit", "")


def _cost(unit_price: Optional[float], buy_qty: float) -> Optional[float]:
    if unit_price is None:
        return None
    return round(unit_price * buy_qty, 2)


# --------------------------------------------------------------------------- #
# 1. LINEAR
# --------------------------------------------------------------------------- #
def linear_takeoff(
    segments: Iterable[float],
    waste_key: str,
    stock_len_m: float,
    prices: Optional[dict] = None,
    material_key: Optional[str] = None,
) -> dict:
    """Linear takeoff (metres).

    segments      : iterable of already-computed run lengths in metres
                    (e.g. panel-frame perimeters).
    waste_key     : key under prices.yaml:waste_factors (e.g. linear_trim_miter).
    stock_len_m   : length of one purchasable stock length (m); gross metres are
                    rounded UP to whole stock lengths.
    material_key  : optional key under prices.yaml:materials for costing.
    """
    prices = prices or load_prices()
    if stock_len_m <= 0:
        raise ValueError("stock_len_m must be > 0")

    net = float(sum(segments))
    waste = _waste_pct(prices, waste_key)
    gross = net * (1.0 + waste)

    n_lengths = math.ceil(gross / stock_len_m)
    buy_qty = n_lengths  # whole stock lengths

    unit_price, _ = _unit_price(prices, material_key)
    # moulding is priced per metre; a stock length is stock_len_m metres
    cost = _cost(unit_price, n_lengths * stock_len_m) if unit_price is not None else None

    return {
        "net": round(net, 3),
        "waste_pct": waste,
        "gross_qty": round(gross, 3),
        "unit": "m",
        "buy_qty": buy_qty,          # number of whole stock lengths
        "buy_unit": f"lengths @ {stock_len_m} m",
        "buy_metres": round(n_lengths * stock_len_m, 3),
        "material_cost": cost,
    }


# --------------------------------------------------------------------------- #
# 2. AREA
# --------------------------------------------------------------------------- #
def _net_area(surfaces: Iterable[dict]) -> float:
    """surfaces: list of {w, h, [openings:[{w,h},...]], [qty]}. Returns net m2."""
    total = 0.0
    for s in surfaces:
        qty = s.get("qty", 1)
        area = float(s["w"]) * float(s["h"])
        for op in s.get("openings", []):
            area -= float(op["w"]) * float(op["h"])
        if area < 0:
            raise ValueError(f"surface openings exceed area: {s!r}")
        total += area * qty
    return total


def area_tile_takeoff(
    surfaces: Iterable[dict],
    waste_key: str,
    m2_per_box: float,
    prices: Optional[dict] = None,
    material_key: Optional[str] = None,
) -> dict:
    """Area takeoff for tile / flooring (whole boxes).

    surfaces     : list of {w, h, [openings], [qty]} in metres.
    waste_key    : key under waste_factors (tile_straight, flooring_straight...).
    m2_per_box   : coverage of one box; gross area is rounded UP to whole boxes.
    material_key : optional; priced per box.
    """
    prices = prices or load_prices()
    if m2_per_box <= 0:
        raise ValueError("m2_per_box must be > 0")

    net = _net_area(surfaces)
    waste = _waste_pct(prices, waste_key)
    gross = net * (1.0 + waste)

    boxes = math.ceil(gross / m2_per_box)
    unit_price, _ = _unit_price(prices, material_key)
    cost = _cost(unit_price, boxes)

    return {
        "net": round(net, 3),
        "waste_pct": waste,
        "gross_qty": round(gross, 3),
        "unit": "m2",
        "buy_qty": boxes,
        "buy_unit": f"boxes @ {m2_per_box} m2",
        "material_cost": cost,
    }


def area_paint_takeoff(
    surfaces: Iterable[dict],
    coverage_key: str,
    coats: int,
    prices: Optional[dict] = None,
    material_key: Optional[str] = None,
) -> dict:
    """Area takeoff for paint (litres).

    litres = net_area / coverage_per_L_per_coat * coats, rounded UP to whole L.
    No physical waste factor is applied to paint (coverage already accounts for
    practical loss); waste_pct is reported as 0.0.

    coverage_key : key under prices.yaml:paint_coverage_m2_per_l_per_coat.
    material_key : optional; priced per litre.
    """
    prices = prices or load_prices()
    if coats < 1:
        raise ValueError("coats must be >= 1")

    cov_map = prices.get("paint_coverage_m2_per_l_per_coat", {})
    if coverage_key not in cov_map:
        raise KeyError(
            f"coverage key {coverage_key!r} not in prices.yaml "
            f"paint_coverage_m2_per_l_per_coat (have: {sorted(cov_map)})"
        )
    coverage = float(cov_map[coverage_key])
    if coverage <= 0:
        raise ValueError(f"coverage {coverage_key!r} must be > 0")

    net_area = _net_area(surfaces)
    litres_exact = net_area / coverage * coats
    litres = math.ceil(litres_exact)

    unit_price, _ = _unit_price(prices, material_key)
    cost = _cost(unit_price, litres)

    # For paint the base quantity IS litres: net/gross are the litre figures so
    # the shared dict shape stays coherent (unit == L). The underlying painted
    # area is reported separately as net_area_m2.
    return {
        "net": round(litres_exact, 3),
        "waste_pct": 0.0,
        "gross_qty": round(litres_exact, 3),
        "unit": "L",
        "buy_qty": litres,
        "buy_unit": f"L ({coats} coat(s) @ {coverage} m2/L/coat)",
        "net_area_m2": round(net_area, 3),
        "material_cost": cost,
    }


# --------------------------------------------------------------------------- #
# 3. COUNT
# --------------------------------------------------------------------------- #
def count_takeoff(
    units: int,
    prices: Optional[dict] = None,
    material_key: Optional[str] = None,
) -> dict:
    """Count takeoff for sockets / fixtures. No waste, whole units."""
    prices = prices or load_prices()
    units = int(units)
    if units < 0:
        raise ValueError("units must be >= 0")

    unit_price, mat_unit = _unit_price(prices, material_key)
    cost = _cost(unit_price, units)

    return {
        "net": units,
        "waste_pct": 0.0,
        "gross_qty": units,
        "unit": mat_unit or "unit",
        "buy_qty": units,
        "buy_unit": mat_unit or "unit",
        "material_cost": cost,
    }


# --------------------------------------------------------------------------- #
# Helper: panel-frame perimeters (the moulding primitive shape)
# --------------------------------------------------------------------------- #
def panel_frame_segments(
    panel_widths_m: Iterable[float],
    upper_h_m: float,
    lower_h_m: float,
) -> list[float]:
    """Each panel = an upper frame + a lower frame, both full rectangle
    perimeters. Returns the flat list of run lengths to feed linear_takeoff.

        per panel = 2*(W + upper_h) + 2*(W + lower_h)
    """
    segs: list[float] = []
    for w in panel_widths_m:
        segs.append(2 * (w + upper_h_m))   # upper frame perimeter
        segs.append(2 * (w + lower_h_m))   # lower frame perimeter
    return segs
