// One plant really calculated through the screen: proposed units accepted by the person, run, cancel, results, and the mark
// after an edit. Needs the served frontend (first argument) with its Engine, which must have certified units, and Playwright
// (PLAYWRIGHT_MODULE). PLANTS_SHOTS=folder keeps pictures. The numbers are read from the answer of the Engine, never fixed here.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE ?? 'playwright');
const base = process.argv[2] ?? 'http://localhost:3000', shots = process.env.PLANTS_SHOTS, KEY = 'rage.plant.v1.calc', q = (text, unit) => ({ text, unit });
const block = (id, level, parent, kind, name, conditions = {}) => ({ id, level, parent, kind, name, basis: { type: 'calculated' }, conditions, template: null });
const inside = (id, parent, from, to) => ({ id, parent, name: null, from, to }), outer = (id, name, from, to) => ({ id, parent: null, name, from, to });
const plant = { format: 'rage.plant', version: 1, id: 'calc', name: 'Spirit', propertyPackage: { id: 'unifac-dortmund-public', version: '1' },
  substances: [{ id: 'sub1', name: 'Ethanol', cas: '64-17-5' }, { id: 'sub2', name: 'Water', cas: '7732-18-5' }],
  materials: [{ id: 'raw1', role: 'raw_material', name: 'Mash', state: 'liquid', composition: { basis: 'mole', fractions: { sub1: q('30', 'percent'), sub2: q('70', 'percent') } }, temperature: q('46.85', 'degC'), pressure: q('1.01325', 'bar'), amount: q('1800', 'kg/h'), pieceSize: null },
    { id: 'product1', role: 'product', name: 'Spirit' }, { id: 'product2', role: 'product', name: 'Residue' }],
  blocks: [block('stage1', 'stage', null, 'preparation', 'Heating'), block('stage2', 'stage', null, 'separation', 'Separation'), block('op1', 'operation', 'stage1', 'heating', 'Heat'), block('op2', 'operation', 'stage2', 'flash', 'Flash'),
    block('eq1', 'equipment', 'op1', 'heater', 'H-101', { duty: q('25', 'kW') }), block('eq2', 'equipment', 'op2', 'flash_drum', 'D-101', { pressure: q('1.01325', 'bar') })],
  streams: [outer('s1', '1', { material: 'raw1' }, { block: 'stage1' }), outer('s2', '2', { block: 'stage1' }, { block: 'stage2' }), outer('s3', '3', { block: 'stage2' }, { material: 'product1' }), outer('s4', '4', { block: 'stage2' }, { material: 'product2' }),
    inside('s5', 'stage1', { boundary: 's1' }, { block: 'op1' }), inside('s6', 'stage1', { block: 'op1' }, { boundary: 's2' }), inside('s7', 'stage2', { boundary: 's2' }, { block: 'op2' }), inside('s8', 'stage2', { block: 'op2' }, { boundary: 's3' }), inside('s9', 'stage2', { block: 'op2' }, { boundary: 's4' }),
    inside('s10', 'op1', { boundary: 's5' }, { block: 'eq1', port: 'inlet' }), inside('s11', 'op1', { block: 'eq1', port: 'outlet' }, { boundary: 's6' }), inside('s12', 'op2', { boundary: 's7' }, { block: 'eq2', port: 'feed' }), inside('s13', 'op2', { block: 'eq2', port: 'vapour' }, { boundary: 's8' }), inside('s14', 'op2', { block: 'eq2', port: 'liquid' }, { boundary: 's9' })],
  layout: { raw1: [0, 181], stage1: [220, 120], stage2: [480, 120], product1: [740, 100], product2: [740, 260] } };
const browser = await chromium.launch({ headless: true }), page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage(); page.setDefaultTimeout(20000);
const noise = [], shot = async (name) => { if (shots) { fs.mkdirSync(shots, { recursive: true }); await page.waitForTimeout(600); await page.screenshot({ path: path.join(shots, `calc-${name}.png`) }); } };
page.on('pageerror', (e) => noise.push(String(e))); page.on('console', (m) => { if (m.type() === 'error') noise.push(m.text()); });
let answer = null; page.on('response', async (r) => { if (r.url().endsWith('/plants/result') && r.request().method() === 'POST' && r.ok()) answer = await r.json(); });
const button = (name) => page.getByRole('button', { name, exact: true }), phase = (name) => page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name }), doc = () => page.evaluate((k) => JSON.parse(localStorage.getItem(k)).document, KEY);
const said = (text) => page.getByRole('status').filter({ hasText: text }).first().waitFor({ timeout: 90000 }), region = (name) => page.getByRole('region', { name, exact: true });
const shown = (x) => Number(x.toPrecision(6)).toLocaleString('en', { maximumFractionDigits: 10 });
try {
  await page.goto(`${base}/plants`, { timeout: 60000 }); await page.evaluate(([k, v]) => localStorage.setItem(k, v), [KEY, JSON.stringify({ savedAt: new Date().toISOString(), document: plant })]);
  await page.goto(`${base}/plants/calc?phase=results`, { timeout: 60000 }); await page.getByText('Nothing has been calculated yet').waitFor(); assert.equal(await region('Streams').count(), 0, 'no invented result');
  // The given feed comes from Python in both bases; the rest is not calculated, never zero.
  const column = (row, i) => page.getByRole('row', { name: new RegExp(`^${row}`) }).first().getByRole('cell').nth(i); await page.getByRole('cell', { name: '1,800' }).waitFor(); assert.match(await column('Ethanol', 1).innerText(), /Not calculated yet/);

  // Nothing is chosen silently. Each equipment says what it needs.
  await phase(/Plant/).click(); await said('Not ready to calculate'); assert.deepEqual((await doc()).blocks.map((b) => b.template), Array(6).fill(null)); await page.locator('#plant-missing-toggle').click();
  const tray = page.locator('#plant-tray'); await tray.getByRole('region', { name: 'Units proposed by the Engine' }).waitFor(); await shot('1-proposals');
  await button('Use these 2 units').click(); await tray.getByRole('button', { name: /Give its heat duty/ }).waitFor(); assert.ok((await doc()).blocks.slice(4).every((b) => b.template?.fingerprint), 'accepted'); assert.equal(await button('Calculate').count(), 0);
  await tray.getByRole('button', { name: /Give its heat duty/ }).click(); const data = page.locator('#plant-data'); await data.getByText('Give its heat duty.').waitFor(); await data.getByText(/^Calculated as/).waitFor(); await shot('2-unit');
  await data.getByLabel('Heat duty', { exact: true }).or(data.getByLabel('Duty', { exact: true })).first().fill('200'); await page.keyboard.press('Enter'); await said('Ready to calculate');

  // Cancel leaves no result; the next run ends.
  await button('Calculate').click(); await button('Cancel').click(); await said('Ready to calculate'); assert.equal(answer, null);
  await button('Calculate').click(); await said('Solving the equations'); await shot('3-running'); await said(/^Calculated$/); await phase(/Plant/).click(); await page.getByRole('button', { name: /^Back to Stages/ }).click(); await page.locator('.react-flow__node', { hasText: 'Spirit' }).getByText('kg/h').waitFor(); await shot('4-calculated-plant');

  // Results: the numbers of the Engine, in the terms of the plant.
  await phase(/Results/).click(); const rows = region('Streams').locator('tbody tr'); await rows.first().waitFor(); assert.equal(await rows.count(), 4); const top = answer.streams.find((s) => s.id === 's3');
  const text = await region('Streams').getByRole('row').filter({ has: page.getByRole('rowheader', { name: '3', exact: true }) }).innerText(); for (const v of [top.massFlow, top.molarFlow, top.temperature, top.pressure]) assert.ok(text.includes(shown(v)), `${shown(v)} in "${text}"`); assert.match(text, /D-101[\s\S]*Spirit[\s\S]*Vapour/);
  const spirit = answer.materials.mass.find((c) => c.id === 's3'); await page.getByRole('cell', { name: shown(spirit.total), exact: true }).waitFor(); await button('Moles').click(); await page.getByRole('cell', { name: shown(answer.materials.mole.find((c) => c.id === 's3').total), exact: true }).waitFor(); await button('Mass').click();
  for (const name of ['Equipment', 'Balances of the whole plant', 'Balance of each substance']) await region(name).waitFor(); await shot('5-results'); await region('Balances of the whole plant').scrollIntoViewIfNeeded(); await shot('6-balances');

  // An edit outdates it, undo makes it current again, and a new name changes nothing.
  await region('Equipment').getByRole('button', { name: 'D-101' }).click(); await data.getByLabel('Heat duty', { exact: true }).or(data.getByLabel('Duty', { exact: true })).first().fill('210'); await page.keyboard.press('Enter'); await said('Outdated, ready to calculate again'); await button('Calculate again').waitFor();
  await phase(/Results/).click(); await page.getByText('The plant changed after this calculation').waitFor(); await page.getByText('before the last edit', { exact: true }).first().waitFor(); await shot('7-outdated');
  await button('Undo').click(); await page.getByText('The plant changed after this calculation').waitFor({ state: 'detached' }); await phase(/Plant/).click(); await data.getByLabel('Name', { exact: true }).fill('Drum'); await page.keyboard.press('Enter'); await phase(/Results/).click(); await region('Equipment').getByRole('button', { name: 'Drum' }).waitFor(); assert.equal(await page.getByText('The plant changed after this calculation').count(), 0);
  assert.equal(JSON.stringify(await doc()).includes('massFlow'), false, 'the result is not written into the plant'); assert.deepEqual(noise, []);
  console.log('plants calculation: one plant calculated through the screen');
} catch (e) { await shot('failure'); console.log(noise.slice(0, 5)); throw e; } finally { await browser.close(); }
