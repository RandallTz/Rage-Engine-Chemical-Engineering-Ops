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
const { returns, returnPath, below, FIRST_LANE, LANE } = load('modules/block-diagram/returns');
const go = (id, from, to) => ({ id, from: { node: from, port: 'out' }, to: { node: to, port: 'in' } }), at = (id, x, y) => ({ ...node(id, x), position: [x, y] });
const row = [at('a', 0, 0), at('b', 200, 0), at('c', 400, 0)], lanes = returns(row, [go('on', 'a', 'b'), go('far', 'c', 'a'), go('near', 'b', 'a')]);
assert.deepEqual([...lanes.keys()].sort(), ['far', 'near']); assert.equal(lanes.get('near').low, 40 + FIRST_LANE); assert.equal(lanes.get('far').low, 40 + FIRST_LANE + LANE, 'the longer one outside'); assert.ok(lanes.get('far').reach > lanes.get('near').reach); assert.ok(below(row, lanes) > FIRST_LANE + LANE);
assert.equal(returns([at('a', 0, 200), at('b', 200, 0)], [go('free', 'b', 'a')]).size, 0, 'nothing in its way: the ordinary line'); assert.equal(returns([at('a', 0, 200), at('b', 200, 0), at('c', 100, 100)], [go('over', 'b', 'a')]).size, 1, 'another node in its way');
assert.equal(returns([at('a', 0, 0)], [go('self', 'a', 'a')]).size, 1); assert.equal(returns(row, [go('lost', 'c', 'nobody')]).size, 0);
const [line, , labelY] = returnPath(300, 20, 0, 20, lanes.get('near')); assert.ok(line.startsWith('M300,20 H') && line.endsWith('H0') && line.includes(`,${lanes.get('near').low}`)); assert.equal(labelY, lanes.get('near').low); assert.ok(!/NaN|undefined/.test(line));
const drawnBack = renderToString(h(BlockDiagram, { ...base, selection: [], nodes: row, edges: [go('near', 'b', 'a')] })); assert.ok(drawnBack.includes('Room c'));
console.log('block-diagram: all checks passed');
