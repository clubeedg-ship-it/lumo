#!/usr/bin/env python3
"""Tom Dix calc-engine CLI. Prints a clean takeoff breakdown.

Usage examples (run from scripts/calc/):

  # Moulding for a set of panel widths (metres), miter waste, 2.4 m stock:
  python3 cli.py linear --segments 5.8 3.9 3.9 --waste linear_trim_miter \\
      --stock 2.4 --material molding_pu_primed

  # Panel-frame moulding straight from panel widths (cm), auto-builds frames:
  python3 cli.py moulding --panels-cm 44 89 89 89 89 44 --upper 1.45 \\
      --lower 0.55 --waste linear_trim_miter --stock 2.4

  # Tiles:
  python3 cli.py tile --surface 3.0x2.6 --surface 4.0x2.6:0.9x2.1 \\
      --waste tile_straight --box 1.44

  # Paint:
  python3 cli.py paint --surface 3.0x2.6 --coverage emulsion_matt --coats 2

  # Count:
  python3 cli.py count --units 12
"""
from __future__ import annotations

import argparse
import sys

import engine


def _fmt_cost(cost, currency):
    if cost is None:
        return "unpriced - needs live quote"
    return f"{currency} {cost:,.2f}"


def _print(title: str, res: dict, currency: str) -> None:
    print(f"\n=== {title} ===")
    print(f"  net           : {res['net']} {res['unit']}")
    print(f"  waste         : {res['waste_pct'] * 100:.1f}%")
    print(f"  gross         : {res['gross_qty']} {res['unit']}")
    buy_unit = res.get("buy_unit", res["unit"])
    print(f"  buy           : {res['buy_qty']} {buy_unit}")
    if "buy_metres" in res:
        print(f"  buy (metres)  : {res['buy_metres']} m")
    if "net_area_m2" in res:
        print(f"  painted area  : {res['net_area_m2']} m2")
    print(f"  material cost : {_fmt_cost(res['material_cost'], currency)}")


def _parse_surface(spec: str) -> dict:
    """'WxH' or 'WxH:OW1xOH1,OW2xOH2' -> surface dict."""
    body, _, ops = spec.partition(":")
    w, h = body.lower().split("x")
    surface = {"w": float(w), "h": float(h)}
    openings = []
    if ops:
        for o in ops.split(","):
            ow, oh = o.lower().split("x")
            openings.append({"w": float(ow), "h": float(oh)})
    if openings:
        surface["openings"] = openings
    return surface


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Tom Dix parametric calc engine")
    ap.add_argument("--prices", default=None, help="path to prices.yaml override")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_lin = sub.add_parser("linear", help="linear takeoff from explicit segments")
    p_lin.add_argument("--segments", nargs="+", type=float, required=True)
    p_lin.add_argument("--waste", required=True)
    p_lin.add_argument("--stock", type=float, required=True)
    p_lin.add_argument("--material", default=None)

    p_mo = sub.add_parser("moulding", help="panel-frame moulding from panel widths")
    p_mo.add_argument("--panels-cm", nargs="+", type=float, required=True)
    p_mo.add_argument("--upper", type=float, default=1.45)
    p_mo.add_argument("--lower", type=float, default=0.55)
    p_mo.add_argument("--waste", default="linear_trim_miter")
    p_mo.add_argument("--stock", type=float, required=True)
    p_mo.add_argument("--material", default=None)

    p_tile = sub.add_parser("tile", help="tile/floor area takeoff")
    p_tile.add_argument("--surface", action="append", required=True)
    p_tile.add_argument("--waste", required=True)
    p_tile.add_argument("--box", type=float, required=True)
    p_tile.add_argument("--material", default=None)

    p_paint = sub.add_parser("paint", help="paint litres takeoff")
    p_paint.add_argument("--surface", action="append", required=True)
    p_paint.add_argument("--coverage", required=True)
    p_paint.add_argument("--coats", type=int, default=2)
    p_paint.add_argument("--material", default=None)

    p_cnt = sub.add_parser("count", help="count takeoff")
    p_cnt.add_argument("--units", type=int, required=True)
    p_cnt.add_argument("--material", default=None)

    args = ap.parse_args(argv)
    prices = engine.load_prices(args.prices)
    currency = prices.get("currency", "EUR")

    if args.cmd == "linear":
        res = engine.linear_takeoff(
            args.segments, args.waste, args.stock, prices, args.material
        )
        _print("LINEAR", res, currency)

    elif args.cmd == "moulding":
        widths_m = [c / 100.0 for c in args.panels_cm]
        segs = engine.panel_frame_segments(widths_m, args.upper, args.lower)
        res = engine.linear_takeoff(
            segs, args.waste, args.stock, prices, args.material
        )
        print(f"panels: {len(widths_m)}  frames: {len(segs)} "
              f"(upper {args.upper} m + lower {args.lower} m each)")
        _print("MOULDING (panel-frame)", res, currency)

    elif args.cmd == "tile":
        surfaces = [_parse_surface(s) for s in args.surface]
        res = engine.area_tile_takeoff(
            surfaces, args.waste, args.box, prices, args.material
        )
        _print("TILE / FLOOR", res, currency)

    elif args.cmd == "paint":
        surfaces = [_parse_surface(s) for s in args.surface]
        res = engine.area_paint_takeoff(
            surfaces, args.coverage, args.coats, prices, args.material
        )
        _print("PAINT", res, currency)

    elif args.cmd == "count":
        res = engine.count_takeoff(args.units, prices, args.material)
        _print("COUNT", res, currency)

    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
