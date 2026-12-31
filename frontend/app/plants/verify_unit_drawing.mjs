// What the person writes for the drawing of a unit in 3D: the shape of each kind, and what the browser keeps beside the plant.
import assert from 'node:assert/strict';
import { load } from '../../modules/load-module.mjs';
const m = new Map(), memory = { full: false, get length() { return m.size; }, key: (i) => [...m.keys()][i] ?? null, getItem: (k) => m.get(k) ?? null, setItem(k, v) { if (this.full) throw new Error('full'); m.set(k, v); }, removeItem: (k) => { m.delete(k); } };
globalThis.window = { localStorage: memory, addEventListener() {}, removeEventListener() {} };
const S = load('app/plants/drawingStore'), K = load('app/plants/document/kinds'), { EQUIPMENT, kindOf } = load('modules/process-equipment-3d'), key = 'rage.plant-drawings.v1.p';
let checks = 0; const eq = (a, b, t) => { assert.deepEqual(a, b, t); checks++; }, written = (id, shape = 'flash-drum') => S.readWritten('p', id, shape).written;

const drawn = Object.keys(K.EQUIPMENT).filter((k) => S.shapeOf(k)); for (const k of drawn) { assert.ok(kindOf(S.shapeOf(k)), k); checks++; }
eq([...new Set(drawn.map(S.shapeOf))].sort(), EQUIPMENT.map((k) => k.id).sort(), 'every shape is used'); eq([S.shapeOf('mixer'), S.shapeOf('constructor')], [null, null]);

eq(written('d'), {}); eq(m.size, 0, 'looking keeps nothing');
eq(S.keepWritten('p', 'd', 'flash-drum', { diameter: 1.2 }), null); eq(S.keepWritten('p', 'e', 'pipe', { run: 2 }), null); eq(written('d'), { diameter: 1.2 }, 'only what was written'); eq(written('e', 'pipe'), { run: 2 });
eq(written('d', 'pipe'), {}, 'dimensions of another shape do not count'); eq(written('constructor'), {});
// Another window wrote something else meanwhile: only what changed is written over it.
eq(S.keepWritten('p', 'd', 'flash-drum', { height: 3 }), null); eq(written('d'), { diameter: 1.2, height: 3 }); eq(S.keepWritten('p', 'd', 'flash-drum', { diameter: 1.3 }), null); eq(written('d'), { diameter: 1.3, height: 3 });
eq(S.keepWritten('p', 'x', 'pipe', { run: 1 }), null); eq(S.keepWritten('p', 'x', 'flash-drum', { height: 4 }), null); eq(written('x'), { height: 4 }, 'another shape begins again'); eq(S.keepWritten('p', 'x', 'flash-drum', null), null); eq(written('x'), {}); eq(S.keepWritten('p', 'd', 'flash-drum', null), null); eq(written('d'), {}); eq(written('e', 'pipe'), { run: 2 });
// A new unit takes no identity that Undo can bring back: one with dimensions, or one met in this visit.
const E = load('app/plants/document/edit'), W = load('app/plants/document/whole'), at = () => [0, 0]; let base = E.addBlock(E.emptyPlant('u', 'U'), null, 'separation', [0, 0]), op = E.addBlock(base.plant, base.id, 'flash', [0, 0]);
const unit = (p, how) => (how ? W.addUnit(p, 'flash_drum', null, at, S.takenUnits('u')) : E.addBlock(p, op.id, 'flash_drum', [0, 0], S.takenUnits('u'))); eq(S.takenUnits('u'), []);
for (const whole of [false, true]) { S.forgetDrawings('u'); eq(unit(op.plant, whole).id, 'eq1'); S.meetUnits('u', ['eq1']); eq(unit(op.plant, whole).id, 'eq2', 'met in this visit'); S.keepWritten('u', 'eq2', 'flash-drum', { diameter: 1.45 }); eq(unit(op.plant, whole).id, 'eq3', 'its dimensions are kept'); eq(S.readWritten('u', 'eq2', 'flash-drum').written, { diameter: 1.45 }); } S.forgetDrawings('u'); eq(S.takenUnits('u'), []); eq(m.size, 1);
memory.full = true; assert.match(S.keepWritten('p', 'e', 'pipe', { run: 3 }), /could not keep/); memory.full = false; eq(written('e', 'pipe'), { run: 2 });
const good = m.get(key); for (const [from, to] of [['"version":1', '"version":2'], ['"run":2', '"run":"2"'], ['"run":2', '"run":null'], ['"shape":"pipe"', '"form":"pipe"']]) {
  assert.ok(good.includes(from), from); m.set(key, good.replace(from, to)); const { written: w, problem } = S.readWritten('p', 'e', 'pipe'); eq(w, {}); assert.match(problem, /cannot be read/); assert.match(S.keepWritten('p', 'e', 'pipe', { run: 5 }), /could not keep/); eq(S.takenUnits('p'), []); eq(m.get(key), good.replace(from, to), 'what cannot be read is not overwritten');
}
m.set(key, good); S.forgetDrawings('p'); eq(m.size, 0, 'it goes with the plant');
console.log(`unit drawings: ${checks} checks, ${drawn.length} kinds of equipment with a shape`);
