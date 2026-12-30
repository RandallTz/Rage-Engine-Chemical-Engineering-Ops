import assert from 'node:assert/strict';
import { load } from '../load-module.mjs';
const { isTextEditing, pageLeftBy, createHolder } = load('modules/unsaved-changes');
const el = (tagName, type) => ({ tagName, type, isContentEditable: false });
for (const t of ['text', 'search', 'number', undefined]) assert.equal(isTextEditing(el('INPUT', t)), true, t);
for (const t of ['radio', 'checkbox', 'button', 'file', 'range']) assert.equal(isTextEditing(el('INPUT', t)), false, t);
assert.equal(isTextEditing(el('TEXTAREA')), true); assert.equal(isTextEditing(el('SELECT')), false); assert.equal(isTextEditing(el('DIV')), false); assert.equal(isTextEditing({ ...el('DIV'), isContentEditable: true }), true); assert.equal(isTextEditing(null), false);

const here = 'http://site.test/plants/p1?phase=plant';
const click = (href, more = {}, link = {}) => pageLeftBy({ button: 0, ctrlKey: false, metaKey: false, shiftKey: false, altKey: false, defaultPrevented: false, target: { closest: () => ({ href, target: '', hasAttribute: () => false, ...link }) }, ...more }, here);
assert.equal(click('http://site.test/plants'), '/plants'); assert.equal(click('http://site.test/models?a=1#b'), '/models?a=1#b');
assert.equal(click(`${here}#workspace`), null, 'the same page'); assert.equal(click('http://other.test/'), null, 'the browser asks about other sites');
for (const more of [{ ctrlKey: true }, { button: 1 }, { shiftKey: true }, { metaKey: true }, { defaultPrevented: true }, { target: { closest: () => null } }]) assert.equal(click('http://site.test/plants', more), null, JSON.stringify(more));
assert.equal(click('http://site.test/x', {}, { target: '_blank' }), null); assert.equal(click('http://site.test/x', {}, { hasAttribute: () => true }), null);

const heard = new Map(); globalThis.window = { addEventListener: (n, f) => heard.set(n, f), removeEventListener: (n) => heard.delete(n) };
const holder = createHolder(); let calls = 0; const stop = holder.subscribe(() => calls++);
assert.equal(holder.get('constructor'), null); holder.hold('constructor', 1); holder.hold('b', 2); holder.hold('b', 3); assert.equal(holder.get('constructor'), 1); assert.equal(holder.get('b'), 3); assert.equal(holder.list().length, 2); assert.equal(holder.list(), holder.list());
let asked = 0; heard.get('beforeunload')({ preventDefault: () => asked++ }); assert.equal(asked, 1);
holder.release('none'); assert.equal(calls, 3); holder.release('constructor'); assert.ok(heard.has('beforeunload')); holder.release('b'); assert.ok(!heard.has('beforeunload'), 'nothing is held: the browser does not ask'); stop();
console.log('unsaved-changes: all checks passed');
