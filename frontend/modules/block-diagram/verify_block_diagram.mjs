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
console.log('block-diagram: all checks passed');
