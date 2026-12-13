# Tom Dix Parametric Calc Engine

Trustworthy takeoff math for interior jobs. Replaces model mental-math with
scripts that read the shared price/waste config so numbers are reproducible and
auditable. **Pure Python 3, stdlib only** (a tiny built-in YAML reader parses
`prices.yaml`; no pip install needed).

## Files

| file | role |
|------|------|
| `engine.py`        | the three primitives + panel-frame helper. Import this. |
| `cli.py`           | command-line breakdown printer. |
| `miniyaml.py`      | minimal stdlib YAML reader for `network/prices.yaml`. |
| `test_moulding.py` | acceptance test (the Mahdi moulding job, 242.7 m). |

## The source of truth

Every price and waste factor is read from `../../network/prices.yaml`. Nothing
is hardcoded. If a material's `price` is `null`, the takeoff returns
`material_cost: None` and the CLI prints **`unpriced - needs live quote`** — a
number is NEVER fabricated.

## The three primitives

Every takeoff returns the same shaped dict:

```
{net, waste_pct, gross_qty, unit, buy_qty, buy_unit, material_cost}
```

- `net`        — pre-waste quantity (m / m² / L / units)
- `waste_pct`  — waste fraction applied (from prices.yaml; 0 for count/paint)
- `gross_qty`  — `net * (1 + waste_pct)`
- `buy_qty`    — purchasable amount (whole stock lengths / boxes / litres / units)
- `material_cost` — `None` when the price is null, else `buy_qty * unit_price`

### 1. LINEAR (metres) — moulding, corner profile, skirting
```python
import engine
res = engine.linear_takeoff(
    segments=[5.8, 3.9, 3.9],      # run lengths in metres
    waste_key="linear_trim_miter", # -> prices.yaml waste_factors
    stock_len_m=2.4,               # rounds gross UP to whole 2.4 m lengths
    material_key="molding_pu_primed",
)
```
Helper for picture-frame moulding — build frame perimeters from panel widths:
```python
widths_m = [0.44, 0.89, 0.89]
segs = engine.panel_frame_segments(widths_m, upper_h_m=1.45, lower_h_m=0.55)
# each panel = 2*(W+1.45) + 2*(W+0.55)  (upper frame + lower frame)
res = engine.linear_takeoff(segs, "linear_trim_miter", 2.4)
```

### 2. AREA (m²) — tile / flooring (whole boxes) and paint (litres)
```python
surfaces = [{"w": 4.0, "h": 2.6, "openings": [{"w": 0.9, "h": 2.1}]}]
engine.area_tile_takeoff(surfaces, "tile_straight", m2_per_box=1.44)
engine.area_paint_takeoff(surfaces, "emulsion_matt", coats=2)  # -> litres
```

### 3. COUNT (units) — sockets / fixtures
```python
engine.count_takeoff(units=12, material_key=None)
```

## CLI

Run from `scripts/calc/`:

```bash
# Picture-frame moulding straight from panel widths (cm):
python3 cli.py moulding --panels-cm 44 89 89 89 89 44 --stock 2.4 \
    --material molding_pu_primed

# Linear from explicit segments:
python3 cli.py linear --segments 5.8 3.9 3.9 --waste linear_trim_miter --stock 2.4

# Tile with an opening deduction (WxH:openingWxopeningH):
python3 cli.py tile --surface 4.0x2.6:0.9x2.1 --waste tile_straight --box 1.44

# Paint, 2 coats:
python3 cli.py paint --surface 3.0x2.6 --coverage emulsion_matt --coats 2

# Count:
python3 cli.py count --units 12
```

## How Tom Dix calls it

1. Turn the job into primitive inputs (segments / surfaces / unit counts).
2. Call the matching `*_takeoff` function (or `cli.py`) — never do the math in
   the model's head.
3. Read `buy_qty` for the shopping list and `material_cost` for pricing. If it
   comes back `None` / `unpriced - needs live quote`, get a live supplier quote
   before quoting the client. Do not invent a price.
4. Waste and prices only ever change by editing `network/prices.yaml`.

## Acceptance test

`test_moulding.py` proves the engine against the Mahdi-Amersfoort job: 10 walls,
35 panels, each panel an upper (1.45 m) + lower (0.55 m) framed rectangle.

```bash
python3 test_moulding.py
```

Asserts the **pre-waste** total rounds to **242.7 m (± 0.2)** and the with-waste
gross lands in the PDF's **272–279 m** band. Engine result: **242.84 m** pre-waste
(Otto's arithmetic confirmed correct), 274.4 m at 13% miter waste = 115 × 2.4 m
lengths.
