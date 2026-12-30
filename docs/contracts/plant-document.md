# Plant document (`rage.plant` v1)

The file of one plant in the process simulator (`/plants`): what is processed, how the plant is divided and what is declared. It holds no equation and no result.

- **Code:** `frontend/app/plants/document/`: `contract.ts` (strict reader), `kinds.ts` (vocabularies), `edit.ts` (edits), `checks.ts` (what is missing), `flow.ts` (order along the streams), `materials.ts` (given substances by step), `flowsheet.ts` (map to the Engine).
- **Tests:** `frontend/app/plants/verify_plant_contract.mjs`, `verify_plant_units.mjs` (against `core/unidades`), `verify_plant_catalog.mjs` (English text of the catalog), `verify_plants_screen.mjs` and `verify_plants_recovery.mjs` (browser).

## Contents

| Field | Content |
|---|---|
| `format`, `version`, `id`, `name` | `rage.plant`, `1`, identity, name |
| `substances[]` | `id`, `name`, `cas`. `cas: null` is a material without property data, such as starch |
| `propertyPackage` | Catalog `id` and `version`, or null |
| `materials[]` | `raw_material`: `state` (`solid`, `liquid`, `gas`, `mixed`), `composition` (mass or mole fractions), `temperature`, `pressure`, `amount`, and `pieceSize` only for solid or mixed. `product`: a name |
| `blocks[]` | `level` (`stage`, `operation`, `equipment`), `parent`, `kind`, `name`, `basis`, `conditions`, `template`. A parent comes before its contents |
| `streams[]` | `parent` (the level where it is drawn), `name`, `from`, `to`. Outer streams come first |
| `layout` | Positions of the drawing. Presentation only |

A quantity is `{text, unit}`: the number as typed and its unit. Null means not given yet. **An incomplete plant is valid**; `plantChecks` lists what is missing.

## Rules

- **Levels.** The plant contains stages with a purpose, a stage contains operations, an operation contains equipment.
- **Basis.** `assumed` carries declarations (yield, recovery or energy use), each with its value and source. `calculated` means that the equipment inside gives the behaviour; earlier declarations stay in it as an optional `declarations` list that nothing uses, so that a return to `assumed` recovers them.
- **Endpoints.** `{material}` at plant level, `{block}` for a stage or operation, `{block, port}` for equipment, `{boundary}` for a stream of the level above that crosses into this one.
- **Inherited boundaries.** Each stream that enters or leaves a block has at most one continuation inside it. The continuation is the same stream: its `name` is null and it takes the outer name.
- **Ports.** One stream per equipment port, from an outlet to an inlet, of the same kind (`material`, `heat`, `work`). Heat and work connect only inside one operation.
- **Units.** Interpreted only by the [units service](units-service.md). The reader does not judge them; the screen asks the service and reports a unit of another dimension. The suggested units are not a closed list.
- **Identities.** Any identity of the grammar is valid, including `constructor`; read objects keyed by identity with `at()`, never with a plain index.
- **Errors.** `PlantError` with `code`, `path` and `reason`.

## Map to `rage.flowsheet`

`equipmentFlowsheet(plant)` follows each stream through the levels and returns `instances`, `connections`, `exposures`, `recycles` (connections to declare so that the rest has no cycle) and `unresolved` streams. Identities use the flowsheet grammar and the same limit of 64 instances.

## Limits

- `template` is always null today: no equipment template is published. The port names in `kinds.ts` are the drawing's; each published template will need a check that its ports match, or a map.
- Heat and work connections do not yet carry the coupling that the Engine requires.
- The reader does not check ranges that need a unit conversion, such as a temperature below absolute zero.
- Fractions are added only when all use `1`, or all use `percent`. With any other or mixed units the list of what is missing says that the sum was not checked.
