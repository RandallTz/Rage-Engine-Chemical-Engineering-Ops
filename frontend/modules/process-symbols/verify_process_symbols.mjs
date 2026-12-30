import assert from 'node:assert/strict';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { load } from '../load-module.mjs';
const { PROCESS_SYMBOLS, ProcessSymbol } = load('modules/process-symbols');
const drawings = new Set();
for (const [name, s] of Object.entries(PROCESS_SYMBOLS)) {
  for (const [id, a] of Object.entries(s.anchors)) {
    assert.ok(a.x >= 0 && a.x <= s.width && a.y >= 0 && a.y <= s.height, `${name}.${id} is outside its drawing`);
    assert.ok(id.startsWith(a.side), `${name}.${id} faces ${a.side}`);
  }
  const html = renderToStaticMarkup(createElement(ProcessSymbol, { name }));
  assert.match(html, /aria-hidden="true"/); assert.ok(!/NaN|undefined/.test(html), name); drawings.add(html);
  const fitted = renderToStaticMarkup(createElement(ProcessSymbol, { name, fit: 20 })), [, w, h] = fitted.match(/width="([\d.]+)" height="([\d.]+)"/).map(Number);
  assert.ok(Math.abs(Math.max(w, h) - 20) < 1e-9, name);
}
assert.equal(drawings.size, Object.keys(PROCESS_SYMBOLS).length, 'every symbol has its own drawing');
console.log(`process-symbols: ${drawings.size} symbols checked`);
