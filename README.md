# Lumo

**Lumo** is a generic interior-analysis viewer.

It turns a project model into a space that people can enter, understand, measure and price. A project supplies geometry and source metadata; Lumo supplies the interaction and analysis tools.

## Status

Repository scaffolded. The existing Actual Couture viewer remains separate and is not copied into this repository.

## Run the scaffold

```sh
python3 -m http.server 8080 --directory public
```

Open <http://localhost:8080>.

## Repository boundary

This repository contains only the reusable Lumo tool:

- UI shell and tool vocabulary
- project-manifest contract
- tool-set preferences
- architecture and acceptance criteria
- generic implementation surfaces

## Imported operational runtime

`vendor/operational-assets/` contains the reusable CAD/3D/viewer/costing/publish tools selected from the CuttingEdge operational export. It includes a provenance manifest and preserves source archive paths. Client-specific models and evidence are excluded.

Refresh the import from the pinned export with:

```sh
python tools/import-operational-assets.py
```

Project models, client photos, source measurements, prices and project evidence belong in separate project packages. They are loaded by a manifest and are not committed here.

## Product promise

> Enter the space. Understand it. Measure it. Price it.

## Planned analysis tools

- Human-eye walkthrough on desktop and phone
- Linear measurement
- Surface polygon, area and volume measurement
- Tile/panel budget calculation with waste and unit price
- Project-specific tool configuration through preferences
- Source and assumption inspection beside the model
