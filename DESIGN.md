# Lumo — product design

## 1. Product identity

Lumo is a reusable interior-analysis instrument, not a project-specific 3D viewer. A project model is an input package. Lumo is the body that lets a person inhabit that package and derive decisions from it.

The name expresses the product's role: it makes a space legible. The product is not the room, the architect's drawing or the budget. It is the interface between a person and those things.

## 2. Core interaction

The first screen is always the interior itself, seen from a human eye height. The person does not begin outside a floating object and choose preset camera positions.

On desktop, the person looks with the mouse or trackpad and walks with WASD/arrows. On a phone, the person drags to look and uses a touch joystick to move. The floor is a physical reference, and the camera cannot freely leave the room's permitted bounds.

The default viewpoint is an inhabitable walkthrough. Orbit, top view and other technical views are secondary analysis modes.

## 3. Separation between project and tool

Lumo does not know Actual Couture, restaurants or houses as code-level concepts. It receives a project manifest:

```json
{
  "schema": "lumo/project@1",
  "name": "Project name",
  "model": "model.glb",
  "units": "m",
  "camera": {"eye_height_m": 1.65, "start": [2, 1.65, 1.8]},
  "bounds": {"min": [0.35, 0.3], "max": [26.85, 4.2]},
  "source": {"title": "Measured survey", "links": []},
  "assumptions": [],
  "tools": {"walk": true, "linear": true, "surface": true, "budget": true}
}
```

The manifest may enable or disable tools, define navigation limits, provide source links and state assumptions. It does not change Lumo's core semantics.

## 4. Tool set

### Walk

The walkthrough owns the camera, pointer/touch look, keyboard movement, phone joystick, eye height and collision bounds. It does not create geometry or infer missing walls.

### Linear measure

The user selects two points in the scene. Lumo displays the distance in the model's units and leaves the measurement visible until cleared or replaced.

### Surface measure

The user selects a polygon on a floor, wall or other surface. Lumo calculates projected area and, when a height is supplied, volume. The selected polygon and its result remain visible in the scene.

### Budget calculation

The user applies a material recipe to a selected surface:

- tile/panel width and height
- waste percentage
- unit price
- optional installation price per unit or area

Lumo returns coverage, required piece count, waste-adjusted quantity, volume when relevant and total price. Prices are always user inputs; Lumo never invents rates.

The budget tool is a calculation projection over a selection. It is not an order, quote or permanent financial record.

### Preferences

Preferences select the tool set available in the current viewer. They are stored locally in the browser for the moment. Project manifests provide defaults; the user can enable or disable tools without changing the model.

The preference system is generic and must not contain project names, project dimensions or client-specific rules.

## 5. Visual language

The default scene is an interior, not a detached CAD object:

- floor plane with readable contrast
- washed wall materials
- soft ceiling zones
- solid wall thickness where the source permits it
- darker and thicker base/edge bands
- restrained colours for source-derived geometry
- orange for unresolved/provisional geometry
- blue/green for measured or selected analysis geometry

Visual thickness is not evidence of construction thickness. When the source does not establish a wall build-up, the manifest must say so and the viewer must treat the geometry as presentation geometry.

## 6. Evidence and uncertainty

Every project package must be able to show:

- the model source
- dimensions or source records
- assumptions
- unresolved geometry
- the status of the model: visual blockout, measured review, as-built or construction-ready

The viewer must not silently close dimension gaps, convert a provisional station into a fact or turn a calculated price into a supplier quote.

## 7. Architecture

The first implementation should remain a small static web application:

```text
project manifest + GLB
          │
          ▼
      Lumo loader
          │
    ┌─────┼────────────┐
    ▼     ▼            ▼
  Walk  Measure     Budget
    │     │            │
    └─────┴──────┬─────┘
                 ▼
       local analysis projection
```

The initial runtime has no account system, database or server-side pricing. A project can be served from a static folder. Later persistence must be added only when the use case requires shared annotations, approved budgets or multi-user review.

## 8. Non-goals for the first product

- automatic architectural reconstruction from photographs
- pretending provisional geometry is measured truth
- supplier catalogues or invented prices
- a full BIM authoring system
- project management, invoicing or CRM
- a separate custom viewer for every client

## 9. Acceptance criteria for the first reusable viewer

A project is accepted into Lumo when:

1. A manifest and GLB load without project-specific code.
2. A person can enter and navigate from a human-eye viewpoint on desktop and phone.
3. The floor, wall thickness/edge treatment and ceiling are spatially readable.
4. Linear measurement produces a reproducible model-unit result.
5. A selected surface produces area and volume results without invented dimensions.
6. The budget tool calculates quantities and totals only from explicit user inputs.
7. Preferences change the available tool set and persist locally.
8. Source links, assumptions and unresolved geometry are visible.
9. A browser test passes on desktop and mobile with no page errors or horizontal overflow.
10. No project data is committed to the Lumo core repository.
