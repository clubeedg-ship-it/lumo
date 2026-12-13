# Price book, specs and maths

## pricebook.csv (nano's file; template: `templates/pricebook_TEMPLATE.csv`)
Header lines start with `#` and hold `key: value` pairs. `# currency: EUR` is required. Other keys:
`title`, `owner`, `valid_until`, and `status` (if set, it is printed as a red banner on the PDF).
The delimiter is `,` or `;` (detected automatically).

| column | required | meaning |
|---|---|---|
| code | yes | unique id used in specs.yaml |
| description | yes | text on the estimate |
| category | yes | subtotal group (e.g. Floors, Walls, Site) |
| nen2699 | no | optional NEN 2699 cost-classification code (shown on lines, grouped in estimate.json `by_nen2699`) |
| unit | yes | m2, m, un, h, day, lump, m3, kg, week or month. Must match the quantity unit (m2 items price areas, etc.) |
| material_rate | yes | EUR per unit excl. BTW, material part |
| labour_rate | yes | EUR per unit excl. BTW, labour part |
| equipment_rate | yes | EUR per unit excl. BTW, equipment/plant part |
| waste_pct | yes | % extra material (10 = 10 %) |
| supplier, source, valid_from, notes | no | provenance, shown in estimate.json |

Number format: `2.50`, or the Dutch `2,50` or `1.234,56`. A thousands dot is allowed only together with a
decimal comma. **A blank required cell means missing: exit 2.** Nano writes `0` explicitly when an item
has no material, labour or equipment part.

## specs.yaml (`kira3d/cost-specs@1`; schema `references/specs.schema.json`)
See `templates/specs_TEMPLATE.yaml`. Required: `schema`, `project.name`, `project.revision`,
`currency: EUR`, `markups` (all four keys). `project.valid_until` is also required before an estimate is issued.
`markups` values of `null` count as missing.

## Line and markup maths (exact Decimal; display rounding ROUND_HALF_UP to cents)
```
line.material  = qty × (1 + waste_pct/100) × material_rate
line.labour    = qty × labour_rate
line.equipment = qty × equipment_rate
line.total     = material + labour + equipment;  unit_rate (display) = (1+w)·mat + lab + eq
direct         = Σ line.total
contingency    = direct × contingency_pct/100
overhead (AK)  = direct × overhead_pct/100
profit (W&R)   = (direct + contingency + overhead) × profit_pct/100
total_excl_btw = direct + contingency + overhead + profit
btw            = total_excl_btw × btw_pct/100
total_incl_btw = total_excl_btw + btw
```
qty is the quantity value (4 decimals) × optional `factor`. A displayed line amount can differ by 1 cent
from a displayed total, because only the display is rounded.

## estimate.json (`kira3d/estimate@1`)
- `lines[]`: room, surface, code, quantity_name, quantity, the rates, material/labour/equipment/total (exact
  strings), total_display, formula, and `trace` (quantity formula + drawing element ids, or the manual-qty note).
- `by_category`, `by_room`, `by_item`, `by_nen2699`.
- `totals_exact` (strings) and `totals_display` (cents).
- Provenance: sha256 of the quantities, price book, specs and drawing.
