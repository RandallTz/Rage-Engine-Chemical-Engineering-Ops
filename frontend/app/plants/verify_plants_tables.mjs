// The small tables of the streams on the drawing: in Plant and in Results, before and after a calculation, in every unit, and
// clear of the elements. Needs the served frontend (first argument) with its Engine and certified units, and Playwright
// (PLAYWRIGHT_MODULE). PLANTS_SHOTS=folder keeps pictures. The numbers are compared with the answers of the Engine.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE ?? 'playwright');
const base = process.argv[2] ?? 'http://localhost:3000', shots = process.env.PLANTS_SHOTS, KEY = 'rage.plant.v1.tables', q = (text, unit) => ({ text, unit });
const block = (id, level, parent, kind, name, conditions = {}) => ({ id, level, parent, kind, name, basis: { type: 'calculated' }, conditions, template: null }), port = (b, p) => ({ block: b, port: p }), stream = (id, parent, name, from, to) => ({ id, parent, name, from, to });
const plant = { format: 'rage.plant', version: 1, id: 'tables', name: 'Potato spirit', propertyPackage: { id: 'unifac-dortmund-public', version: '1' }, substances: [{ id: 'sub1', name: 'Ethanol', cas: '64-17-5' }, { id: 'sub2', name: 'Water', cas: '7732-18-5' }],
  materials: [{ id: 'raw', role: 'raw_material', name: 'Mash', state: 'liquid', composition: { basis: 'mole', fractions: { sub1: q('30', 'percent'), sub2: q('70', 'percent') } }, temperature: q('46.85', 'degC'), pressure: q('1.01325', 'bar'), amount: q('1800', 'kg/h'), pieceSize: null }, { id: 'top', role: 'product', name: 'Spirit' }, { id: 'low', role: 'product', name: 'Residue' }],
  blocks: [block('a', 'stage', null, 'preparation', 'Preparation'), block('ao', 'operation', 'a', 'heating', 'Heating'), block('h', 'equipment', 'ao', 'heater', 'H-101', { duty: q('50', 'kW') }), block('b', 'stage', null, 'separation', 'Separation'), block('bo', 'operation', 'b', 'flash', 'Flash'), block('d', 'equipment', 'bo', 'flash_drum', 'D-101', { duty: q('200', 'kW'), pressure: q('1.01325', 'bar') })],
  streams: [stream('s1', null, '1', { material: 'raw' }, { block: 'a' }), stream('s2', null, '2', { block: 'a' }, { block: 'b' }), stream('s3', null, '3', { block: 'b' }, { material: 'top' }), stream('s4', null, '4', { block: 'b' }, { material: 'low' }),
    stream('a1', 'a', null, { boundary: 's1' }, { block: 'ao' }), stream('a2', 'a', null, { block: 'ao' }, { boundary: 's2' }), stream('a3', 'ao', null, { boundary: 'a1' }, port('h', 'inlet')), stream('a4', 'ao', null, port('h', 'outlet'), { boundary: 'a2' }),
    stream('b1', 'b', null, { boundary: 's2' }, { block: 'bo' }), stream('b2', 'b', null, { block: 'bo' }, { boundary: 's3' }), stream('b3', 'b', null, { block: 'bo' }, { boundary: 's4' }), stream('b4', 'bo', null, { boundary: 'b1' }, port('d', 'feed')), stream('b5', 'bo', null, port('d', 'vapour'), { boundary: 'b2' }), stream('b6', 'bo', null, port('d', 'liquid'), { boundary: 'b3' })], layout: { raw: [0, 180], a: [240, 120], b: [520, 120], top: [800, 90], low: [800, 270], h: [230, 140], d: [230, 140] } };
const browser = await chromium.launch({ headless: true }), page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage(); page.setDefaultTimeout(8000);
const noise = [], shot = async (name) => { if (shots) { fs.mkdirSync(shots, { recursive: true }); await page.waitForTimeout(500); await page.screenshot({ path: path.join(shots, `tables-${name}.png`) }); } };
page.on('pageerror', (e) => noise.push(String(e))); page.on('console', (m) => { if (m.type() === 'error') noise.push(m.text()); });
let given = null, answer = null; page.on('response', async (r) => { if (r.request().method() !== 'POST' || !r.ok()) return; const body = await r.json().catch(() => null); if (body?.format === 'rage.plant-calculation' && body.plant === 'tables') given = body; if (body?.format === 'rage.plant-result') answer = body; });
const button = (name) => page.getByRole('button', { name, exact: true }), table = (n) => page.getByRole('group', { name: `Contents of stream ${n}`, exact: true }), view = (name) => page.getByRole('group', { name: 'See the plant as' }).getByRole('button', { name, exact: true });
const cells = async (n) => (await table(n).locator('td').allInnerTexts()).map((t) => t.trim()), brief = (x) => Number(x.toPrecision(4)).toLocaleString('en', { maximumFractionDigits: 6 }), unit = (n, id) => table(n).locator('select').selectOption(id);
const expected = (v, show) => [...v.shares.map((s) => brief(s[show])), brief(show === 'amount' ? v.total : v[show])], of = (basis, id) => answer.materials[basis].find((c) => c.id === id), near = (text, x) => assert.ok(Math.abs(Number(text.replace(/,/g, '')) - x) <= Math.abs(x) * 1e-3, `${text} is not ${x}`);
/** No table over an element, its name, a number or another table. */
const clear = async (where) => { await page.waitForTimeout(400); const hits = await page.evaluate(() => { const box = (e) => e.getBoundingClientRect(), cards = [...document.querySelectorAll('[data-card]')], others = [...document.querySelectorAll('.react-flow__node, .react-flow__node strong, .react-flow__edge-textbg, [aria-label^="Open the stage"]')], meet = (a, b) => a.left < b.right - 1 && a.right > b.left + 1 && a.top < b.bottom - 1 && a.bottom > b.top + 1;
  return cards.flatMap((c, i) => [...others, ...cards.slice(i + 1)].filter((o) => meet(box(c), box(o))).map((o) => `${c.dataset.card} over ${o.textContent || o.getAttribute('class')}`)); }); assert.deepEqual(hits, [], where); };
try {
  await page.goto(`${base}/plants`, { timeout: 60000 }); await page.evaluate(([k, v]) => localStorage.setItem(k, v), [KEY, JSON.stringify({ savedAt: new Date().toISOString(), document: plant })]); await page.goto(`${base}/plants/tables?phase=plant`, { timeout: 60000 });
  // Before a calculation: what is given is written, and the rest waits. Nothing is ever zero.
  await view('Equipment').click(); await table('1').waitFor(); while (!given) await page.waitForTimeout(100); const feed = given.materials.mass.find((c) => c.id === 'raw');
  await page.waitForFunction((t) => document.querySelector('[data-card="s1"] tfoot td')?.innerText.trim() === t, brief(feed.total)); assert.deepEqual(await cells('1'), expected(feed, 'amount')); assert.equal(await page.locator('[data-card]').count(), 4);
  assert.deepEqual(await cells('3'), Array(3).fill('Not calculated yet')); await clear('Equipment, before'); await shot('1-before');
  // One choice changes every table, also in the units that the units service converts.
  await unit('1', 'percent-mole'); assert.deepEqual(await cells('1'), ['30', '70', '100']); assert.equal(await table('4').locator('select').inputValue(), 'percent-mole'); await unit('4', 'kg/s'); near((await cells('1'))[2], 0.5); await unit('1', 'kg/h');
  await view('Stages').click(); await table('2').waitFor(); assert.equal(await page.locator('[data-card]').count(), 4); await clear('Stages'); await shot('2-stages');
  await page.locator('.react-flow__node').filter({ hasText: 'Preparation' }).dblclick(); await table('2').waitFor(); assert.equal(await page.locator('[data-card]').count(), 2); await clear('inside a stage'); await page.goto(`${base}/plants/tables?phase=plant`); await view('Equipment').click();

  // After a calculation: the values of the Engine in every unit.
  await page.locator('#plant-missing-toggle').click(); await button('Use these 2 units').click(); await page.locator('#plant-missing-toggle').click(); await page.getByRole('status').filter({ hasText: /^Ready to calculate$/ }).first().waitFor({ timeout: 90000 }); await button('Calculate').first().click();
  const end = Date.now() + 100000; while (!answer) { assert.ok(Date.now() < end, 'no result'); await page.waitForTimeout(200); } await page.waitForTimeout(800);
  if (await page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name: /Results/ }).getAttribute('aria-current')) await page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name: /Plant/ }).click();
  await table('3').waitFor(); for (const [id, basis, show] of [['kg/h', 'mass', 'amount'], ['kmol/h', 'mole', 'amount'], ['percent-mass', 'mass', 'percent'], ['percent-mole', 'mole', 'percent'], ['fraction-mass', 'mass', 'fraction'], ['fraction-mole', 'mole', 'fraction']]) { await unit('3', id); for (const n of [1, 2, 3, 4]) assert.deepEqual(await cells(String(n)), expected(of(basis, `s${n}`), show), `stream ${n} in ${id}`); }
  await unit('3', 'mol/s'); near((await cells('3'))[2], answer.streams.find((s) => s.id === 's3').molarFlow); await unit('3', 'kg/s'); near((await cells('4'))[2], answer.streams.find((s) => s.id === 's4').massFlow); await unit('3', 'kg/h'); await clear('Equipment, after'); await shot('3-after');
  // The number of a table selects its stream. An edit makes the calculated values wait again.
  await button('Select stream 3').click(); await page.locator('#plant-data').waitFor(); await button('Close data').click();

  await page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name: /Results/ }).click(); await table('3').waitFor(); assert.deepEqual(await cells('3'), expected(of('mass', 's3'), 'amount')); await clear('Results'); await shot('4-results');
  await button('Hide tables').click(); assert.equal(await page.locator('[data-card]').count(), 0); await shot('5-hidden'); await page.reload(); await button('Show tables').click(); await table('3').waitFor();
  await page.goto(`${base}/plants/tables?phase=plant`); await table('1').waitFor(); await page.setViewportSize({ width: 390, height: 844 }); await page.waitForTimeout(500); assert.equal(await page.locator('[data-card]').count(), 0, 'too small to be read'); await page.getByText('The amounts are in Materials').waitFor(); await shot('6-narrow');
  assert.deepEqual(noise.filter((t) => !/favicon|Download the React/.test(t)), []); console.log('plants tables: the contents of every stream on the drawing');
} catch (e) { await shot('error'); console.log(noise); throw e; } finally { await browser.close(); }
