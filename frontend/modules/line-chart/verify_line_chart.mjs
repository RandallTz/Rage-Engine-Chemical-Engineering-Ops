// Limits, ticks, gaps and reading of the points, and one drawing rendered without a browser.
import assert from 'node:assert/strict';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { load } from '../load-module.mjs';
const { extent, nearest, path, step, ticks, values } = load('modules/line-chart/scale'), Chart = load('modules/line-chart/index').default;
assert.deepEqual(ticks(0, 1), [0, 0.2, 0.4, 0.6, 0.8, 1]); assert.deepEqual(ticks(351.2, 373.2), [350, 355, 360, 365, 370, 375]);
for (const [a, b] of [[5, 5], [0, 0], [-3, -3], [1e-9, 3e-9], [101325, 101325.0000001], [-2, 7], [9, 1], [1e12, 5e12]]) { const t = ticks(a, b); assert.ok(t.length >= 2 && t.length < 14 && t[0] <= Math.min(a, b) && t.at(-1) >= Math.max(a, b), `${a}..${b}: ${t}`); for (let i = 1; i < t.length; i++) assert.ok(t[i] > t[i - 1]); }
assert.deepEqual(ticks(NaN, NaN), [0, 1]); assert.ok(extent([]).every(Number.isNaN)); assert.deepEqual(extent([3, 1, 2]), [1, 3]);
const same = (p) => p, series = [{ id: 'a', label: 'A', points: [[0, 0], null, [2, 2], [3, 3]] }, { id: 'b', label: 'B', points: [[0, 5]] }];
assert.equal(path(series[0].points, same), 'M0.00 0.00M2.00 2.00L3.00 3.00', 'a gap is not joined'); assert.deepEqual(values(series, [{ x: 9, y: 8, label: 'm' }], 1), [0, 2, 3, 5, 8]);
assert.deepEqual(nearest(series, same, [2.2, 2]), { series: 0, index: 2 }); assert.deepEqual(nearest(series, same, [0, 4.5]), { series: 1, index: 0 }); assert.equal(nearest([], same, [0, 0]), null);
assert.deepEqual(step(series, null, 1), { series: 0, index: 0 }); assert.deepEqual(step(series, { series: 0, index: 0 }, 1), { series: 0, index: 2 }, 'over the gap'); assert.deepEqual(step(series, { series: 0, index: 3 }, 1), { series: 0, index: 3 }, 'the end stays'); assert.deepEqual(step(series, null, -1), { series: 0, index: 3 }); assert.equal(step([], null, 1), null);
const html = renderToStaticMarkup(createElement(Chart, { label: 'Test', x: { label: 'x' }, y: { label: 'y' }, series: [...series, { id: 'c', label: 'Empty', points: [] }], marks: [{ x: 1, y: 1, label: 'Here' }] }));
assert.match(html, /aria-label="Test"/); assert.match(html, />Here</); assert.doesNotMatch(html, /NaN|Infinity/);
assert.doesNotMatch(renderToStaticMarkup(createElement(Chart, { label: 'None', x: { label: 'x' }, y: { label: 'y' }, series: [] })), /NaN|Infinity/);
// A value that is not finite is a gap everywhere: limits, line, marks, pointer and keys.
const broken = [{ id: 'a', label: 'A', marks: true, points: [[NaN, 1], [0, 0], [1, Infinity], [2, 2], [900, NaN]] }]; assert.equal(path(broken[0].points, same), 'M0.00 0.00M2.00 2.00'); assert.deepEqual(values(broken, [{ x: 700, y: NaN, label: 'm' }], 0), [0, 2]);
assert.deepEqual(nearest(broken, same, [900, 1]), { series: 0, index: 3 }); assert.deepEqual(step(broken, null, 1), { series: 0, index: 1 }); assert.deepEqual(step(broken, { series: 0, index: 1 }, 1), { series: 0, index: 3 }); assert.deepEqual(step(broken, { series: 0, index: 3 }, 1), { series: 0, index: 3 });
const drawn = renderToStaticMarkup(createElement(Chart, { label: 'Broken', x: { label: 'x' }, y: { label: 'y' }, series: broken, marks: [{ x: NaN, y: 1, label: 'Nowhere' }] })); assert.doesNotMatch(drawn, /NaN|Infinity|Nowhere/); assert.equal(drawn.match(/<circle/g).length, 2);
console.log('line-chart: ticks, gaps, reading and drawing');
