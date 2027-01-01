// The spatial path of the interface against what Python publishes (testing/spatialExecution.json, kept current by
// tests/test_spatial_execution.py): recorded operations, mesh and data, transport, staleness, results and refusals.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { load } from './modules/load-module.mjs';

const sample = JSON.parse(fs.readFileSync('testing/spatialExecution.json', 'utf8')), copy = (v) => structuredClone(v);
const { START, hasStart, emptySpatialDraft, fieldQuantities, fluxQuantities, openSides, spatialDraftOf, spatialSteps } = load('app/models/spatialOperations');
const selection = load('app/models/spatialSelection'), { leerResultados } = load('motores/resultados/lector'), { readSpatialRecipe } = load('motores/resultados/spatial');

// 1. The panel writes the same operations as the reference deduction.
const strip = ({ sourceSignatures: _, ...op }) => op, recorded = sample.recorded.map(strip);
let report = copy(sample.before);
const id = (name) => report.quantities.find((q) => q.name === name)?.id, plain = (text) => ({ text });
const append = (operations) => { report = { ...report, definition: { ...report.definition, operations: [...report.definition.operations, ...operations], cursor: report.definition.cursor + operations.length } }; };
const write = (kind, part, inputs = [], reason = 'r') => {
  const steps = spatialSteps(kind, { ...emptySpatialDraft(), ...part }, report, inputs, reason);
  if (typeof steps === 'string') return steps;
  // What Python adds between the operations of one choice: the normal heat flux of that side.
  const at = report.definition.cursor, side = report.spatial.domains[0].parts.find((p) => p.name === part.side);
  const after = (n) => ({ ...report, definition: { ...report.definition, cursor: at + n }, quantities: [...report.quantities, { id: 'normal', name: `NormalComponent(heat_flux_energy__dominio(x, y, z, t), ${side?.coordinate}, ${side?.point}, ${side?.outwardNormal})` }] });
  return steps.map((step, n) => step(after(n)));
};
const domain = report.spatial.domains[0].id;
assert.deepEqual(openSides(report, domain), ['left', 'right', 'bottom', 'top']); assert.equal(fluxQuantities(report).length, 1); assert.deepEqual(fieldQuantities(report).map((q) => q.name), ['T(x, y)']);
const cases = [['left', { condition: 'value', value: plain(id('T_w')) }], ['right', { condition: 'closed' }], ['bottom', { condition: 'flux', value: plain('-' + id('q_w')) }], ['top', { condition: 'exchange', value: plain(id('T_inf')), exchange: plain(id('h')) }]];
let position = 0;
for (const [side, part] of cases) {
  const written = write('declare_condition', { side, ...part }), expected = recorded.slice(position, position + written.length);
  written.forEach((op, n) => { const { reason: a, ...mine } = op, { reason: b, ...theirs } = expected[n]; if (n === 2) theirs.symbol = 'normal'; assert.deepEqual(mine, theirs, `${side} ${n}`); });
  // Reading a recorded condition back gives the same form.
  const form = spatialDraftOf(expected[0], report, (text) => plain(text ?? '')); assert.equal(form.side, side); assert.equal(form.condition, part.condition); assert.equal(form.value.text, part.condition === 'closed' ? '0' : part.value.text);
  position += written.length; append(expected);
}
assert.equal(position, recorded.length); assert.deepEqual(openSides(report, domain), []);
const earlier = sample.before.definition.operations.map(strip), body = earlier.find((op) => op.kind === 'declare_spatial_domain'), fourier = earlier.find((op) => op.kind === 'declare_fourier_law');
const again = (op) => write(op.kind, spatialDraftOf(op, report, (text) => plain(text ?? '')), op.sources, op.reason)[0];
assert.deepEqual(again(body), body); assert.deepEqual(again(fourier), fourier);
for (const [kind, part, inputs, message] of [['declare_condition', { side: 'left', condition: 'flux' }, [], /the flux/], ['declare_condition', { side: '' }, [], /side/], ['declare_condition', { side: 'top', condition: 'exchange', value: plain('T_inf') }, [], /coefficient/], ['declare_spatial_domain', {}, ['x'], /ends/], ['declare_fourier_law', {}, [], /Select/]]) assert.match(write(kind, part, inputs), message);
assert.match(write('declare_condition', { side: 'left', condition: 'closed' }, [], ' '), /reason/);

// The same panel closes the sides of a species balance with the diffusion relation chosen on the right.
{
  const { before, recorded: expected } = sample.species, body = before.spatial.domains[0].id, named = (name) => before.quantities.find((q) => q.name === name).id;
  assert.deepEqual(openSides(before, body, 'matter').length, 6); assert.deepEqual(openSides(before, body, 'energy').length, 6);
  const forms = [['left', { condition: 'value', value: plain(named('c_w')) }], ['bottom', { condition: 'flux', value: plain('-' + named('j_w')) }], ['top', { condition: 'exchange', value: plain(named('c_inf')), exchange: plain(named('h_m')) }], ['right', { condition: 'closed' }], ['back', { condition: 'closed' }], ['front', { condition: 'closed' }]];
  let at = 0, current = before;
  for (const [side, part] of forms) {
    const steps = spatialSteps('declare_condition', { ...emptySpatialDraft(), side, ...part }, current, [], 'r', 'matter'); assert.ok(Array.isArray(steps), String(steps));
    const end = before.spatial.domains[0].parts.find((p) => p.name === side), base = current.definition.cursor;
    steps.forEach((step, n) => {
      const mine = strip(step({ ...current, definition: { ...current.definition, cursor: base + n }, quantities: [...current.quantities, { id: 'normal', name: `NormalComponent(j__dominio__None(x, y, z, t), ${end.coordinate}, ${end.point}, ${end.outwardNormal})` }] })), theirs = strip(expected[at + n]);
      delete mine.reason; delete theirs.reason; if (n === 2) theirs.symbol = 'normal'; assert.deepEqual(mine, theirs, `${side} ${n}`);
    });
    at += steps.length; current = { ...current, definition: { ...current.definition, operations: [...current.definition.operations, ...expected.slice(at - steps.length, at)], cursor: base + steps.length } };
  }
  assert.equal(at, expected.length); assert.match(spatialSteps('declare_condition', { ...emptySpatialDraft(), side: 'left' }, { ...before, equations: before.equations.filter((e) => !e.id.endsWith('.fick')) }, [], 'r', 'matter'), /Diffusion relation/);
}

{ const twice = copy(sample.result), note = { code: 'corner_jump', field: 'T', sides: [], message: 'x' }; twice.procedencia.spatial.notices.push(note); leerResultados(copy(twice)); twice.procedencia.spatial.notices.push(copy(note)); assert.throws(() => leerResultados(twice), /Every notice occurs once/); }
// 2. Mesh and data. No value is invented, and an earlier choice survives only where it still has a meaning.
const { freeBox, recipeFor, setRegions, readSpatialPreview, isSpatialModel, readSavedSpatial, withRecipe } = selection;
const fresh = recipeFor(sample.preview); assert.ok(Object.values(fresh.values).every((row) => row.text === '')); assert.deepEqual(fresh.fields.k, { unit: 'W/(m*K)', background: '', regions: {} }); readSpatialRecipe(fresh);
assert.deepEqual(recipeFor(sample.preview, sample.recipe), sample.recipe);
const other = copy(sample.preview); other.sourceSignature = 'f'.repeat(64); other.data = other.data.filter((d) => d.id !== 'q_w').concat({ id: 'q_2', latex: 'q_2', unit: 'W/m2', varies: false, positive: false, absolute: false });
const moved = recipeFor(other, sample.recipe); assert.equal(moved.sourceSignature, other.sourceSignature); assert.equal(moved.values.q_w, undefined); assert.equal(moved.values.q_2.text, ''); assert.deepEqual(moved.values.T_w, sample.recipe.values.T_w);
const wall = { ...copy(sample.preview), axes: sample.preview.axes.slice(0, 1) }; assert.deepEqual(recipeFor(wall, sample.recipe).regions, [], 'a rectangle is no region of a wall');
const more = setRegions(sample.recipe, [...sample.recipe.regions, { ...sample.recipe.regions[0], id: 'new' }]); assert.deepEqual(more.fields.k.regions, { steel: '15', new: '' }); assert.deepEqual(setRegions(more, []).fields.k.regions, {});
// A new region takes a free part of the body, with every digit of its limits.
const extent = [{ id: 'x', lower: 0, upper: 0.123456 }, { id: 'y', lower: 0, upper: 0.07 }], part = (low, high, unit = 'cm') => ({ id: low, name: low, unit, box: { x: [low, high], y: ['0', '7'] } });
assert.deepEqual(freeBox(extent, []), { x: ['0', '12.3456'], y: ['0', '7'] }); assert.deepEqual(freeBox(extent, [part('0', '6')]).x, ['6', '12.3456']); assert.deepEqual(freeBox(extent, [part('30', '50', 'mm')]).x, ['5', '12.3456']);
assert.deepEqual(freeBox(extent, [part('0', '6'), part('8', '12.3456')]).x, ['6', '8']); assert.deepEqual(freeBox(extent, [part('', '6')]).x, ['0', '12.3456']);
readSpatialPreview(copy(sample.meshPreview), 'plate'); assert.throws(() => readSpatialPreview(copy(sample.meshPreview), 'other')); const torn = copy(sample.meshPreview); torn.mesh.axes[0].edges[2] = 0; assert.throws(() => readSpatialPreview(torn, 'plate'));
for (const change of [(r) => { r.version = 2; }, (r) => { r.time = { duration: '1', unit: 's', intervals: 2, tolerance: '1e-5' }; }, (r) => { r.extra = 1; }, (r) => { r.mesh.x.cells = 1.5; }, (r) => { r.values.T_w.text = 80; }, (r) => { r.regions[0].box.x = ['1']; }, (r) => { delete r.fields.k.background; }]) { const bad = copy(sample.recipe); change(bad); assert.throws(() => readSavedSpatial({ version: 1, recipe: bad })); }

// 3. The model: the sheet that stores it, its identity, and the transport.
const { firmaHoja } = load('app/motor/modeloHojaMotor'), { nuevaHoja, normalizarHoja, duplicarHoja } = load('app/motor/hojasMotor'), { modelRequest } = load('app/models/modelRequest');
const model = { ...nuevaHoja('Plate'), id: 'plate', equationWorkbench: sample.draft.definition };
assert.ok(isSpatialModel(model)); assert.ok(!isSpatialModel({ ...model, equationWorkbench: { ...sample.draft.definition, cursor: 3 } })); assert.ok(!isSpatialModel(nuevaHoja('Tank'))); assert.ok(modelRequest);
const chosen = withRecipe(model, sample.recipe), pin = firmaHoja(chosen); for (const key of ['transformation', 'indexedSelection']) assert.equal(new Set([undefined, { a: 1 }, { a: 2 }].map((v) => firmaHoja({ ...chosen, [key]: v }))).size, 3, `${key} is part of the signature`); assert.notEqual(pin, firmaHoja(model)); assert.equal(pin, firmaHoja(normalizarHoja(copy(chosen))));
const hotter = copy(sample.recipe); hotter.values.T_w.text = '81'; assert.notEqual(firmaHoja(withRecipe(model, hotter)), pin, 'new data outdate the result'); assert.notEqual(firmaHoja({ ...chosen, equationWorkbench: { ...sample.draft.definition, cursor: sample.draft.definition.cursor - 1 } }), pin, 'and so does the deduction');
assert.throws(() => normalizarHoja({ ...chosen, spatialSelection: { version: 1, recipe: { ...sample.recipe, version: 9 } } })); assert.deepEqual(duplicarHoja(chosen).spatialSelection, chosen.spatialSelection, 'a copy keeps its mesh and data');
const calls = []; let answers = [];
globalThis.fetch = async (url, options) => { calls.push([url.split('/').at(-1), JSON.parse(options.body)]); const [status, body] = answers.shift(); return { ok: status === 200, status, json: async () => copy(body) }; };
const refusal = (code, message = 'Refused.') => [422, { detail: { message, diagnostics: [{ code, path: 'p', message }] } }];
answers = [[200, sample.meshPreview]]; let loaded = await selection.loadSpatial(chosen); assert.equal(loaded.outdated, false); assert.equal(loaded.preview.mesh.cells, 20); assert.deepEqual(calls[0][1].spatialExecution, sample.recipe); assert.equal(calls[0][0], 'compilation'); assert.equal(calls[0][1].draft.modelId, 'plate');
answers = [refusal('outdated_recipe'), [200, sample.preview]]; loaded = await selection.loadSpatial(chosen); assert.equal(loaded.outdated, true); assert.equal(loaded.preview.mesh, null);
answers = [refusal('region_outside_domain', 'The region is outside.'), [200, sample.preview]]; loaded = await selection.loadSpatial(chosen); assert.equal(loaded.outdated, false); assert.match(loaded.problem.message, /outside/);
answers = [refusal('missing_condition', 'No condition on top.'), refusal('missing_condition', 'No condition on top.')]; await assert.rejects(selection.loadSpatial(chosen), /No condition on top/);

// 4. Results: accepted only for this model, this mesh and these data.
answers = [[200, sample.result]]; const result = await selection.solveSpatial(chosen, pin); assert.equal(result.commonResult.procedencia.spatial.cells, 20); assert.equal(calls.at(-1)[0], 'resolver');
load('app/motor/resultadosMotor').validateSavedSteady(result, 'plate', pin); assert.throws(() => selection.validateSavedSpatial(result, 'plate', 'old')); assert.throws(() => selection.validateSavedSpatial({ ...result, estado: 'parcial' }, 'plate', pin));
answers = [[200, sample.result]]; await assert.rejects(selection.solveSpatial(withRecipe(model, hotter), 'x'), /other data/); await assert.rejects(selection.solveSpatial(model, 'x'), /Transform/);
for (const [name, change] of Object.entries({
  field: (r) => { r.series = r.series.filter((s) => s.id !== 'field:T'); }, side: (r) => { r.procedencia.spatial.sides.pop(); }, edges: (r) => { r.procedencia.spatial.axes[0].edges[1] *= 1.01; }, cells: (r) => { r.procedencia.spatial.cells = 21; },
  check: (r) => { r.verificaciones[1].valor = 1; }, missing: (r) => { r.verificaciones = r.verificaciones.filter((c) => c.id !== 'balance:T'); }, total: (r) => { r.series.find((s) => s.id === 'total:T:top').valores *= 1.01; }, unit: (r) => { r.procedencia.spatial.fields[0].unit = 'kg'; }, heat: (r) => { r.series.find((s) => s.id === 'total:T:left').valores = null; }, estimate: (r) => { r.procedencia.spatial.errorEstimate.fields.T.maximum = -1; },
  against: (r) => { const s = r.series.find((q) => q.id === 'side_value:T:left'), u = r.series.find((q) => q.id === 'field:T').valores[0]; s.valores = s.valores.map((w, i) => 2 * u[i] - w); }, engine: (r) => { delete r.procedencia.spatial; }, recipe: (r) => { r.procedencia.spatial.recipe.sourceSignature = '0'; } })) { const bad = copy(sample.result); change(bad); assert.throws(() => leerResultados(bad), undefined, name); }

// 5. What the reader sees.
const html = renderToStaticMarkup(createElement(load('app/models/SpatialResults').default, { result: sample.result }));
for (const text of ['Temperature in the body', 'Heat through each side', 'A positive value leaves the body', 'one metre of depth', 'Given heat flux', 'Convection', '180 cells', 'Profile along x']) assert.ok(html.includes(text), text);
assert.doesNotMatch(html, /NaN|Infinity|undefined/);
leerResultados(copy(sample.species.result)); readSpatialPreview(copy(sample.species.meshPreview), 'plate');
const box = renderToStaticMarkup(createElement(load('app/models/SpatialResults').default, { result: sample.species.result }));
for (const text of ['Mass concentration in the body at z', 'Cut across x', 'Mass flow through each side', 'kg/s', 'Impermeable', 'Mass transfer', '648 cells']) assert.ok(box.includes(text), text);
assert.doesNotMatch(box, /NaN|Infinity|undefined|Heat|Temperature/);
// 6. A model that changes in time: its operations, its times and its history.
{
  const { before, recorded: expected, draft, preview, recipe, meshPreview, result } = sample.transient, body = before.spatial.domains[0].id, named = (name) => before.quantities.find((q) => q.name === name).id;
  assert.deepEqual(fieldQuantities(before).map((q) => q.name), ['T(x, y, t)']);
  const start = { ...emptySpatialDraft(), side: START, value: plain(named('T_0')) }, [step] = spatialSteps('declare_condition', start, before, [], 'r'), { reason: a, ...mine } = step(before), { reason: b, ...theirs } = strip(expected.at(-1));
  assert.deepEqual(mine, theirs); const form = spatialDraftOf(expected.at(-1), before, (text) => plain(text ?? '')); assert.equal(form.side, START); assert.equal(form.value.text, start.value.text);
  assert.ok(!hasStart(before, body)); assert.ok(hasStart({ ...before, definition: draft.definition }, body)); assert.deepEqual(openSides({ ...before, definition: draft.definition }, body), []);
  assert.match(spatialSteps('declare_condition', { ...start, value: plain('') }, before, [], 'r'), /value at the start/); assert.match(spatialSteps('declare_condition', start, sample.before, [], 'r'), /does not depend on time/);
  const empty = recipeFor(preview); assert.equal(empty.version, 2); assert.equal(empty.time.duration, ''); readSpatialRecipe(empty); assert.deepEqual(recipeFor(preview, recipe), recipe); assert.equal(recipeFor(sample.preview, recipe).time, undefined, 'a steady model has no times');
  readSpatialPreview(copy(meshPreview), meshPreview.modelId); const lost = copy(meshPreview); lost.time.starts = []; assert.throws(() => readSpatialPreview(lost, meshPreview.modelId));
  for (const change of [(r) => { delete r.time; }, (r) => { r.time.intervals = 1.5; }, (r) => { r.time.duration = 3; }, (r) => { r.version = 1; }]) { const bad = copy(recipe); change(bad); assert.throws(() => readSpatialRecipe(bad)); }
  leerResultados(copy(result)); const by = (r, name) => r.series.find((s) => s.id === name).valores, of = (r) => r.procedencia.spatial;
  for (const [name, change] of Object.entries({
    stored: (r) => { by(r, 'stored:T')[2] = 0; }, left: (r) => { by(r, 'left:T:left')[3] += 1e6; }, zero: (r) => { by(r, 'made:T')[0] = 5; }, storing: (r) => { by(r, 'storing:T')[2] = 0; }, total: (r) => { by(r, 'total:T:left')[1] = 0; }, cold: (r) => { by(r, 'field:T')[2][1][1] = -5; }, flux: (r) => { by(r, 'flux:T:x')[2][1][1] += 1e5; },
    instant: (r) => { r.ejes[0].valores[2] = 299; }, steps: (r) => { of(r).time.steps = 2; }, tolerance: (r) => { of(r).time.tolerance = 1e-3; }, check: (r) => { of(r).time.checkTolerance = 1e-3; }, duration: (r) => { of(r).time.duration = 60; }, none: (r) => { delete of(r).time; }, version: (r) => { of(r).version = 1; }, unresolved: (r) => { of(r).sides[0].conditions[0].unresolved = []; },
    notices: (r) => { of(r).notices = []; }, estimate: (r) => { of(r).errorEstimate.fields.T.maximum.pop(); }, unit: (r) => { of(r).fields[0].amountUnit = 'W'; }, balance: (r) => { r.verificaciones = r.verificaciones.filter((c) => c.id !== 'accumulated_balance:T'); } })) { const bad = copy(result); change(bad); assert.throws(() => leerResultados(bad), undefined, name); }
  const page = renderToStaticMarkup(createElement(load('app/models/SpatialResults').default, { result }));
  for (const text of ['Instant shown', 't = 1,200 s', 'Temperature in the body at t = 1,200 s', 'Stored by the body', 'History', 'Heat that leaves through each side', 'Amount stored in the body since the start', 'Out through left', 'Amount, J/m', 'same meaning at every instant', ' steps, from ']) assert.ok(page.includes(text), text);
  assert.doesNotMatch(page, /NaN|Infinity|undefined/);
}
// 7. What solved the equations of each mesh. Results saved before it was published still open.
for (const saved of [sample.result, sample.transient.result]) {
  const rows = (r) => r.procedencia.spatial.linearSystems, older = copy(saved); delete older.procedencia.spatial.linearSystems; leerResultados(older);
  const plainPage = renderToStaticMarkup(createElement(load('app/models/SpatialResults').default, { result: older })); assert.ok(!plainPage.includes('The equations were solved'));
  const centre = copy(saved); centre.procedencia.spatial.errorEstimate.method = 'cells_cut_in_three'; leerResultados(centre);      // the estimate was of the centre of each cell
  for (const [r, yes, no] of [[centre, 'at the centre of each cell', 'of the mean of each cell'], [saved, 'of the mean of each cell', 'at the centre of each cell']]) { const text = renderToStaticMarkup(createElement(load('app/models/SpatialResults').default, { result: r })); assert.ok(text.includes(yes) && !text.includes(no)); }
  assert.ok(renderToStaticMarkup(createElement(load('app/models/SpatialResults').default, { result: saved })).includes('a direct method (sparse LU) on both meshes'));
  const mixed = copy(saved); rows(mixed).check = [{ ...rows(mixed).check[0], reasons: ['It stopped.'] }, { method: 'multigrid_krylov', matrices: 1, solutions: 3, iterations: 40, reasons: [] }]; leerResultados(mixed);
  const told = renderToStaticMarkup(createElement(load('app/models/SpatialResults').default, { result: mixed })); assert.ok(told.includes('those of the check mesh with a direct method (sparse LU) and an iterative method')); assert.ok(told.includes('replaced the iterative one: It stopped.'));
  for (const change of [(r) => { r.procedencia.metodo = 'finite_volume_multigrid_krylov'; }, (r) => { delete rows(r).check; }, (r) => { rows(r).check = []; }, (r) => { rows(r).chosen[0].method = 'other'; }, (r) => { rows(r).chosen[0].iterations = 2; }, (r) => { rows(r).check[0].solutions = -1; }, (r) => { rows(r).check[0].reasons = ['']; }, (r) => { rows(r).check.push(rows(r).check[0]); }, (r) => { rows(r).check = null; }]) { const bad = copy(saved); change(bad); assert.throws(() => leerResultados(bad)); }
}
const heat = (side) => sample.result.series.find((s) => s.id === `total:T:${side}`).valores; assert.ok(Math.abs(['left', 'right', 'bottom', 'top'].reduce((sum, side) => sum + heat(side), 0) - 1000) < 1e-6, '50 kW/m3 in 0.02 m2');
console.log('spatial execution: recorded operations, mesh, data, staleness, transport, results and refusals verified');
