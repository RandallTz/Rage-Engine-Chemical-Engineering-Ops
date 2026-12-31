// The transport operations of the panel (D1) against what Python recorded (testing/transportOperations.json, kept current by
// tests/test_advection_deduction.py): each recorded operation is read into the form and written back unchanged.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { load } from './modules/load-module.mjs';

const sample = JSON.parse(fs.readFileSync('testing/transportOperations.json', 'utf8')), copy = (v) => structuredClone(v);
const { readEquationWorkbench, readEquationWorkbenchReport, transportRequired } = load('app/models/equationWorkbench');
const { chartsOf, CLOSES, emptyTransportDraft, isTransportOperation, transportDraftOf, transportOperationsOf, transportQuantities, transportSteps } = load('app/models/transportOperations');
const Controls = load('app/models/TransportOperationControls').default, words = (text) => new RegExp(text);
const strip = ({ sourceSignatures: _, ...op }) => op, plain = (text) => ({ text: text ?? '' }), seen = new Set();

for (const [family, report] of Object.entries(sample)) {
  readEquationWorkbenchReport(copy(report));
  const kinds = transportOperationsOf(family).map(([kind]) => kind);
  report.definition.operations.map(strip).forEach((op, index) => {
    if (!isTransportOperation(op.kind) || op.family !== family) return;
    seen.add(op.kind); assert.ok(kinds.includes(op.kind));
    const draft = transportDraftOf(op, plain), at = { ...report, definition: { ...report.definition, cursor: index + 1 } };
    const steps = transportSteps(op.kind, draft, report, op.sources, op.reason ?? '', family); assert.ok(Array.isArray(steps), String(steps));
    assert.deepEqual(steps[0](report), op);
    if (['declare_velocity', 'declare_flux_law'].includes(op.kind)) assert.deepEqual(steps[1](at), { kind: 'substitute', family, sources: op.sources, relation: `operation.${index + 1}`, symbol: op.symbol }); else assert.equal(steps.length, 1);
    if (op.symbol) assert.ok(transportQuantities(op.kind === 'declare_flux_condition' ? 'carried' : op.kind, report, family).some((q) => q.id === op.symbol), `${op.kind} offers its quantity`);
    if (op.kind === 'apply_heat_capacity') assert.ok(transportQuantities('temperature', report, family).some((q) => q.id === op.potential));
    const html = renderToStaticMarkup(createElement(Controls, { kind: op.kind, family, draft, change() {}, report, editing: false }));
    assert.match(html, /aria-label=/); assert.doesNotMatch(html, /undefined|NaN/);
  });
}
assert.deepEqual([...seen].sort(), Object.keys(transportRequired).sort());

const { matter } = sample, first = matter.definition.operations.find((op) => op.kind === 'declare_velocity').sources, write = (kind, part, inputs = first, reason = 'r') => transportSteps(kind, { ...emptyTransportDraft(), ...part }, matter, inputs, reason, 'matter');
assert.deepEqual(chartsOf(matter), ['cartesian']);
for (const [kind, part, inputs, reason, message] of [['sum_components', {}, [], 'r', 'every component'], ['declare_velocity', {}, first, ' ', 'reason'], ['declare_velocity', { components: ['', '0', '0'].map(plain) }, first, 'r', 'three components'],
  ['reduce_advection', {}, first, 'r', 'total mass'], ['declare_flux_law', {}, first, 'r', 'potential'], ['declare_flux_condition', {}, first, 'r', 'side'], ['declare_flux_condition', { side: 'x_lower', closes: 'total' }, first, 'r', 'the flux'],
  ['declare_flux_condition', { side: 'x_lower', closes: 'inlet' }, [], 'r', 'one balance']]) assert.match(write(kind, part, inputs, reason), words(message));
// Each choice says which flux it closes.
for (const [closes, , text] of CLOSES) { const html = renderToStaticMarkup(createElement(Controls, { kind: 'declare_flux_condition', family: 'matter', draft: { ...emptyTransportDraft(), closes }, change() {}, report: matter, editing: false })); assert.match(html, ['outlet', 'diffusive'].includes(closes) ? /Diffusive flux only/ : /Total flux, carried plus diffusive/); assert.ok(html.includes(text)); }

// The reader refuses what Python refuses.
const position = (kind, extra = () => true) => matter.definition.operations.findIndex((op) => op.kind === kind && extra(op));
for (const [kind, change] of [['declare_velocity', (op) => op.components.pop()], ['declare_velocity', (op) => { op.chart = 'toroidal'; }], ['declare_velocity', (op) => { op.coordinates = ['x']; }], ['reduce_advection', (op) => { delete op.relation; }],
  ['declare_flux_condition', (op) => { op.closes = 'open'; }], ['declare_flux_condition', (op) => { delete op.right; }], ['declare_flux_condition', (op) => { op.form = 'flux'; }], ['substitute', (op) => { op.components = ['1', '2', '3']; }], ['sum_components', (op) => { op.sourceSignatures = { other: '0'.repeat(64) }; }]]) {
  const bad = copy(matter.definition); change(bad.operations[position(kind)]); assert.throws(() => readEquationWorkbench(bad), undefined, kind);
}
// A blank reason is the same text in both languages.
for (const [reason, blank] of [['\u0085\u001c\u00a0\u3000', true], ['\ufeff', false], ['\u200b', false]]) { const text = copy(matter.definition); text.operations[position('declare_velocity')].reason = reason; const read = () => readEquationWorkbench(text); if (blank) assert.throws(read); else read(); }
for (const change of [(t) => { t.conditions[0].flux = 'diffusive'; }, (t) => { t.velocities[0].equationId = 'operation.999'; }, (t) => { t.extra = []; }, (t) => { t.velocities[0].components.pop(); }]) { const bad = copy(matter); change(bad.spatial.transport); assert.throws(() => readEquationWorkbenchReport(bad)); }
console.log('Transport operations: the panel writes what Python recorded, says which flux each condition closes, and refuses other shapes.');
