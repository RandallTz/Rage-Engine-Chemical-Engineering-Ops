// Every piece: closed solids, the size that was asked for, dimensions that measure what they say, and refusals.
import assert from 'node:assert/strict';
import { load } from '../load-module.mjs';
const { EQUIPMENT, build, check, examples } = load('modules/process-equipment-3d'), { drawn } = load('modules/drawing-scene/mesh'), near = (a, b, e, text) => assert.ok(Math.abs(a - b) <= e, `${text}: ${a} and ${b}`);
const key = (p) => p.map((v) => Math.round(v * 1e6)).join();
function open(m) { const seen = new Map(); for (const t of m.triangles) for (let i = 0; i < 3; i++) { const a = key(m.positions[t[i]]), b = key(m.positions[t[(i + 1) % 3]]); if (a !== b) seen.set(`${a}|${b}`, (seen.get(`${a}|${b}`) ?? 0) + 1); } return [...seen].filter(([k, n]) => (seen.get(k.split('|').reverse().join('|')) ?? 0) !== n).length; }
const extent = (parts, axis) => { const v = parts.flatMap((p) => p.meshes.flatMap((m) => m.positions.map((q) => q[axis]))); return [v.reduce((a, b) => Math.min(a, b)), v.reduce((a, b) => Math.max(a, b))]; };
const size = (piece) => piece.parts.reduce((s, p) => s + p.meshes.reduce((q, m) => q + m.positions.reduce((r, x) => r + x[0] ** 2 + 2 * x[1] ** 2 + 3 * x[2] ** 2, 0), 0), 0);
// What each dimension measures on the drawn solid itself, read from the vertices and not from the numbers of the builder.
const width = (part, axis) => (piece) => { const [a, b] = extent(piece.parts.filter((p) => p.id === part), axis); return b - a; };
const MEASURED = { 'stirred-tank': { diameter: width('shell', 0) }, 'distillation-column': { diameter: width('shell', 0) }, 'flash-drum': { diameter: width('shell', 0) }, 'shell-and-tube-exchanger': { diameter: width('shell', 2), length: width('shell', 0) }, pipe: { flange: (p) => { const m = p.parts.find((q) => q.id === 'flanges').meshes[0].positions; return Math.max(...m.map((q) => q[2])) * 2; } } };
let solids = 0, refused = 0;
for (const kind of EQUIPMENT) {
  const example = examples(kind); assert.deepEqual(check(kind, example), [], kind.id); assert.equal(new Set(kind.fields.map((f) => f.key)).size, kind.fields.length);
  for (const cutaway of [false, true]) {
    const piece = build(kind, example, { cutaway }), ids = piece.parts.map((p) => p.id); assert.equal(new Set(ids).size, ids.length, `${kind.id}: names of parts repeat`);
    near(extent(piece.parts, 1)[0], kind.id === 'pipe' ? example.axis - example.flange / 2 : 0, 2e-3, `${kind.id} stands on the floor`);
    for (const part of piece.parts) for (const m of part.meshes) {
      solids++; assert.ok(m.positions.flat().every(Number.isFinite) && m.lines.every((l) => l.points.flat().every(Number.isFinite)), `${kind.id}/${part.id}`);
      const d = drawn(m); assert.ok([...d.normals, ...d.edges].every(Number.isFinite)); const n = open(m); assert.ok(n === 0 || n === 36 || n === 72, `${kind.id}/${part.id}: ${n} open edges`); // A neck is open only where it meets its wall.
    }
    for (const d of piece.dimensions) {
      const field = kind.fields.find((f) => f.key === d.id); assert.ok(field, `${kind.id}: ${d.id} is a field`); near(d.value, example[d.id], 1e-9, `${kind.id}: ${d.id}`);
      if ('places' in d) for (const p of d.places) near(Math.hypot(...p.from.map((v, i) => v - p.to[i])), d.value, 1e-9, `${kind.id}: the arrows of ${d.id}`);
    }
    for (const n of piece.nozzles) { near(Math.hypot(...n.direction), 1, 1e-9, n.id); const close = piece.parts.flatMap((p) => p.meshes.flatMap((m) => m.positions)).some((p) => { const d = p.map((v, i) => v - n.position[i]), out = d.reduce((s, v, i) => s + v * n.direction[i], 0); return Math.abs(out) < 1e-6 && Math.abs(Math.hypot(...d) - n.diameter / 2 * 0.84) < n.diameter * 0.2; }); assert.ok(close, `${kind.id}: nothing is drawn at the face of ${n.id}`); }
  }
  for (const [id, measure] of Object.entries(MEASURED[kind.id])) for (const k of [1, 1.03]) { const v = { ...example, [id]: example[id] * k }; near(measure(build(kind, v)), v[id], 2e-3 * v[id], `${kind.id}: ${id} on the solid`); }
  // One changed field changes the solid, and its written dimension with it.
  const before = size(build(kind, example, { cutaway: true })), same = build(kind, example, { cutaway: true }); near(size(same), before, 0, 'the same dimensions give the same drawing');
  for (const f of kind.fields) {
    const v = { ...example, [f.key]: f.unit === 'count' ? example[f.key] - 1 : example[f.key] * 0.99 }, wrong = check(kind, v); assert.deepEqual(wrong, [], `${kind.id}: ${f.key} a little smaller`);
    const piece = build(kind, v, { cutaway: true }); assert.ok(Math.abs(size(piece) - before) > 1e-9, `${kind.id}: ${f.key} does not change the drawing`); const d = piece.dimensions.find((x) => x.id === f.key); if (d) near(d.value, v[f.key], 1e-9, f.key);
    for (const bad of [NaN, Infinity, -1, f.max * 1.01, ...(f.unit === 'count' ? [1.5] : [0, 1e-7])]) { if (bad === 0 && f.min === 0) continue; if (bad === 1e-7 && f.min === 0) continue; const p = check(kind, { ...example, [f.key]: bad }); assert.ok(p.some((x) => x.key === f.key && x.message), `${kind.id}: ${f.key} = ${bad}`); refused++; assert.throws(() => build(kind, { ...example, [f.key]: bad })); }
  }
}
// Dimensions that contradict each other are refused at the field that can repair them.
const kind = (id) => EQUIPMENT.find((k) => k.id === id);
for (const [id, change, field] of [
  ['stirred-tank', { impeller: 1.5 }, 'impeller'], ['stirred-tank', { jacketHeight: 2.5 }, 'jacketHeight'], ['stirred-tank', { legs: 0.2 }, 'legs'], ['stirred-tank', { wall: 0.3 }, 'wall'], ['distillation-column', { trays: 30 }, 'trays'], ['distillation-column', { feed: 9 }, 'feed'], ['distillation-column', { skirt: 0.3 }, 'skirt'],
  ['shell-and-tube-exchanger', { pitch: 0.04 }, 'pitch'], ['shell-and-tube-exchanger', { tube: 0.01, pitch: 0.012 }, 'pitch'], ['shell-and-tube-exchanger', { saddles: 3.6 }, 'saddles'], ['shell-and-tube-exchanger', { axis: 0.3 }, 'axis'], ['flash-drum', { padDepth: 2.6 }, 'padDepth'], ['flash-drum', { feed: 2.4 }, 'feed'], ['pipe', { bend: 0.1 }, 'bend'], ['pipe', { valve: 2.2 }, 'valve'], ['pipe', { flange: 0.2 }, 'flange'], ['pipe', { rise: 0.5 }, 'rise'],
]) { const p = check(kind(id), { ...examples(kind(id)), ...change }); assert.ok(p.some((x) => x.key === field), `${id} ${JSON.stringify(change)}: ${JSON.stringify(p)}`); refused++; }
// Any accepted combination is drawn: sizes pushed together to small and large pieces.
for (const k of EQUIPMENT) for (const s of [0.1, 0.5, 2]) { const v = Object.fromEntries(k.fields.map((f) => [f.key, f.unit === 'm' ? examples(k)[f.key] * s : examples(k)[f.key]])); assert.deepEqual(check(k, v), [], `${k.id} at ${s}`); build(k, v, { cutaway: true }); }
console.log(`process-equipment-3d: ${EQUIPMENT.length} pieces, ${solids} solids and ${refused} refusals checked`);
