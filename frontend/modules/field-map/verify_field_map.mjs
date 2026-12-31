// Limits, colours, contour lines and cells of a field, and drawings rendered without a browser.
import assert from 'node:assert/strict';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { load } from '../load-module.mjs';
const { cellAt, centres, colour, contours, labelPlaces, levels, limits, plotSize, range } = load('modules/field-map/field'), Map_ = load('modules/field-map/index').default;
assert.deepEqual(range([[1, null], [NaN, -3], [Infinity, 2]]), [-3, 2]); assert.equal(range([[null]]), null);
assert.deepEqual(limits([-1, 4], 'diverging'), [-4, 4]); assert.deepEqual(colour(0, [-4, 4], 'diverging'), [239, 239, 239], 'zero is neutral');
assert.deepEqual(colour(0, [0, 1], 'sequential'), [0xcc, 0xe3, 0xfd]); assert.deepEqual(colour(1, [0, 1], 'sequential'), [0x0e, 0x3d, 0x7e]); assert.ok(colour(5, [5, 5], 'sequential').every(Number.isInteger));
let last = 1e9; for (let k = 0; k <= 50; k++) { const [r, g, b] = colour(k, [0, 50], 'sequential'), light = 0.2126 * r + 0.7152 * g + 0.0722 * b; assert.ok(light <= last + 1e-9, 'a larger value is never lighter'); last = light; }
assert.deepEqual(levels(300, 400, 5), [320, 340, 360, 380]); assert.deepEqual(levels(5, 5, 5), []); assert.deepEqual(levels(300, 300 + 1e-10, 5), [], 'round-off has no contours'); assert.deepEqual(levels(0, 1, 0), []);
for (const [a, b] of [[-3, 7], [1e-9, 5e-9], [299.99, 300.01], [-1e6, 1e6]]) { const l = levels(a, b, 8); assert.ok(l.length >= 3 && l.length <= 10 && l.every((v) => v > a && v < b), `${a}..${b}: ${l}`); }
// A plane has straight, exact contours, on an uneven mesh too.
const ex = [0, 0.1, 0.3, 0.7, 1], ey = [0, 0.5, 0.6, 1], x = centres(ex), y = centres(ey), plane = x.map((a) => y.map((b) => 2 * a - b));
for (const { level, segments } of contours(x, y, plane, levels(...range(plane), 6))) { assert.ok(segments.length > 0); for (const p of segments.flat()) assert.ok(Math.abs(2 * p[0] - p[1] - level) < 1e-12); }
assert.equal(contours([0, 1], [0, 1], [[0, 1], [1, 0]], [0.5])[0].segments.length, 2, 'a saddle has two lines'); assert.equal(contours([0, 1], [0, 1], [[0, 1], [null, 0]], [0.5])[0].segments.length, 0);
assert.deepEqual([-0.1, 0, 0.1, 0.65, 1, 1.1].map((v) => cellAt(ex, v)), [null, 0, 1, 2, 3, null]);
assert.deepEqual(plotSize([0, 2], [0, 1], 600, 90, 520), { width: 600, height: 300, toScale: true }); assert.equal(plotSize([0, 100], [0, 1], 600, 90, 520).toScale, false); assert.deepEqual(plotSize([0, 1], [0, 2], 600, 90, 520), { width: 260, height: 520, toScale: true }); assert.equal(plotSize([0, 1], [0, 50], 600, 90, 520).toScale, false);
const lines = contours(x, y, plane, levels(...range(plane), 12)), placed = labelPlaces(lines, (p) => [p[0] * 600, p[1] * 400], [600, 400]);
assert.ok(placed.length > 2); placed.forEach((a, i) => placed.slice(i + 1).forEach((b) => assert.ok(Math.hypot(a.place[0] - b.place[0], 1.6 * (a.place[1] - b.place[1])) >= 46, 'the texts do not touch')));
const props = { label: 'Temperature', unit: 'K', x: { label: 'x, m', edges: ex }, y: { label: 'y, m', edges: ey } };
const html = renderToStaticMarkup(createElement(Map_, { ...props, values: plane, cut: { along: 'x', at: 0.25 } }));
assert.match(html, /aria-label="Temperature, K"/); assert.match(html, /<canvas/); assert.match(html, /linearGradient/); assert.doesNotMatch(html, /NaN|Infinity|undefined/);
for (const values of [x.map(() => y.map(() => 300)), x.map(() => y.map(() => null)), [[1]]]) assert.doesNotMatch(renderToStaticMarkup(createElement(Map_, { ...props, ...(values.length === 1 ? { x: { label: 'x', edges: [0, 1] }, y: { label: 'y', edges: [0, 1] } } : {}), values })), /NaN|Infinity/);
console.log('field-map: limits, colours, contours, cells, labels and drawings verified');
