// Shapes, views, outlines, dimensions and vector lines, without a browser and without three.js.
import assert from 'node:assert/strict';
import { load } from '../load-module.mjs';
const M = load('modules/drawing-scene/mesh'), V = load('modules/drawing-scene/view'), D = load('modules/drawing-scene/dimensions'), S = load('modules/drawing-scene/scene'), G = load('modules/drawing-scene/svg'), T = load('modules/drawing-scene/style'), { dot } = load('modules/drawing-scene/vector');
const near = (a, b, e, text) => assert.ok(Math.abs(a - b) <= e, `${text}: ${a} and ${b}`);
const volume = (m) => m.triangles.reduce((s, [a, b, c]) => { const [p, q, r] = [a, b, c].map((i) => m.positions[i]); return s + (p[0] * (q[1] * r[2] - q[2] * r[1]) - p[1] * (q[0] * r[2] - q[2] * r[0]) + p[2] * (q[0] * r[1] - q[1] * r[0])) / 6; }, 0);
/** Every edge belongs to two triangles that run it in opposite senses: closed, and with one orientation. */
function closed(m, text) {
  const key = (p) => p.map((v) => Math.round(v * 1e6)).join(), seen = new Map();
  for (const t of m.triangles) for (let i = 0; i < 3; i++) { const a = key(m.positions[t[i]]), b = key(m.positions[t[(i + 1) % 3]]); if (a !== b) { seen.set(`${a}|${b}`, (seen.get(`${a}|${b}`) ?? 0) + 1); } }
  for (const [k, n] of seen) { const [a, b] = k.split('|'); assert.equal(seen.get(`${b}|${a}`) ?? 0, n, `${text}: an edge is open at ${k}`); }
}
// Volumes against the closed formulas; a polygon of n sides has the area n/2 sin(2 pi/n) r2.
const poly = (n) => (n / 2) * Math.sin((2 * Math.PI) / n);
const wall = (o) => M.shell([[2, 0], [2, 5]], [[1.5, 0], [1.5, 5]], o), head = M.dome(1, 0.5, 0, true, 40);
const solids = {
  cylinder: [M.cylinder(2, 0, 5), poly(72) * 20, 1e-9], ring: [M.tube(2, 1, 0, 3), poly(72) * 9, 1e-9], wall: [wall(), poly(72) * 1.75 * 5, 1e-9],
  'wall with a quarter out': [wall({ from: 0, to: 90, bottom: 1, top: 4 }), poly(72) * 1.75 * (5 - 0.75), 1e-9], 'opening over the seam of the angles': [wall({ from: 330, to: 30, bottom: -1, top: 9 }), poly(72) * 1.75 * 5 * (300 / 360), 1e-9],
  'elliptical head': [M.revolve([[0, 0], ...head]), (2 / 3) * Math.PI * 0.5, 3e-3], box: [M.box([1, 2, 3], [0.5, 1, 2]), 8, 1e-9],
  'plate with a hollow side': [M.plate([[0, 0], [4, 0], [4, 3], [2, 1], [0, 3]], [0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 2]), 16, 1e-9], 'plate the other way': [M.plate([[0, 0], [0, 3], [2, 1], [4, 3], [4, 0]], [0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, -2]), 16, 1e-9],
  'pipe with a bend': [M.pipe([[0, 0, 0], [3, 0, 0], [3, 4, 0]], 1, 0.2), poly(48) * 0.04 * (2 + 3 + Math.PI / 2), 1e-3], 'hollow pipe': [M.pipe([[0, 0, 0], [0, 0, 2]], 1, 0.2, 0.1), poly(48) * 0.03 * 2, 1e-9],
  'placed cylinder': [M.place(M.cylinder(1, 0, 2), [5, 1, 2], [1, 0, 1]), poly(72) * 2, 1e-9],
};
for (const [name, [mesh, expected, tolerance]] of Object.entries(solids)) { closed(mesh, name); near(volume(mesh), expected, tolerance, `volume of the ${name}`); }
assert.throws(() => M.shell([[1, 0], [1, 1]], [[0.9, 0]]), /same number/);
assert.ok(wall({ from: 0, to: 90, bottom: 1, top: 4 }).section.some(Boolean) && !wall().section.some(Boolean), 'only a cut has cut faces');

// A neck ends on the surface it joins.
const body = M.cylinder(1, 0, 4), neck = M.neck(body, [2, 2, 0], [1, 0, 0], 0.4, 0.3), roots = neck.positions.filter((p) => p[0] < 1.5);
assert.equal(roots.length, 72); for (const [x, , z] of roots) near(Math.hypot(x, z), 1, 1.5e-3, 'root of a neck');
near(M.cast(body, [5, 1, 0], [-1, 0, 0]), 4, 1e-9, 'ray'); assert.equal(M.cast(body, [5, 9, 0], [-1, 0, 0]), null);

// Isometric: the three axes are shortened alike, and the eye sees +x, +y and +z.
const iso = { target: [0, 0, 0], ...V.STANDARD_VIEWS.isometric, scale: 100, width: 800, height: 600 }, eye = V.basis(iso);
for (const axis of [[1, 0, 0], [0, 1, 0], [0, 0, 1]]) { const [x, y] = V.project(iso, eye, axis); near(Math.hypot(x - 400, y - 300) / 100, Math.sqrt(2 / 3), 1e-12, 'isometric axis'); assert.ok(dot(axis, eye.toward) > 0); }
for (const [azimuth, elevation] of [[45, 35], [0, 0], [90, 90], [200, -90], [310, 12]]) { const b = V.basis({ azimuth, elevation }); near(dot(b.right, b.up) ** 2 + dot(b.right, b.toward) ** 2 + dot(b.up, b.toward) ** 2, 0, 1e-24, 'square axes'); near(dot([b.right[1] * b.up[2] - b.right[2] * b.up[1], b.right[2] * b.up[0] - b.right[0] * b.up[2], b.right[0] * b.up[1] - b.right[1] * b.up[0]], b.toward), 1, 1e-12, 'right-handed'); }
assert.deepEqual(V.project({ ...iso, ...V.STANDARD_VIEWS.front }, V.basis(V.STANDARD_VIEWS.front), [1, 1, 0]).map(Math.round), [500, 200]);
const zoomed = V.zoom(iso, 3, [120, 80]), fixed = [0.3, 0.7, -0.2], pinned = V.pan(iso, 120 - V.project(iso, eye, fixed)[0], 80 - V.project(iso, eye, fixed)[1]);
V.project(pinned, eye, fixed).forEach((v, i) => near(v, [120, 80][i], 1e-9, 'moving the paper')); V.project(V.zoom(pinned, 3, [120, 80]), eye, fixed).forEach((v, i) => near(v, [120, 80][i], 1e-9, 'the point under the pointer stays')); assert.ok(zoomed.scale === 300);
const fitted = V.fit(iso, body.positions, { left: 100, right: 40, top: 30, bottom: 60 }), pts = body.positions.map((p) => V.project(fitted, eye, p));
assert.ok(Math.min(...pts.map((p) => p[0])) >= 99.9 && Math.max(...pts.map((p) => p[0])) <= 760.1 && Math.min(...pts.map((p) => p[1])) >= 29.9 && Math.max(...pts.map((p) => p[1])) <= 540.1, 'fits inside the margins');

// Outline of a cylinder: two lines along its sides, at its radius, from every side.
const { edges } = M.drawn(M.cylinder(1, 0, 4)), rows = Array.from({ length: edges.length / M.EDGE }, (_, i) => edges.slice(i * M.EDGE, (i + 1) * M.EDGE));
for (let azimuth = 1; azimuth < 360; azimuth += 23) {
  const b = V.basis({ azimuth, elevation: 30 }), lines = rows.filter((e) => e[12] === M.SMOOTH && S.drawnAs(e[12], e.slice(6, 9), e.slice(9, 12), b.toward) === 3);
  assert.equal(lines.length, 2, `outline at ${azimuth}`); const x = lines.map((e) => dot(e.slice(0, 3), b.right)).sort((p, q) => p - q); near(x[0], -1, 2e-3, 'left side'); near(x[1], 1, 2e-3, 'right side');
}
assert.equal(rows.filter((e) => e[12] === M.CREASE).length, 144, 'the two rims are always lines');
assert.equal(M.drawn(M.box([0, 0, 0], [1, 1, 1])).edges.length / M.EDGE, 12, 'a box has twelve edges: the diagonals of its faces are not lines');

// Dimensions from every side: finite, upright, never mirrored, and none on a plane seen from its edge.
const measure = (t, s) => t.length * s * 0.56, mm = (m) => String(Math.round(m * 1000)), dims = [
  { id: 'h', name: 'Height', value: 4, kind: 'linear', places: [[1, 0, 0], [0, 0, 1], [-1, 0, 0], [0, 0, -1]].map((d) => ({ from: [d[0], 0, d[2]], to: [d[0], 4, d[2]], away: d })) },
  { id: 'c', name: 'Centres', value: 0.1, kind: 'centers', places: [{ from: [0, 0, 1], to: [0.1, 0, 1], away: [0, 0, 1] }] }, { id: 'd', name: 'Diameter', value: 2, kind: 'leader-diameter', center: [0, 4, 0], normal: [0, 1, 0], towards: [[1, 0, 0], [0, 0, 1], [-1, 0, 0]] }, { id: 'r', name: 'Radius', value: 0.5, kind: 'radius', center: [0, 2, 0], normal: [0, 0, 1], towards: [[1, 0, 0], [0, 1, 0]] },
];
const at = (azimuth, elevation) => D.layout(V.fit({ ...iso, azimuth, elevation }, body.positions, { left: 80, right: 80, top: 80, bottom: 80 }), dims, [{ from: [0, 0, 0], to: [0, 4, 0] }], T.DRAWING, mm, measure);
let written = 0;
for (let a = 0; a < 360; a += 15) for (let e = -90; e <= 90; e += 15) for (const m of at(a, e)) {
  const numbers = m.type === 'text' ? [...m.at, ...m.x, ...m.y] : m.points.flat(); assert.ok(numbers.every(Number.isFinite), `${m.id} at ${a}, ${e}`);
  if (m.type === 'text') { written++; assert.ok(m.x[0] * m.y[1] - m.x[1] * m.y[0] > 0.55, `mirrored or crushed: ${m.id} at ${a}, ${e}`); assert.ok(m.x[0] > -0.03, `backwards: ${m.id} at ${a}, ${e}`); }
}
assert.ok(written > 600);
const texts = (marks) => marks.filter((m) => m.type === 'text').map((m) => m.text).sort();
assert.deepEqual(texts(at(45, V.ISOMETRIC)), ['100 (C to C)', '4000', 'R500', 'Ø2000']);
assert.deepEqual(texts(at(90, 0)), ['4000', 'R500'], 'from the front the circles and lines on horizontal planes are hidden'); assert.ok(!texts(at(90, 90)).includes('4000'), 'from above a height is not written');
const tall = at(45, V.ISOMETRIC).filter((m) => m.type === 'arrow' && m.id === 'h').map((m) => m.points[0]); near(Math.hypot(tall[0][0] - tall[1][0], tall[0][1] - tall[1][1]) / V.fit(iso, body.positions, { left: 80, right: 80, top: 80, bottom: 80 }).scale, 4 * Math.sqrt(2 / 3), 1e-9, 'the arrows span the dimension');
const word = at(45, V.ISOMETRIC).find((m) => m.type === 'text' && m.id === 'h'); assert.equal(D.dimensionAt(at(45, V.ISOMETRIC), [word.at[0], word.at[1] - 3]), 'h'); assert.equal(D.dimensionAt(at(45, V.ISOMETRIC), [1, 1]), null);
assert.equal(texts(D.layout(iso, [{ ...dims[2], seenFrom: [-1, 0, -1] }], [], T.DRAWING, mm, measure)).length, 0, 'an inner part seen from behind has no dimension');
assert.match(D.toSvg(at(45, V.ISOMETRIC), 'Arial'), /<text transform="matrix\(/); assert.ok(!/NaN|undefined/.test(D.toSvg(at(45, V.ISOMETRIC), 'Arial')));

// Vector lines: pieces that touch become one path, hidden lines are left out, and a moved object moves its lines.
assert.deepEqual(G.join([[[0, 0], [1, 0]], [[2, 0], [1, 0]], [[5, 5], [6, 6]]]).map((l) => l.length), [3, 2]);
const object = { id: 'b', name: 'Box', position: [2, 0, 1], turn: 90, parts: [{ id: 'p', name: 'P', meshes: [M.box([0, 1, 0], [1, 1, 1])] }] }, open = { width: 800, height: 600, ratio: 1, at: () => -Infinity }, total = (r) => Object.values(r).flat().reduce((s, l) => s + l.slice(1).reduce((q, p, i) => q + Math.hypot(p[0] - l[i][0], p[1] - l[i][1]), 0), 0);
near(total(G.visibleLines([object], iso, open)), 9 * 200 * Math.sqrt(2 / 3), 1e-6, 'nine edges of a box face the eye'); assert.equal(total(G.visibleLines([object], iso, { ...open, at: () => 1e9 })), 0, 'nothing is drawn behind a wall');
[2, 0, 1].forEach((v, i) => near(S.toWorld(object, [0, 0, 0])[i], v, 1e-12, 'position')); [2, 0, 2].forEach((v, i) => near(S.toWorld(object, [1, 0, 0])[i], v, 1e-12, 'turned from +x to +z'));

// A style is data and names every colour that the drawing reads.
for (const s of Object.values(T.STYLES)) for (const c of [s.background, ...Object.values(s.surface.tones), s.surface.section, s.lines.color, s.dimensions.color, s.dimensions.text, s.centerLines.color, s.selection.surface, s.selection.line]) assert.match(c, /^#[0-9a-f]{6}$/);
const contrast = (a, b) => { const l = [a, b].map((h) => { const [r, g, k] = T.rgb(h).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * k; }).sort((p, q) => q - p); return (l[0] + 0.05) / (l[1] + 0.05); };
for (const s of Object.values(T.STYLES)) assert.ok(contrast(s.dimensions.text, s.background) >= 4.5, `${s.name}: the dimensions can be read`);
console.log(`drawing-scene: ${Object.keys(solids).length} solids, ${written} dimension texts and the outlines checked`);
