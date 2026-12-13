# Kira 3D — how to use it (for nano and the team)

Send a brief on Telegram. The executive turns it into a card for the **designer-3d** agent, and you get
back images and files. Everything runs on our own server: no SaaS, no GPU.

## 1. What to send

**Option A: written brief** (copy this, then fill it in; metres or mm are both fine)

```
Project: <name / client>
Rooms (CLEAR inside sizes, width x depth):
  - Bedroom 3.50 x 3.00
  - Bath 1.80 x 2.20 (shares the bedroom's east wall)
Ceiling height: 2.70
How the rooms connect: <which room is beside which, along which wall>
Doors:   <room/wall, width (0.80 default), opens into which room>
Windows: <room/wall, width x height, sill height (0.90 default)>
Furniture: double bed 1.60, 2 nightstands, wardrobe 1.80, desk…  (or "propose a layout")
Style / materials: floor oak | tile | concrete | carpet; wall colour (#hex or "warm white");
                   fabrics/wood tones (light oak, dark wood, white lacquer, black metal…)
Views wanted: plan, axo (3/4 cutaway), eye-level per room   [default: plan + axo]
Quality: draft (default) or final
```

North = top of your sketch unless you say otherwise. If you can, say which wall the door and window are on.

**Option B: a DXF floor plan** (AutoCAD → "Save as DXF"). Closed room polylines and door arcs give the
best import. Drawings with only wall lines also work, but the agent traces them by hand, so add the ceiling
height and any sizes you want checked.

## 2. What comes back (attached to the card)

| file | for |
|---|---|
| `renders/*_draft.png` (or `_final`) | client images: plan, axo cutaway, eye-level |
| `model.glb` | 3D model you can open in any web/phone glTF viewer |
| `model.ifc` | IFC4 BIM model (walls, doors, windows, spaces, furniture) for contractors |
| `plan.dxf` | layered CAD plan, DXF R2018 in mm |
| `plan_2d.png`, `plan_check.png` | dimensioned plan with net sizes, areas and door swings; the check plan marks problems in red |
| `verify_report.json` | PASS/FAIL report: sizes vs brief, IFC valid, no clashes, door swings clear |
| `plan.json`, `layout.json` | the editable source. To change something, say so in plain words ("bed against the window wall") |

Nothing is delivered without a **PASS** from verification. If the agent needs a dimension it doesn't have,
it asks first and doesn't guess.

## 3. Turnaround (this server, per view, measured)

| preset | image | plan / axo | eye-level | use for |
|---|---|---|---|---|
| preview | 640 px | ~40 s | ~1–1.5 min | internal iterations |
| **draft** (default) | 800 px | ~1.5 min | ~3 min | review with the team or client |
| final | 1280 px | ~11–12 min | ~20 min | approved design, client presentation |

Add about 2–5 min for modelling and checks. A typical draft job (one room, plan + axo + one eye-level view) takes
about **10–15 min** end to end. Ask for `final` only for the views you will actually send, because finals run in the background.

## 4. Limits (v1)

- **No photo or sketch image → 3D.** The agent can read numbers written on a sketch, but it needs sizes.
- **No DWG** in or out. Send or receive DXF instead (plus IFC4).
- Single storey, straight walls, flat ceilings. No stairs, roofs, beams, columns, MEP, no exterior context.
- Furniture is clean generic parametric pieces (bed, sofa, wardrobe, kitchen, bath…), not brand products.
  There are no photo textures and no third-party assets, so the images are licence-free to send to clients.
- The checks cover geometry (sizes, clashes, door swings, clearances as advice). They do **not** check building code
  or accessibility (e.g. NBR 9050).
- Not supported: SketchUp, Revit or Rhino files.

## 5. Changes

Reply with what to change ("wardrobe on the west wall", "make the bath 2.0 m deep", "final render of
the axo"). The agent edits plan.json/layout.json, rebuilds, re-verifies and re-renders only the changed views.

(Agent-side details: `~/.hermes/skills/3d/kira3d/SKILL.md`. Profile: `~/.hermes/profiles/designer-3d/SOUL.md`.)


## 6. Cost estimates (begroting) from a drawing

Send the drawing (Kira3D plan, IFC, or the layered DXF), what goes where ("porcelain tile 60x60 in the shop,
paint all walls, new skirting"), and **your price book**. The agent measures the drawing and prices it with
your rates.

- **You set every price.** Your rates live in `pricebook.csv`: code, description, category, unit, material /
  labour / equipment rate excl. BTW, and waste %. The empty template is
  `~/.hermes/skills/3d/cost-estimate/templates/pricebook_TEMPLATE.csv`.
- **You also set** contingency, overhead (AK), profit (W&R), the BTW %, and the date the estimate is valid until.
  The agent never fills in a price or a percentage. If something is missing, you get the list and nothing
  is priced.
- **What comes back:** `estimate.pdf` (A4, € 1.234,56 format), `estimate.xlsx` (sheets: summary, by room,
  by item, quantities, assumptions) and `quantities.csv`. Every quantity names the drawing element it
  comes from.
- **What to confirm:** check the list of drawing doubts, such as missing ceiling heights, height zones the
  drawing doesn't separate, and door/window heights. Give the agent the real values and it reruns.
- **Changes:** after a plan change or a scan correction, the agent reruns and sends you a diff that shows
  which quantities and amounts moved and by how much.

## 7. On-site check with a phone scan

Use this to turn a drawing traced from an image or sketch into a drawing checked on site, before you order or build.

1. **Scan** each room with the Kira iPhone app (iPhone 17 Pro, LiDAR). Walk slowly, stay within about 3 m of the
   walls, pause at each corner, and sweep floor to ceiling. Keep each scan to one room or zone of up to about
   9 x 9 m, and finish in under 5 minutes.
2. **Measure 2-4 things with the laser meter** and type them into the app: one long wall-to-wall distance in each
   direction, the ceiling height, and any size that really matters. Laser values override the scan.
3. **Upload.** The app sends the scan bundle to our server over Tailscale. Nobody needs to run anything.
4. **Result in Telegram** (Kira Group), usually within 5-10 minutes. This starts once the notifier is switched on
   in the main Hermes profile; until then, results wait on the server.
   - pass or fail per wall, with the worst deviation in cm
   - links to `report.md`, the overlay image, and `elevations.pdf`, which has one A3 sheet per wall at 1:50
     showing length, height, openings with sill and head heights, and the ceiling
5. **Corrections.** If a wall is off, the agent proposes a corrected DXF. It changes nothing until you (or the
   agent, with your OK) approve. The approved plan then goes straight into the 3D model, renders and estimate.

| what | how good |
|---|---|
| wall position, room width | about ±1-3 cm in a normal room; 3-5 cm along long walls or large spaces |
| ceiling height, sill and head heights | about ±1-2 cm |
| glass, mirrors, black or shiny walls | often missing or wrong: measure these with the laser |
| default tolerance | ±2 cm. A 2-4 cm "fail" needs a laser check; 5 cm or more is a real deviation |

A scan is not a structural survey. It doesn't show wall thickness, what is behind finishes, or how floors relate
to each other. Agent side: `~/.hermes/skills/3d/scan-verify/SKILL.md`.
