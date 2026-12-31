// Server rendering of a diagram that has nothing to do with chemistry; the gestures are used in verify_plants_screen.mjs.
import assert from 'node:assert/strict';
import { createElement as h } from 'react';
import { renderToString } from 'react-dom/server';
import { load } from '../load-module.mjs';
const { BlockDiagram, setDiagramItem } = load('modules/block-diagram');
const port = (id, direction, x) => ({ id, direction, side: direction === 'in' ? 'left' : 'right', x, y: 20, label: `Port ${id}` });
const node = (id, x) => ({ id, position: [x, 0], width: 100, height: 40, label: `Room ${id}`, content: h('b', null, id), canEnter: true, ports: [port('in', 'in', 0), port('out', 'out', 100)] });
const base = { label: 'House', path: [{ id: null, label: 'House' }, { id: 'floor', label: 'Floor 1' }], selection: ['b'], onSelect() {} };
const html = renderToString(h(BlockDiagram, { ...base, nodes: [node('a', 0), node('b', 200)], edges: [{ id: 'door', from: { node: 'a', port: 'out' }, to: { node: 'b', port: 'in' }, label: 'Door' }], onLeave() {} }));
for (const text of ['aria-label="House"', '<button type="button">House</button>', 'aria-current="location">Floor 1', 'aria-label="Room a"', 'title="Port out"', 'aria-label="Zoom in"']) assert.ok(html.includes(text), text);
const empty = renderToString(h(BlockDiagram, { ...base, selection: [], nodes: [], edges: [], empty: h('p', null, 'Nothing here') })); assert.ok(empty.includes('Nothing here'));
const inherited = renderToString(h(BlockDiagram, { ...base, selection: [], nodes: [node('constructor', 0), node('toString', 200)], edges: [] })); assert.ok(inherited.includes('aria-label="Room constructor"') && inherited.includes('translate(200px,0px)'), 'identities that every object inherits');
const stored = {}; const event = { dataTransfer: { setData: (k, v) => { stored[k] = v; } } }; setDiagramItem(event, 'chair');
assert.deepEqual(Object.values(stored), ['chair']); assert.equal(event.dataTransfer.effectAllowed, 'copy');
// A line that goes back between two nodes at one height goes below them and never over the line that goes forward.
const { returns, returnPath, extent, FIRST_LANE, LANE } = load('modules/block-diagram/returns');
const go = (id, from, to) => ({ id, from: { node: from, port: 'out' }, to: { node: to, port: 'in' } }), at = (id, x, y) => ({ ...node(id, x), position: [x, y] });
const row = [at('a', 0, 0), at('b', 200, 0), at('c', 400, 0)], lanes = returns(row, [go('on', 'a', 'b'), go('far', 'c', 'a'), go('near', 'b', 'a')]);
assert.deepEqual([...lanes.keys()].sort(), ['far', 'near']); assert.equal(lanes.get('near').low, 40 + FIRST_LANE); assert.equal(lanes.get('far').low, 40 + FIRST_LANE + LANE, 'the longer one outside'); assert.ok(lanes.get('far').left < lanes.get('near').left && lanes.get('far').right > lanes.get('near').right);
const all = extent(row, lanes); assert.ok(all.y === 0 && all.height > 40 + FIRST_LANE + LANE && all.x === lanes.get('far').left && all.x + all.width === lanes.get('far').right, 'the lanes are part of the drawing'); assert.deepEqual(extent(row, new Map()), { x: 0, y: 0, width: 500, height: 40 });
assert.equal(returns([at('a', 0, 200), at('b', 200, 0)], [go('free', 'b', 'a')]).size, 0, 'nothing in its way: the ordinary line'); assert.equal(returns([at('a', 0, 200), at('b', 200, 0), at('c', 100, 100)], [go('over', 'b', 'a')]).size, 1, 'another node in its way');
assert.equal(returns([at('a', 0, 0)], [go('self', 'a', 'a')]).size, 1); assert.equal(returns(row, [go('lost', 'c', 'nobody')]).size, 0);
const [line, , labelY] = returnPath(300, 20, 0, 20, lanes.get('near')); assert.ok(line.startsWith('M300,20 H') && line.endsWith('H0') && line.includes(`,${lanes.get('near').low}`)); assert.equal(labelY, lanes.get('near').low); assert.ok(!/NaN|undefined/.test(line));
// The parts that go down and up keep clear of a node placed beside them, on either side, and of each other.
const apart = (nodes, { low, left, right }, a, b) => { for (const n of nodes) for (const [x, end] of [[right, a], [left, b]]) assert.ok(x <= n.position[0] || x >= n.position[0] + n.width || end[1] >= n.position[1] + n.height || low <= n.position[1], `the line at ${x} lies over ${n.id}`); };
for (const x of [305, 310, 320, 330, 260]) { const nodes = [at('a', 0, 0), at('b', 200, 0), at('low', x, 70)], line = returns(nodes, [go('back', 'b', 'a')]).get('back'); apart(nodes, line, [300, 20], [0, 20]); assert.ok(line.right > 300); }
for (const x of [-105, -110, -130]) { const nodes = [at('a', 0, 0), at('b', 200, 0), at('low', x, 70)]; apart(nodes, returns(nodes, [go('back', 'b', 'a')]).get('back'), [300, 20], [0, 20]); }
{ const nodes = [at('a', 0, 200), at('b', 200, 0), at('low', 310, 50)]; assert.equal(returns(nodes, [go('back', 'b', 'a')]).size, 1, 'the ordinary line would lie over it'); }
const drawnBack = renderToString(h(BlockDiagram, { ...base, selection: [], nodes: row, edges: [go('near', 'b', 'a')] })); assert.ok(drawnBack.includes('Room c'));
// Cards: the nearest free place, never over a node or another card, and off the lines when there is room.
const { placeCards, corners, crosses, nearest } = load('modules/block-diagram/cards');
assert.deepEqual(corners('M0,0 L10,0 Q12,0 12,2 V40 H-5.5'), [[0, 0], [10, 0], [12, 2], [12, 40], [-5.5, 40]]);
assert.ok(crosses([0, 5], [20, 5], { x: 5, y: 0, width: 5, height: 10 }) && !crosses([0, 11], [20, 11], { x: 5, y: 0, width: 5, height: 10 }) && !crosses([0, 5], [4, 5], { x: 5, y: 0, width: 5, height: 10 }));
{ const solid = [0, 200, 400, 600].map((x) => ({ x, y: 0, width: 100, height: 60 })), way = [[0, 30], [700, 30]], wishes = [150, 350, 550].map((x, i) => ({ id: `c${i}`, at: [x, 30], width: 170, height: 90 })), found = [...placeCards(wishes, solid, [way]).values()], over = (a, b) => a.x < b.x + b.width && a.x + a.width > b.x && a.y < b.y + b.height && a.y + a.height > b.y;
  assert.equal(found.length, 3); found.forEach((r, i) => { assert.ok(!solid.some((s) => over(r, s)) && !found.some((o, j) => i !== j && over(r, o)) && !crosses(...way, r), `card ${i}`); const end = nearest(r, wishes[i].at); assert.ok(Math.hypot(end[0] - wishes[i].at[0], end[1] - 30) < 140, 'near its line'); });
  const full = placeCards(wishes.slice(0, 1), [{ x: -2000, y: -2000, width: 4000, height: 4000 }], []).get('c0'); assert.ok(full.y >= 2000, 'without room it goes below everything'); }
const carded = renderToString(h(BlockDiagram, { ...base, selection: [], nodes: [node('a', 0), node('b', 200)], edges: [{ ...go('door', 'a', 'b'), card: { width: 80, height: 30, content: h('i', null, 'Said') } }] })); assert.ok(carded.includes('Room a'));
console.log('block-diagram: all checks passed');
