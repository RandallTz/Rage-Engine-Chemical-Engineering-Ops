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
S.forgetUnit('p', 'd'); eq(written('d'), {}, 'a new unit with the same identity starts from the examples'); eq(written('e', 'pipe'), { run: 2 }); S.forgetUnit('other', 'd'); eq(m.size, 1);
memory.full = true; assert.match(S.keepWritten('p', 'e', 'pipe', { run: 3 }), /could not keep/); memory.full = false; eq(written('e', 'pipe'), { run: 2 });
const good = m.get(key); for (const [from, to] of [['"version":1', '"version":2'], ['"run":2', '"run":"2"'], ['"run":2', '"run":null'], ['"shape":"pipe"', '"form":"pipe"']]) {
  assert.ok(good.includes(from), from); m.set(key, good.replace(from, to)); const { written: w, problem } = S.readWritten('p', 'e', 'pipe'); eq(w, {}); assert.match(problem, /cannot be read/); assert.match(S.keepWritten('p', 'e', 'pipe', { run: 5 }), /could not keep/); S.forgetUnit('p', 'e'); eq(m.get(key), good.replace(from, to), 'what cannot be read is not overwritten');
}
m.set(key, good); S.forgetDrawings('p'); eq(m.size, 0, 'it goes with the plant');
console.log(`unit drawings: ${checks} checks, ${drawn.length} kinds of equipment with a shape`);
