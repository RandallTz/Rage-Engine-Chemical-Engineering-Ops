// Every piece: closed solids, the size that was asked for, dimensions that measure what they say, and refusals.
import assert from 'node:assert/strict';
import { load } from '../load-module.mjs';
const { EQUIPMENT, build, check, examples } = load('modules/process-equipment-3d'), { drawn } = load('modules/drawing-scene/mesh'), near = (a, b, e, text) => assert.ok(Math.abs(a - b) <= e, `${text}: ${a} and ${b}`);
const key = (p) => p.map((v) => Math.round(v * 1e6)).join();
function open(m) { const seen = new Map(); for (const t of m.triangles) for (let i = 0; i < 3; i++) { const a = key(m.positions[t[i]]), b = key(m.positions[t[(i + 1) % 3]]); if (a !== b) seen.set(`${a}|${b}`, (seen.get(`${a}|${b}`) ?? 0) + 1); } return [...seen].filter(([k, n]) => (seen.get(k.split('|').reverse().join('|')) ?? 0) !== n).length; }
const extent = (parts, axis) => { const v = parts.flatMap((p) => p.meshes.flatMap((m) => m.positions.map((q) => q[axis]))); return [v.reduce((a, b) => Math.min(a, b)), v.reduce((a, b) => Math.max(a, b))]; };
const size = (piece) => piece.parts.reduce((s, p) => s + p.meshes.reduce((q, m) => q + m.positions.reduce((r, x) => r + x[0] ** 2 + 2 * x[1] ** 2 + 3 * x[2] ** 2, 0), 0), 0);
// What every field measures on the drawn solids themselves, read from their vertices and not from the numbers of the builder.
const part = (piece, id) => piece.parts.find((p) => p.id === id), of = (m, axis) => { const v = m.positions.map((q) => q[axis]); return [v.reduce((a, b) => Math.min(a, b)), v.reduce((a, b) => Math.max(a, b))]; }, long = ([a, b]) => b - a, middle = ([a, b]) => (a + b) / 2, most = (v) => v.reduce((a, b) => Math.max(a, b)), least = (v) => v.reduce((a, b) => Math.min(a, b));
const radius = (q) => Math.hypot(q[0], q[2]), widest = (points) => most(points.map(radius));
/** The two tangent lines of a vertical vessel: where its shell has its whole radius. */
const tangents = (piece) => { const q = part(piece, 'shell').meshes[0].positions, R = widest(q), y = q.filter((v) => radius(v) > R * (1 - 1e-9)).map((v) => v[1]); return [least(y), most(y)]; };
const thickness = (id) => (piece) => { const q = part(piece, id).meshes[0].positions, [low] = tangents(piece), r = [...new Set(q.filter((v) => Math.abs(v[1] - low) < 1e-9).map((v) => Math.round(radius(v) * 1e7) / 1e7))]; return most(r) - least(r); };
const stub = (id, axis) => (piece) => long(of(part(piece, id).meshes[0], axis)), face = (id, axis) => (piece) => middle(of(part(piece, id).meshes[1], axis)), above = (f) => (piece) => f(piece) - tangents(piece)[0];
const upright = { diameter: (p) => long(of(part(p, 'shell').meshes[0], 0)), height: (p) => long(tangents(p)), wall: thickness('shell') }, tray = (p, i) => of(part(p, 'trays').meshes[2 * i], 1)[1], tubesAt = (p) => part(p, 'tubes').meshes.map((m) => [middle(of(m, 2)), middle(of(m, 1))]);
const blades = (p) => part(p, 'agitator').meshes.slice(3).flatMap((m) => m.positions), sheetsAt = (p) => part(p, 'tube-sheets').meshes.map((m) => of(m, 0));
const MEASURED = {
  'stirred-tank': { ...upright, legs: (p) => tangents(p)[0], nozzle: stub('vent', 0), jacketHeight: above((p) => of(part(p, 'jacket').meshes[0], 1)[1]), jacketSpace: (p) => { const [low] = tangents(p), r = part(p, 'jacket').meshes[0].positions.filter((v) => Math.abs(v[1] - low) < 1e-9).map(radius); return least(r) - widest(part(p, 'shell').meshes[0].positions); },
    impeller: (p) => 2 * most(part(p, 'agitator').meshes.slice(3).map((m) => widest(m.positions))), impellerHeight: above((p) => middle(of({ positions: blades(p) }, 1))), shaft: (p) => long(of(part(p, 'agitator').meshes[0], 0)), baffles: (_, whole) => part(whole(), 'baffles').meshes.length, baffleWidth: (p) => { const q = part(p, 'baffles').meshes[0].positions; return widest(q) - least(q.map(radius)); } },
  'distillation-column': { ...upright, skirt: (p) => tangents(p)[0], trays: (p) => part(p, 'trays').meshes.length / 2, firstTray: above((p) => tray(p, 0)), spacing: (p) => { const n = part(p, 'trays').meshes.length / 2; for (let i = 2; i < n; i++) near(tray(p, i) - tray(p, i - 1), tray(p, 1) - tray(p, 0), 1e-9, 'equal spacing'); return tray(p, 1) - tray(p, 0); }, feed: above(face('feed', 1)), nozzle: stub('vapour', 0) },
  'flash-drum': { ...upright, legs: (p) => tangents(p)[0], feed: above(face('feed', 1)), nozzle: stub('vapour', 0), pad: (p) => long(of(part(p, 'pad').meshes[0], 1)), padDepth: (p) => tangents(p)[1] - of(part(p, 'pad').meshes[0], 1)[1] },
  'shell-and-tube-exchanger': { diameter: (p) => long(of(part(p, 'shell').meshes[0], 2)), length: (p) => long(of(part(p, 'shell').meshes[0], 0)), wall: (p) => { const q = part(p, 'shell').meshes[0].positions, y = middle(of({ positions: q }, 1)), r = q.map((v) => Math.hypot(v[1] - y, v[2])); return most(r) - least(r); }, tube: (p) => long(of(part(p, 'tubes').meshes[0], 2)), pitch: (p) => { const t = tubesAt(p), [a] = t; return least(t.slice(1).map((b) => Math.hypot(a[0] - b[0], a[1] - b[1]))); }, baffles: (p) => part(p, 'baffles').meshes.length,
    channel: (p) => { const q = part(p, 'channel-right').meshes[0].positions, y = middle(of(part(p, 'channel-right').meshes[0], 1)), r = q.map((v) => Math.hypot(v[1] - y, v[2])), R = most(r), x = q.filter((_, i) => r[i] > R * (1 - 1e-6)).map((v) => v[0]); return most(x) - least(x); }, saddles: (p) => { const m = part(p, 'saddles').meshes; return middle(of(m[5], 0)) - middle(of(m[1], 0)); }, axis: (p) => middle(of(part(p, 'shell').meshes[0], 1)), nozzle: stub('tubes-out', 0) },
  pipe: { diameter: (p) => long(of(part(p, 'first-run').meshes[0], 1)), wall: (p) => { const q = part(p, 'first-run').meshes[0].positions, y = middle(of({ positions: q }, 1)), r = q.map((v) => Math.hypot(v[1] - y, v[2])); return most(r) - least(r); }, axis: (p) => middle(of(part(p, 'first-run').meshes[0], 1)), run: face('end', 0), rise: (p) => middle(of(part(p, 'flanges').meshes[3], 1)) - middle(of(part(p, 'first-run').meshes[0], 1)), last: (p) => of(part(p, 'flanges').meshes[3], 2)[1],
    bend: (p) => { const [first] = part(p, 'riser').meshes[0].lines, [end] = part(p, 'flanges').meshes.slice(3); return middle(of(end, 0)) - middle(of({ positions: first.points }, 0)); }, flange: (p) => long(of(part(p, 'flanges').meshes[0], 2)), valve: (p) => middle(of(part(p, 'valve-body').meshes[0], 0)), face: (p) => long(of(part(p, 'valve-body').meshes[0], 0)) },
};
MEASURED.pipe.run = (p) => middle(of(part(p, 'flanges').meshes[3], 0));
/** Parts that are joined, or that pass through one another in the real piece. No other two may cross. */
const JOINED = {
  'stirred-tank': ['shell jacket', 'shell agitator', 'shell baffles', 'shell drive-mount', 'shell feed', 'shell vent', 'jacket jacket-in', 'jacket jacket-out', 'jacket outlet', 'jacket legs', 'agitator drive-mount', 'agitator drive', 'drive-mount drive'],
  'distillation-column': ['shell trays', 'shell feed', 'shell reflux', 'shell boilup', 'shell vapour', 'shell bottoms', 'shell skirt', 'bottoms skirt'],
  'flash-drum': ['shell pad', 'shell feed', 'shell vapour', 'shell liquid', 'shell legs'],
  'shell-and-tube-exchanger': ['shell baffles', 'shell tube-sheets', 'shell shell-in', 'shell shell-out', 'shell saddles', 'tubes baffles', 'tubes tube-sheets', 'channel-left tube-sheets', 'channel-right tube-sheets', 'channel-left tubes-in', 'channel-right tubes-out'],
  pipe: ['first-run flanges', 'first-run valve-body', 'riser flanges', 'riser valve-body', 'flanges valve-body', 'valve-body hand-wheel'],
};
const minus = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], times = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], by = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const limits = (points) => [0, 1, 2].map((k) => [least(points.map((p) => p[k])), most(points.map((p) => p[k]))]), apart = (a, b) => a.some(([l, h], k) => h < b[k][0] || b[k][1] < l), inside = (t, box) => !apart(limits(t), box);
/** Whether an edge of one mesh goes through a triangle of the other. */
function pierces(edges, faces) {
  for (const [a, b, c, box] of faces) { const u = minus(b, a), v = minus(c, a); for (const [p, q, own] of edges) {
    if (apart(own, box)) continue; const d = minus(q, p), h = times(d, v), det = by(u, h); if (Math.abs(det) < 1e-16) continue;
    const s = minus(p, a), i = by(s, h) / det, w = times(s, u), j = by(d, w) / det, t = by(v, w) / det; if (i > 1e-6 && j > 1e-6 && i + j < 1 - 1e-6 && t > 1e-6 && t < 1 - 1e-6) return true;
  } } return false;
}
const cornersOf = (m) => m.triangles.map((t) => t.map((i) => m.positions[i]));
function crossing(kind, piece) {
  const joined = new Set(JOINED[kind.id].flatMap((k) => [k, k.split(' ').reverse().join(' ')])), all = piece.parts.map((p) => ({ id: p.id, meshes: p.meshes.filter((m) => m.triangles.length).map((m) => ({ m, box: limits(m.positions) })) })), found = [];
  all.forEach((a, i) => all.slice(i + 1).forEach((b) => {
    if (joined.has(`${a.id} ${b.id}`)) return;
    if (a.meshes.some((x) => b.meshes.some((y) => {
      if (apart(x.box, y.box)) return false;
      const [f, g] = [cornersOf(x.m).filter((t) => inside(t, y.box)), cornersOf(y.m).filter((t) => inside(t, x.box))], edges = (l) => { const once = new Map(); for (const t of l) t.forEach((p, k) => { const q = t[(k + 1) % 3], a = p.join(), b = q.join(), id = a < b ? a + b : b + a; if (!once.has(id)) once.set(id, [p, q, limits([p, q])]); }); return [...once.values()]; }, faces = (l) => l.map((t) => [...t, limits(t)]);
      return pierces(edges(f), faces(g)) || pierces(edges(g), faces(f));
    }))) found.push(`${a.id} and ${b.id}`);
  })); return found;
}
/** A piece that the check accepts stands on the floor, its parts do not run into one another and every field measures what it says. */
function sound(kind, v, text) {
  const wrong = []; for (const cutaway of kind.cutaway ? [true, false] : [false]) {
    const piece = build(kind, v, { cutaway }), low = extent(piece.parts, 1)[0]; if (low < -1e-9) wrong.push(`${-low} m below the floor`); wrong.push(...crossing(kind, piece).map((x) => `${x} cross`));
    if (cutaway === kind.cutaway) for (const [id, measure] of Object.entries(MEASURED[kind.id])) { if ((id === 'spacing' && v.trays < 2) || (v[id] === 0 && id === 'baffles') || (id === 'baffleWidth' && !v.baffles)) continue; const m = measure(piece, () => build(kind, v)); if (!(Math.abs(m - v[id]) <= 1e-3 * v[id] + 2e-6)) wrong.push(`${id} measures ${m} and not ${v[id]}`); }
  }
  return wrong.length ? `${kind.id}, ${text}: ${[...new Set(wrong)].join('; ')}` : '';
}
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
  assert.deepEqual(Object.keys(MEASURED[kind.id]).sort(), kind.fields.map((f) => f.key).sort(), `${kind.id}: a field is not measured`);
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
for (const [id, change, field] of [
  // Found by a review: accepted before, with parts below the floor or through one another, or refused at the wrong field.
  ['stirred-tank', { jacketSpace: 0.8 }, 'legs'], ['stirred-tank', { jacketHeight: 0.001 }, 'jacketHeight'], ['shell-and-tube-exchanger', { saddles: 3.28 }, 'saddles'], ['flash-drum', { feed: 0.22 }, 'feed'], ['distillation-column', { height: 0.4, trays: 1, firstTray: 0.1 }, 'height'],
]) { const p = check(kind(id), { ...examples(kind(id)), ...change }); assert.deepEqual(p.map((x) => x.key), [field], `${id} ${JSON.stringify(change)}: ${JSON.stringify(p)}`); refused++; }
// The last accepted value of each field, on both sides, from the example and from other accepted pieces; and those pieces.
const only = process.env.KIND, clock = process.env.TIMES; let state = 7, tried = 0; const random = () => (state = (state * 48271) % 2147483647) / 2147483647, bad = [];
for (const k of EQUIPMENT) {
  if (only && k.id !== only) continue; const began = Date.now(), good = (v) => !check(k, v).length, starts = [examples(k)], round = (f, x) => (f.unit === 'count' ? Math.round(x) : x);
  for (let i = 0; i < 60000 && starts.length < 12; i++) { const s = 10 ** (random() * 2 - 1), v = Object.fromEntries(k.fields.map((f) => [f.key, round(f, f.example * (f.unit === 'm' ? s : 1) * 10 ** ((random() - 0.5) * 0.9))])); if (good(v)) starts.push(v); }
  assert.ok(starts.length > 9, `${k.id}: only ${starts.length} accepted pieces found`);
  starts.forEach((start, n) => {
    if (n) { bad.push(sound(k, start, JSON.stringify(start))); tried++; }
    for (const f of n < 2 ? k.fields : []) for (const end of [f.min, f.max]) {
      let a = start[f.key], b = end; if (good({ ...start, [f.key]: b })) a = b; else for (let i = 0; i < 40; i++) { const c = (a + b) / 2; if (f.unit === 'count' && Math.abs(a - b) <= 1) break; if (good({ ...start, [f.key]: round(f, c) })) a = round(f, c); else b = round(f, c); }
      const v = { ...start, [f.key]: a }; bad.push(sound(k, v, `${n ? JSON.stringify(start) : 'example'} with ${f.key} ${a}`)); tried++;
    }
  });
  if (clock) console.log(k.id, Date.now() - began, 'ms');
}
const wrong = bad.filter(Boolean); assert.equal(wrong.length, 0, `${wrong.length} of ${tried} accepted pieces are wrong:\n${wrong.slice(0, Number(process.env.SHOW ?? 12)).join('\n')}`);
for (const k of EQUIPMENT) {
  // A range that is written has two different ends.
  for (let i = 0; i < 3000; i++) { const v = Object.fromEntries(k.fields.map((f) => [f.key, Math.min(f.max, Math.max(f.min, (f.unit === 'count' ? Math.round : Number)(f.example * 10 ** ((random() - 0.5) * 2))))])); for (const p of check(k, v, (m) => `<${m}>`)) { const [, a, b] = /(?:between|from) <(.+?)>.*? (?:and|to) <(.+?)>/.exec(p.message) ?? []; assert.ok(a === undefined || Number(a) < Number(b), `${k.id} ${p.key}: ${p.message}`); assert.ok(!/<-|NaN|Infinity/.test(p.message), `${k.id} ${p.key}: ${p.message}`); } }
}
// The largest bundle still answers while a person types.
const heavy = build(kind('shell-and-tube-exchanger'), { ...examples(kind('shell-and-tube-exchanger')), tube: 0.019, pitch: 0.0245, baffles: 60 }, { cutaway: true }), segments = heavy.parts.reduce((s, p) => s + p.meshes.reduce((q, m) => q + drawn(m).edges.length / 15, 0), 0); assert.ok(segments < 260000, `${segments} lines in the largest exchanger`);
// Any accepted combination is drawn: sizes pushed together to small and large pieces.
for (const k of EQUIPMENT) for (const s of [0.1, 0.5, 2]) { const v = Object.fromEntries(k.fields.map((f) => [f.key, f.unit === 'm' ? examples(k)[f.key] * s : examples(k)[f.key]])); assert.deepEqual(check(k, v), [], `${k.id} at ${s}`); build(k, v, { cutaway: true }); }
console.log(`process-equipment-3d: ${EQUIPMENT.length} pieces, ${solids} solids, ${refused} refusals and ${tried} accepted pieces at their limits checked`);
