// The interface between the plant screen and the Engine: readers, translation, run, cancellation, errors and revisions.
// Producer: python -m pytest -q tests/test_plant_calculation.py (writes .tmp/plant-calculation/). A missing file is a failure.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { load } from '../../../modules/load-module.mjs';
const { readPlant } = load('app/plants/document/contract'), { equipmentFlowsheet } = load('app/plants/document/flowsheet');
const { readPlantCalculation, readPlantResult } = load('app/plants/engine/contract'), { leerResultados } = load('motores/resultados/lector');
const { answerFor, calculatePlant, describeError, placeOf, PlantNotReady } = load('app/plants/engine/client'), { createCalculationRun, isOutdated } = load('app/plants/engine/calculationRun');
const { numericRevision, describedRevision, withUnit, withProposedUnits } = load('app/plants/engine/revision'), { ModelDiagnosticError } = load('motores/modelo/assessment');
let checks = 0; const ok = (v, text) => { assert.ok(v, text); checks++; }, eq = (a, b, text) => { assert.deepEqual(a, b, text); checks++; }, refused = (f, text) => { assert.throws(f, undefined, text); checks++; };
const root = path.resolve('..'), read = (name) => JSON.parse(fs.readFileSync(path.join(root, '.tmp/plant-calculation', `${name}.json`), 'utf8'));
const cases = Object.fromEntries(['separation', 'reaction', 'boiling'].map((name) => [name, read(name)]));

for (const [name, { plant, calculation, result, summary }] of Object.entries(cases)) {
  eq(readPlant(structuredClone(plant)), plant, `${name}: a plant with chosen units is a valid document`);
  // Python and the screen follow the streams through the levels in the same way.
  const drawn = equipmentFlowsheet(plant), made = calculation.model.flowsheet;
  eq(drawn.unresolved, []); eq(drawn.recycles, []); eq(drawn.instances.map((r) => r.id), made.instances.map((r) => r.id));
  eq(drawn.connections.map((c) => [c.id, c.from.instance, c.to.instance]), made.connections.map((c) => [c.id, c.from.instance, c.to.instance]), `${name}: the same connections`);
  eq(drawn.exposures.map((e) => [e.id, e.instance]).sort(), made.exposures.filter((e) => drawn.exposures.some((d) => d.id === e.id)).map((e) => [e.id, e.instance]).sort(), `${name}: the same boundary streams`);
  ok(readPlantCalculation(calculation, plant.id).ready); eq(readPlantResult(summary, plant.id).streams.map((s) => s.id).sort(), [...drawn.connections, ...drawn.exposures].map((r) => r.id).sort(), `${name}: every drawn stream has a result`);
  ok(leerResultados(structuredClone(result)).procedencia.networkStreams.rows.every((r) => r.temperature > 0 && r.phase), `${name}: every stream has a state`);
}
const { plant, calculation, result, summary } = cases.separation;
refused(() => readPlantCalculation(calculation, 'other'), 'the answer of another plant'); refused(() => readPlantCalculation({ ...calculation, ready: false }, plant.id), 'ready without a finding'); refused(() => readPlantCalculation({ ...calculation, model: null }, plant.id));
refused(() => readPlantResult({ ...summary, version: 2 }, plant.id)); refused(() => readPlantResult({ ...summary, streams: [{ ...summary.streams[0], massFlow: null }] }, plant.id));
const alterations = {
  version: (d) => { d.version = 2; }, empty: (d) => { d.rows = []; }, extra: (d) => { d.rows[0].extra = 1; }, twice: (d) => { d.rows[1].id = d.rows[0].id; }, end: (d) => { d.rows[0].to = null; },
  stage: (d) => { d.rows[0].to.stage = 9; }, sum: (d) => { d.rows[0].massFlow *= 1.01; }, species: (d) => { d.rows[0].components[1].cas = d.rows[0].components[0].cas; }, pressure: (d) => { d.rows[0].pressure = 0; },
  phase: (d) => { d.rows[0].phase = 'vapour'; }, fraction: (d) => { d.rows[0].vapourFraction = 2; }, state: (d) => { d.rows[0].temperature = null; }, reason: (d) => { d.rows[0].reason = 'x'; },
};
for (const [name, change] of Object.entries(alterations)) { const copy = structuredClone(result); change(copy.procedencia.networkStreams); refused(() => leerResultados(copy), `network streams: ${name}`); }
{ const copy = structuredClone(result); delete copy.procedencia.networkStreams; ok(leerResultados(copy), 'a result without stream states still opens'); }
// Python accepts the result as the browser writes it again.
const again = spawnSync(process.env.PYTHON ?? 'python', ['-c', 'import json,sys\nfrom core.compilador.flowsheet_network import read_result\nread_result(json.load(sys.stdin))'], { cwd: root, input: JSON.stringify(leerResultados(structuredClone(result))), encoding: 'utf8', env: { ...process.env, PYTHONUTF8: '1' } });
eq(again.status, 0, again.stderr);

// The table of materials: the values of Python on the places of a level, and nothing invented.
{ const { materialTable } = load('app/plants/engine/materials'), from = { calculation, calculationIsCurrent: true, result: summary, resultIsCurrent: true }, before = { ...from, result: null, resultIsCurrent: false };
  for (const basis of ['mass', 'mole']) { const table = materialTable(plant, null, basis, from);
    eq(table.map((c) => [c.id, c.kind, c.state, c.current]), [['raw', 'enters', 'complete', true], ['S-H', 'after', 'complete', true], ['spirit', 'leaves', 'complete', true], ['residue', 'leaves', 'complete', true]]);
    ok(table.every((c) => c.values.basis === basis && c.values.shares.length === 2)); eq(table[2].values, summary.materials[basis].find((c) => c.id === 'top'), 'the column is the value of Python itself'); }
  eq(materialTable(plant, null, 'mass', before).map((c) => [c.state, c.values === null]), [['complete', false], ['not_calculated', true], ['not_calculated', true], ['not_calculated', true]]);
  eq(materialTable(plant, null, 'mass', { ...before, calculation: null })[0].state, 'checking'); eq(materialTable(plant, null, 'mass', { ...from, calculationIsCurrent: false, resultIsCurrent: false }).map((c) => c.current), [false, false, false, false]);
  const inside = materialTable(plant, 'O-D', 'mass', from); eq(inside.map((c) => [c.kind, c.title, c.stream]), [['enters', 'Stream hot', 'hot'], ['after', 'D-101', 'top'], ['after', 'D-101', 'bottom']], 'one column for each outlet'); eq(new Set(inside.map((c) => c.id)).size, 3); ok(inside.every((c) => c.state === 'complete'));
  for (const change of [(c) => { c.materials.mass[0].total = undefined; }, (c) => { c.materials.mass[0].state = 'fine'; }, (c) => { delete c.materials.mole; }, (c) => { c.materials.mass[0].unit = null; }]) { const copy = structuredClone(calculation); change(copy); refused(() => readPlantCalculation(copy, plant.id)); } }

// One run: the ordinary flowsheet routes, in order, each with the abort signal of the run.
const asked = [], phases = [], answers = { '/plants/calculation': calculation, '/modelo/flowsheet-execution': result.procedencia.flowsheetCompilation, '/modelo/resolver': result, '/plants/result': summary };
let status = 200, hang = null;
globalThis.fetch = async (url, options) => {
  const route = new URL(url).pathname; asked.push([route, JSON.parse(options.body), options.signal]);
  if (route === hang) return new Promise((_, reject) => options.signal.addEventListener('abort', () => reject(options.signal.reason)));
  return { ok: status === 200, status, json: async () => structuredClone(status === 200 ? answers[route] : { detail: { message: 'Instance H: refused.', diagnostics: [{ code: 'x', path: 'y', message: 'Instance H: refused.', instanceId: 'H' }] } }) };
};
eq(await calculatePlant(plant, new AbortController().signal, (p) => phases.push(p)), summary);
eq(phases, ['checking', 'preparing', 'solving', 'reading']); eq(asked.map((a) => a[0]), Object.keys(answers)); eq(asked[1][1].mode, 'steady'); eq(asked[2][1].flowsheetExecution, calculation.selection, 'the browser and Python sign the same source');
const incomplete = { ...calculation, ready: false, model: null, selection: null, findings: [{ severity: 'missing', code: 'condition', subject: 'H-101', block: 'H', material: null, stream: null, field: 'conditions.duty', message: 'Give its heat duty.' }] };
answers['/plants/calculation'] = incomplete;
const notReady = await calculatePlant(plant, new AbortController().signal, () => {}).catch((e) => e); ok(notReady instanceof PlantNotReady); eq(describeError(notReady, plant).findings.length, 1);
answers['/plants/calculation'] = calculation;
status = 422; const located = describeError(await calculatePlant(plant, new AbortController().signal, () => {}).catch((e) => e), plant); eq([located.message, located.block], ['H-101: refused.', 'H']); status = 200;
eq(describeError(new TypeError('Failed to fetch'), plant).code, 'offline'); ok(!/undefined|null/.test(describeError(new ModelDiagnosticError('No.', 500, {}), plant).message));

// The place of a refusal by its path, and never the answer of another plant.
{ const at = (path) => Object.values(placeOf(path, plant)); eq([at('flowsheet.connections.hot'), at('flowsheet.connections.hot.from'), at('flowsheet.connections[0].to'), at('flowsheet.exposures.top'), at('flowsheet.instances[1].data'), at('flowsheet.instances.H')], [[null, 'hot'], [null, 'hot'], [null, 'hot'], [null, 'top'], ['D', null], ['H', null]]);
  eq([at('flowsheet.connections.gone'), at('flowsheet.exposures[0]'), at('flowsheet.recycles'), at('modelo'), at(undefined)], Array(5).fill([null, null]), 'no invented place');
  const refusal = (detail) => describeError(new ModelDiagnosticError('No.', 422, detail), plant); eq([refusal({ path: 'flowsheet.connections.hot' }).stream, refusal({ diagnostics: [{ code: 'x', message: 'No.', path: 'flowsheet.connections.hot.from' }] }).stream, refusal({ path: 'flowsheet.instances[0]' }).block], ['hot', 'hot', 'H']);
  eq([answerFor(calculation, plant), answerFor(calculation, { ...plant, id: 'other' }), answerFor(null, plant)], [calculation, null, null]); }
// A drum without vapour: a null enthalpy, and an equipment without one phase for all its outlets.
{ const copy = structuredClone(summary); copy.streams[0].specificEnthalpy = null; delete copy.equipment[1].outletPhase; ok(readPlantResult(copy, plant.id)); copy.equipment[1].extra = 1; refused(() => readPlantResult(copy, plant.id)); }

// The run keeps the last result, says when it is outdated, and never listens to a cancelled answer.
const now = numericRevision(plant), run = createCalculationRun(() => 7), seen = []; run.subscribe(() => seen.push(run.current().status));
await run.start(now, (signal, report) => calculatePlant(plant, signal, report)); eq([run.current().status, run.current().revision === now, isOutdated(run.current(), now)], ['done', true, false]);
hang = '/modelo/resolver'; const pending = run.start(now, (signal, report) => calculatePlant(plant, signal, report));
while (run.current().phase !== 'solving' || asked.at(-1)[0] !== hang) await new Promise((r) => setTimeout(r, 1));
run.cancel(); ok(asked.at(-1)[2].aborted, 'the Engine receives the cancellation'); await pending; eq([run.current().status, run.current().result === null], ['cancelled', false], 'a cancelled run keeps the earlier result'); hang = null;
let release; const slow = run.start('a', () => new Promise((r) => { release = r; })), fast = run.start('b', async () => 'second'); await fast; release('first'); await slow; eq([run.current().result, run.current().revision], ['second', 'b'], 'a replaced run is not heard');
await run.start('c', async () => { throw new Error('no'); }); eq([run.current().status, run.current().result, isOutdated(run.current(), 'c')], ['failed', 'second', true]); run.clear(); eq(run.current().status, 'idle'); ok(seen.includes('running'));

// A failure belongs to the numbers that were tried, also under a new name.
{ const own = createCalculationRun(() => 7), renamed = structuredClone(plant); await own.start(now, async () => { throw new Error('no'); }); renamed.blocks[0].name = 'Renamed'; eq([own.current().attempt === numericRevision(renamed), own.current().revision], [true, null]); }
// A service that is older, or that does not answer in this format, is named as such.
{ const usual = globalThis.fetch, tried = (fetch) => { globalThis.fetch = fetch; return calculatePlant(plant, new AbortController().signal, () => {}).then(() => null, (e) => describeError(e, plant).message); };
  ok(/older than this screen/.test(await tried(async () => ({ ok: false, status: 404, json: async () => ({ detail: 'Not Found' }) })))); ok(/cannot read/.test(await tried(async () => ({ ok: true, status: 200, json: async () => JSON.parse('<html>') })))); ok(/does not answer/.test(await tried(async () => { throw new TypeError('Failed to fetch'); }))); globalThis.fetch = usual;
  const { materialTable } = load('app/plants/engine/materials'); eq(materialTable(plant, null, 'mass', { calculation: null, calculationIsCurrent: true, calculationFailed: true, result: null, resultIsCurrent: false })[0].state, 'not_checked', 'no endless checking'); }

// What outdates a result.
const change = (f) => { const p = structuredClone(plant); f(p); return p; }, heater = (p) => p.blocks.find((b) => b.id === 'H');
eq(numericRevision(change((p) => { p.name = 'Other'; heater(p).name = 'Boiler'; p.layout = { H: [1, 2] }; })), now, 'names and positions do not'); ok(numericRevision(change((p) => { heater(p).conditions.duty.text = '26'; })) !== now); ok(numericRevision(withUnit(plant, 'H', null)) !== now);
ok(describedRevision(change((p) => { heater(p).name = 'Boiler'; })) !== describedRevision(plant)); eq(describedRevision(change((p) => { p.layout = { H: [1, 2] }; })), describedRevision(plant));
const proposed = { ...calculation, availability: calculation.availability.map((row) => ({ ...row, status: 'choose', proposed: row.chosen, chosen: null })) };
eq(withProposedUnits(withUnit(withUnit(plant, 'H', null), 'D', null), proposed), plant); eq(withProposedUnits(plant, proposed), plant, 'a chosen unit is never replaced');
console.log(`plant engine: ${checks} checks passed`);
