# Plant document (`rage.plant` v1)

The file of one plant in the process simulator (`/plants`): what is processed, how the plant is divided and what is declared. It holds no equation and no result.

- **Code:** `frontend/app/plants/document/`: `contract.ts` (strict reader), `kinds.ts` (vocabularies), `edit.ts` (edits), `checks.ts` (what is missing), `flow.ts` (order along the streams), `whole.ts` (the plant as all of its equipment), `materials.ts` (places of a level where substances are shown), `flowsheet.ts` (map of the streams to equipment ports). `frontend/app/plants/engine/usePlantEngine.ts` is the one interface between the screen and the Engine. `backend/plant_document.py` checks a requested document again; `backend/plant_calculation.py`, `backend/plant_materials.py`, `backend/plant_units.py`, `backend/plant_steady.py` (heat duties, recycles and starting values) and `backend/plant_recorded.py` (what a published unit says about its steady state) calculate the plant.
- **Tests:** `frontend/app/plants/verify_plant_contract.mjs`, `verify_plant_units.mjs` (against `core/unidades`), `verify_plant_catalog.mjs` (English text of the catalog), `verify_plants_screen.mjs`, `verify_plants_recovery.mjs`, `verify_plants_recycle.mjs` and `verify_plants_views.mjs` (browser); `verify_plant_whole.mjs`; `tests/test_plant_calculation.py` and `frontend/app/plants/engine/verify_plant_engine.mjs` (calculation).

## Contents

| Field | Content |
|---|---|
| `format`, `version`, `id`, `name` | `rage.plant`, `1`, identity, name |
| `substances[]` | `id`, `name`, `cas`. `cas: null` is a material without property data, such as starch |
| `propertyPackage` | Catalog `id` and `version`, or null |
| `materials[]` | `raw_material`: `state` (`solid`, `liquid`, `gas`, `mixed`), `composition` (mass or mole fractions), `temperature`, `pressure`, `amount`, and `pieceSize` only for solid or mixed. `product`: a name |
| `blocks[]` | `level` (`stage`, `operation`, `equipment`), `parent`, `kind`, `name`, `basis`, `conditions`, `template`. A parent comes before its contents |
| `streams[]` | `parent` (the level where it is drawn), `name`, `from`, `to`. Outer streams come first |
| `layout` | Positions of the drawing. Presentation only. Keys: a block, a material, `stream@block` inside a block, and `block@*` or `material@*` in the drawing of all the equipment (added on 30 December 2026). **A key that the reader does not know, or that belongs to nothing in the plant, is left out and the plant opens**; a known key still needs a finite `[x, y]`. So a later kind of position does not change the version. This rule is of 30 December 2026: a build of before it refuses a file with keys that it does not know, but no such build was released |

A quantity is `{text, unit}`: the number as typed and its unit. Null means not given yet. **An incomplete plant is valid**; `plantChecks` lists what is missing.

## Rules

- **Levels.** The plant contains stages with a purpose, a stage contains operations, an operation contains equipment.
- **Basis.** `assumed` carries declarations (yield, recovery or energy use), each with its value and source. `calculated` means that the equipment inside gives the behaviour; earlier declarations stay in it as an optional `declarations` list that nothing uses, so that a return to `assumed` recovers them.
- **Endpoints.** `{material}` at plant level, `{block}` for a stage or operation, `{block, port}` for equipment, `{boundary}` for a stream of the level above that crosses into this one.
- **Inherited boundaries.** Each stream that enters or leaves a block has at most one continuation inside it. The continuation is the same stream: its `name` is null and it takes the outer name.
- **Ports.** One stream per equipment port, from an outlet to an inlet, of the same kind (`material`, `heat`, `work`). Heat and work connect only inside one operation.
- **Units.** Interpreted only by the [units service](units-service.md). The reader does not judge them; the screen asks the service and reports a unit of another dimension. The suggested units are not a closed list.
- **Identities.** Any identity of the grammar is valid, including `constructor`; read objects keyed by identity with `at()`, never with a plain index.
- **Two views.** The drawing by equipment adds nothing to the document. `document/whole.ts` writes the levels that a stream crosses, and gives a unit an operation and a stage when the person did not.
- **Errors.** `PlantError` with `code`, `path` and `reason`.

## Map to `rage.flowsheet`

`equipmentFlowsheet(plant)` follows each stream through the levels and returns `instances`, `connections`, `exposures`, `recycles` (connections to declare so that the rest has no cycle) and `unresolved` streams. Identities use the flowsheet grammar and the same limit of 64 instances.

## Calculation with published units

`template` is null or the identity `{id, version, fingerprint}` of a [published template](../engine/multiphysics-roadmap.md). The person chooses it, or accepts the proposal; nothing is chosen silently.

| Drawn equipment | Published unit | Conditions that it takes | Necessary |
|---|---|---|---|
| `heater`, `cooker` | `heated-tank`: a stirred heated tank that holds liquid only | heat duty **or** temperature, pressure, vessel cross-section | heat duty or temperature |
| `stirred_reactor` | `jacketed-cstr` | jacket temperature, jacket heat transfer (UA), pressure, vessel cross-section | the first two |
| `flash_drum` | `two-phase-drum`: heated, vapour and liquid in equilibrium | heat duty **or** temperature, pressure, vessel cross-section | one of the first two, and the pressure |
| `fermenter` | `fermenter`: continuous, dissolved sugar to ethanol and carbon dioxide in the liquid, the gas leaving with the vapour withdrawal | heat duty **or** temperature, pressure, vessel cross-section | the pressure |
| `mixer` | `liquid-mixer`: joins two or three liquid streams without heat exchange | pressure, vessel cross-section | none; at least two inlets |
| `splitter` | `liquid-splitter`: divides a liquid stream in two at a given fraction, without heat exchange | `split_fraction`, pressure, vessel cross-section | `split_fraction` |
| `distillation_column` | `distillation-column`: an assembly of published units (below) | `stages`, `feed_stage`, `reflux_ratio`, pressure, and one of heat duty, `distillate_flow` or `distillate_purity` | the first three and exactly one of the last three |

A `stirred_reactor` and a `fermenter` add the substances of their own unit to what can reach the equipment below them: what enters a reacting block is not what leaves it. The volume and the residence time of a fermenter are results, not conditions, and its liquid outlet carries the leftover sugar and the dissolved carbon dioxide, so it only feeds units published for the same four species, package and formation reference.

Any other equipment is `unavailable`, with its reason. A condition that a unit calculates instead of taking, such as the temperature of a mixer, is refused, not ignored. A unit fits when it was published with the property package of the plant, covers every substance that reaches the equipment and takes the flow of the raw material.

- `POST /plants/calculation {plant}` returns `rage.plant-calculation` v1: `availability` of each equipment, `findings` (`missing`, `wrong` and `unavailable` stop the calculation, `note` does not) and, when nothing stops it, `model` (`rage.flowsheet`), its steady `selection` and, with a column, its `start`.
- The run uses `/modelo/flowsheet-execution` and `/modelo/resolver`, as any flowsheet.
- `POST /plants/result {plant, result}` returns `rage.plant-result` v1 in SI: streams (total and per-substance flow, mass and mole fractions, temperature, pressure, phase), equipment (heat, temperature, liquid volume, and the phase of its outlet when it has only one), balances of mass, energy and each substance, and notices. It refuses a result that does not belong to the current plant.

**Balances of a result.** After the solution, `backend/plant_balance.py` checks the mass, each substance and the energy of every calculated unit (each stage of a column and its condenser too) and of the whole plant, from the published streams and heats only. Above 1e-6 the result is refused with `plant_balance_not_closed`, which names the unit, and no number of it is returned: by `/modelo/resolver` for the flowsheet of a plant, and again by `POST /plants/result`. Good results leave less than 1e-9. A substance is compared with its flow through the unit, or with 1e-4 of the whole flow when there is less; energy is compared with the largest of the heats, the enthalpy carried around its mean, and 4000 J/kg of the flow (about one kelvin). In a reactor a substance is compared after the recorded reactions. The calculation in time is not checked here, and a result kept by the screen from an earlier version is not checked again.

The service does not trust the reader of the screen. It checks the sizes first (60 substances, 60 materials, 500 blocks, 1500 streams), then fields, identities, numbers, CAS numbers, composition basis, levels, endpoints and the ports of the equipment in the table. A broken rule is a 422 with `diagnostics: [{code, path, message}]`, in the codes of the reader, for example `plant_direction` at `streams[3].to.port`. A request above 4 MB (`calculation`) or 64 MB (`result`) is a 413 before it is decoded; up to 512 MB the body is read and thrown away first, so that the client receives the answer. More than 64 pieces of equipment is a finding, because a flowsheet joins 64 units.

An outlet can be empty, such as the vapour of a drum that does not boil: its flow is zero, its temperature, phase, vapour fraction, specific enthalpy and fractions are null, `reason` says why, its column of materials is `incomplete`, and a `no_flow` notice names the equipment and the stream.

Both answers carry `materials`, by `mass` and by `mole`: one column for each raw material (given) or stream (calculated) with total, and amount, fraction and percent of each substance. A null value is not known; it is never written as zero. `state` is `complete`, `incomplete`, `not_given` or `contradictory` (fractions that add up to 1.5, an amount in bar), with the reasons in `problems`. Fractions that add up to less than one are `incomplete` while another substance has no fraction, and `contradictory` when all have one. Amounts of each substance exist only when the fractions add up to one. A conversion between mass and moles uses the molar masses of the property package; without them the column keeps its own `basis` and says so. The screen calculates none of these values.

Quantities, amounts in moles and mole or mass fractions are converted in Python. A raw material must be a liquid below its boiling point with a flow rate; a solid, a gas or a batch amount is refused. The liquid of a unit is discharged against the pressure of the vessel that receives it. Vapour goes to products only: a tank or reactor holds liquid, and no unit has been solved with a vapour feed. A feed that arrives below the pressure of its vessel gets a note, which the screen shows at the raw material, because no pump is calculated. The temperature of a liquid tank follows from the enthalpy of its feed and its heat duty; a duty that leaves the temperature range of the package is refused before the run.

A vessel whose pressure would empty it is refused before the run too (`no_liquid_level`, at `conditions.pressure`). The recorded outlet equation of every unit balances the vessel pressure `P`, the liquid column and the loss of the outlet against the discharge pressure `P_out`. In steady state the flow through the outlet is the liquid that must leave, so the column is `P_out + loss - P` and a positive level needs `P < P_out + loss`. `backend/plant_steady.py` evaluates that equation, read from the published deduction, with the level at zero. The liquid of a tank is that of its feed; the liquid of a drum comes from the equilibrium at its pressure with its heat; for a reactor the check uses the largest volume that its reactions can make, so it refuses only what no composition could save. A unit after a reactor is checked with that volume, and a unit is not checked when its liquid is not known (two liquids in a drum, a state outside the package). Within 200 Pa below the limit (about 2 cm of liquid) the plant is not refused: a note `thin_liquid_level` says that the calculation may not find the level.

### Distillation column

A column is an **assembly** (`rage.published-assembly` v1, `published-assemblies/<id>/<version>/assembly.json`, reader `backend/plant_assembly.py`): the certified equilibrium stage repeated, and the certified total condenser. The record names its units with their fingerprints, the data with their ranges, the limits and a certificate with whole columns compared with an independent calculation. It holds no equation, and it is refused as soon as one of its units is not certified. The plant chooses it like any published unit; `backend/plant_column.py` writes its instances in the flowsheet.

- Stages are counted from the top. The last one is the reboiler and counts; the condenser condenses everything and does not count. The feed is a liquid of 26.85 to 101.85 °C, which reaches the boiling point at the pressure of the column, so the liquid of a flash drum or of another column can feed it. One pressure holds in the whole column (1.013 bar when it is not given).
- **Degrees of freedom.** With the stages, the feed stage, the pressure and the feed, two numbers fix the column: `reflux_ratio` (reflux divided by distillate, 0.3 to 20) and one of the heat duty of the reboiler, `distillate_flow` or `distillate_purity` (mole fraction of ethanol). None of these three is `condition`; more than one is `given_twice`.
- **A purity can belong to two columns.** At a given reflux ratio the purity of the distillate rises with its flow, because the reflux rises too, and falls after a maximum. `purity_not_reached` gives that maximum, rounded down. Below it the column with more distillate is calculated, and the note `two_solutions` gives the distillate and the duty of both; `distillate_flow` chooses the other one. The note is absent when the other one is outside the published ranges, and inside a recycle.
- **A purity inside a recycle.** The feed of the column then depends on its distillate. With one such purity in the plant, the distillate that gives it is searched around the closed recycle, and the maximum of `purity_not_reached` is that of the closed plant. When no maximum was found, or several columns of the recycle have a purity, the message states none and advises `distillate_flow`. While it is searched, only the recycle and what feeds it are followed, and no distillate beyond the ranges of the two units is tried. If the purity still rises there, the distillate is the one that gives it on the way up.
- Before the run, `backend/stage_column.py` solves the same stage equations with the property package. It finds the reboiler duty (note `duty_found`) and gives the values where the solver begins, so nobody writes profiles. The result is always that of the Engine; when it does not have the wanted flow or purity to 1 part in 100 000, the notice `specification_not_reached` says so.
- Refused, each with its reason: a purity at or above the azeotrope (`azeotrope`), one that these stages and this reflux do not reach, with the best that they do (`purity_not_reached`), a duty that brings no vapour to the top or leaves no liquid at the bottom and a distillate larger than the feed (`column_not_possible`), inner flows outside the ranges of the two units (`out_of_range`: one message, the first thing to correct; also when the search of a purity inside a recycle ends there), and a bottoms so pure that a stage would hold less than about 1.5e-6 kg of ethanol (`bottoms_too_pure`). The last one names the purity or the largest distillate that can be calculated, each one only when the column is accepted with it: a rounded purity can be above the largest one of a sharp column, and then only the distillate is said. Inside a recycle it only advises less distillate. With 20 stages, a 10 % feed and a reflux ratio of 4 it means a bottoms with less than about 4e-9 of ethanol in moles.
- The size of the stages and the vapour inside them are not asked: they change what a stage holds and no stream. They are chosen inside the published ranges for the Engine to solve: a vapour withdrawal coefficient of 0.1 1/s in every stage, and a large vessel where a substance has almost disappeared. Both are numerical choices, not a design. So what a column holds (mass, liquid volume, vapour inside) must not be shown without saying that these two values were chosen for the calculation.
- The answer of `calculation` has `start` (`rage.flowsheet-start` v1, null without a column): for each inner unit, and for every other unit of the plant, its masses, its enthalpy and its flows. The client sends it back as `flowsheetStart` in `/modelo/resolver`. It must have the `sourceSignature` of the selection; it changes where Newton begins and no equation or tolerance.
- The equipment of the result has `column`: the two duties, the reflux ratio and, for each stage, its temperature and the flow and fractions of the liquid and of the vapour that leave it. The streams between stages are not listed among those of the plant, and their names never meet an identity of the drawing. `heat` is the sum of the two duties.
- Every stage and the condenser count for the limit of 64 units: 40 stages at most, and two columns of 31 stages in one plant.

### Mixers and splitters

- A mixer uses `inlet1`, `inlet2` and `inlet3` in any order; an inlet that is not connected brings nothing. One raw material can lack a substance, but the mixture needs a trace of every substance of the unit (`missing_substance`).
- `split_fraction` is the mass flow of `outlet2` divided by what enters, in `1` or `percent`, from 0.02 to 0.8. For a larger fraction, exchange the outlets. `outlet3` is refused (`closed_port`): use a second splitter.
- The level of the splitter pushes outlet 1. Outlet 2 has a control valve that holds the fraction, and a valve only takes pressure away. A plant whose valve would have to add pressure is refused with the pressure that is missing (`split_not_possible`, at `conditions.split_fraction`).
- Both units are adiabatic: their heat in the result is 0.

### Wanted temperature

The heater, the cooker and the flash drum take `temperature` instead of `duty`. Both together are refused (`given_twice`). Python finds the duty before the run, from the enthalpies of the property package for the liquid that reaches the unit, and puts it in the flowsheet as an ordinary heat duty; the note `duty_found` gives it. The run then solves the unit with that duty, so the temperature of the result is calculated by the Engine and not copied. If it is not the wanted one within 0.01 K, the notice `temperature_not_reached` says so. Refused, at `conditions.temperature`: a temperature above the boiling point in a liquid tank (`boiling`), one that leaves no liquid in a drum (`no_liquid`), one outside the property package or one that needs a duty outside the published range (`out_of_range`), and one whose liquid is not known (`duty_not_found`).

### Recycles

- The connections that close a cycle, followed from the raw materials, are declared as `recycles` of the flowsheet. The Engine solves the whole plant at once; a recycle is not cut in its solution.
- Before the run, Python follows the plant round by round (Anderson acceleration on the component flows and enthalpy of the recycles) until what comes back is what went in. A reactor on the way is solved with its own recorded balances. It begins with empty recycles and, if a unit has no state then, again with recycles as large as all the raw materials. This finds the heat duties inside the recycle and the values where the solver starts, and refuses a plant without a steady state. Whether a wanted temperature boils is judged with the mixture that finally comes around.
- Refused as `recycle`, on its stream: nothing enters it, nothing leaves it, a substance accumulates (named, with the advice to take a part out), it does not settle, or a unit in it has no state that can be calculated. A unit with a reason of its own, such as a wanted temperature that boils, is refused at its own field instead. If the solver itself does not converge, its answer starts with "The recycle did not converge" and says what to change.
- A flow through a connection, for a mixer that of each inlet, that is outside the published range of the unit gets a note (`outside_tested_flow`); at more than twice the largest or less than half the smallest it is refused.

The remaining values are those of the published unit, listed in a note. A result is never written into the plant document. Any edit outdates it, except a new name or position.

## Kept results, versions and studies

`rage.plant-results` v1 is another entry of the browser, `rage.plant-results.v1.<plant id>`: `{format, version, plant, last, versions}`. The reader is `frontend/app/plants/engine/keptResults.ts`.

- `last` is the last result: `{result, revision, finishedAt}`. `revision` is the plant without names and positions; the result is current only while the plant has that revision, and it is shown as outdated otherwise.
- `versions` holds at most 12 named results, each with the whole plant (`id`, `name`, `plant`). Going back to one is an ordinary edit that can be undone. A plant that is again equal to a version shows its result without a new calculation.
- It is not exported with the plant, and it is deleted with it. An entry that cannot be read is said and never overwritten.
- A study gives one datum 2 to 15 equally spaced values. Each point is a complete calculation; nothing between points is estimated, and a refused point keeps its reason. A study lives in memory only; one of its points can be taken to the plant with its result.
- Results are shown in plant units or SI. Python answers in SI; the factors are those of the [units service](units-service.md), and without its answer everything stays in SI and says so.

## Drawings of the equipment in 3D

`rage.plant-drawings` v1 is another entry of the browser, `rage.plant-drawings.v1.<plant id>`: `{format, version, plant, units}`. The reader is `frontend/app/plants/drawingStore.ts` (31 December 2026).

- `units` is keyed by the identity of the equipment: `{shape, dimensions}`. `shape` is a kind of `frontend/modules/process-equipment-3d`; `dimensions` holds only what the person wrote, in metres or as a whole number. The rest are examples and the screen marks them.
- It changes no calculation, and no condition of the plant, such as the vessel cross-section, changes it. The screen says both.
- It is not exported with the plant, and it is deleted with it. An entry that cannot be read is said and never overwritten. The screen says that an exported plant does not carry it. Dimensions written for a deleted unit stay for Undo: a new unit takes no identity that has dimensions here or that was in the plant during the visit, so it starts from the examples.
- Only the dimension that changed is written, over what the browser holds then. Two windows with the same unit keep the dimensions of both; a window that is open does not show those of the other until the drawing is opened again.

## Limits

- A column has equilibrium stages (no tray efficiency), one pressure, one liquid feed, a total condenser and only ethanol and water. Its diameter, flooding, steam and coolant are not calculated, and it has no heat port.
- Steady state only. No assumed blocks, no heat or work connection between equipment.
- Except in a column, the only specification is the temperature of a heater, a cooker or a flash drum, met with its heat duty. A column also takes a distillate flow or purity. The jacket temperature of a reactor and a volume for a residence time are not found.
- Mixers and splitters exist for ethanol and water (process size, 0.15 kg/s or more through a splitter) and for the esterification substances (about 1 g/s). They hold liquid only: a vapour cannot be mixed or divided. There is none for the small ethanol and water tank.
- A plant is refused when what goes around its recycle cannot be estimated, although a steady state might exist.
- The small ethanol and water tank and the flash drum were published for different sizes; only the tank of process size connects to the drum.
- The reader does not check ranges that need a unit conversion, such as a temperature below absolute zero.
- Fractions are added only when all use `1`, or all use `percent`. With any other or mixed units the list of what is missing says that the sum was not checked.
