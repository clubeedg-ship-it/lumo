#!/usr/bin/env python3
"""ACCEPTANCE TEST: the Mahdi-Amersfoort moulding job.

Feeds the 10 walls' panel widths (from wall_molding_layout_v3.pdf, big/small
hero layout) through engine.linear_takeoff and asserts the PRE-WASTE total
rounds to 242.7 m (+/- 0.2). Also checks the WITH-waste buy range 272-279 m.

Panel model (confirmed against the PDF per-wall totals):
    each panel = upper frame (1.45 m tall) + lower frame (0.55 m tall),
    both full rectangle perimeters  ->  per panel = 4*W + 4.0  m.

Run:  python3 test_moulding.py
"""
from __future__ import annotations

import engine

UPPER_H = 1.45
LOWER_H = 0.55

# Panel widths in cm, per wall, from wall_molding_layout_v3.pdf summary table.
WALLS_CM = {
    "Bedroom1-W1 (5.26m, 4big+2small)": [44, 89, 89, 89, 89, 44],
    "Bedroom1-W2 (3.32m, 2big+2small)": [45, 90, 90, 45],
    "Bedroom1-W3 (3.20m, 2big+2small)": [43, 86, 86, 43],
    "Bedroom2-W1 (3.32m, 2big+2small)": [45, 90, 90, 45],
    "Bedroom2-W2 (3.32m, 2big+2small)": [45, 90, 90, 45],
    "Bedroom2-W3 (1.82m, single)":      [113],
    "Living-W1 (3.93m, 2big+2small)":   [55, 110, 110, 55],
    "Living-W2 (3.54m, 2big+2small)":   [48, 97, 97, 48],
    "Living-W3 (2.89m, 1big+2small)":   [59, 118, 59],
    "Hallway-W1 (1.45m, single)":       [90],
}

# PDF per-wall moulding totals (m), for the per-wall sanity table.
PDF_WALL_TOTALS = [41.8, 26.8, 26.3, 26.8, 26.8, 8.5, 29.2, 27.6, 21.4, 7.6]


def main() -> int:
    prices = engine.load_prices()

    # Build every wall's frame segments and total via the ENGINE (no shortcuts).
    all_segments: list[float] = []
    print(f"{'WALL':36s} {'panels':>6s} {'calc m':>8s} {'pdf m':>7s} {'diff':>7s}")
    print("-" * 70)
    for (name, widths_cm), pdf_m in zip(WALLS_CM.items(), PDF_WALL_TOTALS):
        widths_m = [c / 100.0 for c in widths_cm]
        segs = engine.panel_frame_segments(widths_m, UPPER_H, LOWER_H)
        wall_m = sum(segs)
        all_segments.extend(segs)
        print(f"{name:36s} {len(widths_m):6d} {wall_m:8.2f} {pdf_m:7.1f} "
              f"{wall_m - pdf_m:+7.2f}")

    n_walls = len(WALLS_CM)
    n_panels = sum(len(v) for v in WALLS_CM.values())

    # Pre-waste total: linear_takeoff with a null-waste path would need a real
    # key, so read net directly by using the miter key and inspecting 'net'
    # (net is pre-waste by contract).
    res = engine.linear_takeoff(
        all_segments, "linear_trim_miter", stock_len_m=2.4,
        prices=prices, material_key="molding_pu_primed",
    )
    net = res["net"]
    gross = res["gross_qty"]
    waste_pct = res["waste_pct"]

    print("-" * 70)
    print(f"walls={n_walls}  panels={n_panels}  frame-segments={len(all_segments)}")
    print(f"\nPRE-WASTE net total : {net:.3f} m   (target 242.7 +/- 0.2)")
    print(f"waste factor        : {waste_pct * 100:.1f}%  (from prices.yaml "
          f"linear_trim_miter)")
    print(f"WITH-WASTE gross    : {gross:.3f} m")
    print(f"buy (whole 2.4m)    : {res['buy_qty']} lengths = "
          f"{res['buy_metres']} m")
    print(f"material cost       : "
          f"{'unpriced - needs live quote' if res['material_cost'] is None else res['material_cost']}")

    # ---- ASSERTIONS ----
    assert n_walls == 10, f"expected 10 walls, got {n_walls}"
    assert abs(round(net, 1) - 242.7) <= 0.2, (
        f"PRE-WASTE total {net:.3f} m not within 242.7 +/- 0.2"
    )
    # Sanity: PDF also quotes buy-with-waste 272-279 m. Our 13% gross should
    # fall inside that band.
    assert 272 <= round(gross) <= 279, (
        f"with-waste gross {gross:.2f} m outside PDF band 272-279 m"
    )
    # Price is null in prices.yaml -> cost MUST be None (never fabricated).
    assert res["material_cost"] is None, (
        "molding price is null in prices.yaml; cost must be None, not a number"
    )

    print("\nPASS: pre-waste total = %.2f m rounds to 242.7 (+/- 0.2); "
          "with-waste %.1f m in 272-279 band; unpriced handled as None."
          % (net, gross))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
