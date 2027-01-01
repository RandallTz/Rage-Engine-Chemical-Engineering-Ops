// A distillation column really calculated through the screen: units accepted by the person, two missing numbers explained, the run,
// and the table of its stages. Needs the served frontend (first argument) with its Engine, which must have the certified column, and
// Playwright (PLAYWRIGHT_MODULE). PLANTS_SHOTS=folder keeps pictures. The numbers are read from the answer of the Engine, never fixed here.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE ?? 'playwright');
const base = process.argv[2] ?? 'http://localhost:3000', shots = process.env.PLANTS_SHOTS, KEY = 'rage.plant.v1.column', q = (text, unit) => ({ text, unit });
const block = (id, level, parent, kind, name, conditions = {}) => ({ id, level, parent, kind, name, basis: { type: 'calculated' }, conditions, template: null });
const inside = (id, parent, from, to) => ({ id, parent, name: null, from, to }), outer = (id, name, from, to) => ({ id, parent: null, name, from, to });
const joined = (parent, before, port, equipment) => (port === 'feed' ? inside(`${parent}-in`, parent, { boundary: before }, { block: equipment, port }) : inside(`${parent}-${port}`, parent, { block: equipment, port }, { boundary: before }));
const plant = { format: 'rage.plant', version: 1, id: 'column', name: 'Column', propertyPackage: { id: 'unifac-dortmund-public', version: '1' },
  substances: [{ id: 'sub1', name: 'Ethanol', cas: '64-17-5' }, { id: 'sub2', name: 'Water', cas: '7732-18-5' }],
  materials: [{ id: 'raw1', role: 'raw_material', name: 'Ferment', state: 'liquid', composition: { basis: 'mole', fractions: { sub1: q('8', 'percent'), sub2: q('92', 'percent') } }, temperature: q('330', 'K'), pressure: q('1.01325', 'bar'), amount: q('0.5', 'kg/s'), pieceSize: null },
    { id: 'product1', role: 'product', name: 'Spirit' }, { id: 'product2', role: 'product', name: 'Stillage' }],
  blocks: [block('stage1', 'stage', null, 'separation', 'Separation'), block('op1', 'operation', 'stage1', 'distillation', 'Distillation'),
    block('eq1', 'equipment', 'op1', 'distillation_column', 'T-101', { stages: q('6', '1'), feed_stage: q('4', '1'), reflux_ratio: q('3', '1') })],
  streams: [outer('s1', '1', { material: 'raw1' }, { block: 'stage1' }), outer('s2', '2', { block: 'stage1' }, { material: 'product1' }), outer('s3', '3', { block: 'stage1' }, { material: 'product2' }),
    inside('a1', 'stage1', { boundary: 's1' }, { block: 'op1' }), inside('a2', 'stage1', { block: 'op1' }, { boundary: 's2' }), inside('a3', 'stage1', { block: 'op1' }, { boundary: 's3' }),
    joined('op1', 'a1', 'feed', 'eq1'), joined('op1', 'a2', 'distillate', 'eq1'), joined('op1', 'a3', 'bottoms', 'eq1')],
  layout: { raw1: [0, 181], stage1: [300, 120], product1: [640, 100], product2: [640, 260] } };
const browser = await chromium.launch({ headless: true }), page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 } })).newPage(); page.setDefaultTimeout(20000);
const noise = [], shot = async (name) => { if (shots) { fs.mkdirSync(shots, { recursive: true }); await page.waitForTimeout(600); await page.screenshot({ path: path.join(shots, `column-${name}.png`) }); } };
page.on('pageerror', (e) => noise.push(String(e))); page.on('console', (m) => { if (m.type() === 'error') noise.push(m.text()); });
let answer = null; page.on('response', async (r) => { if (r.url().endsWith('/plants/result') && r.request().method() === 'POST' && r.ok()) answer = await r.json(); });
const button = (name) => page.getByRole('button', { name, exact: true }), said = (text, timeout = 90000) => page.getByRole('status').filter({ hasText: text }).first().waitFor({ timeout });
try {
  await page.goto(`${base}/plants`, { timeout: 90000 }); await page.evaluate(([k, v]) => localStorage.setItem(k, v), [KEY, JSON.stringify({ savedAt: new Date().toISOString(), document: plant })]); await page.goto(`${base}/plants/column?phase=plant`, { timeout: 90000 });
  await said('Not ready to calculate'); await page.locator('#plant-missing-toggle').click(); await shot('missing');
  const proposed = page.getByRole('region', { name: 'Units proposed by the Engine' }); await proposed.waitFor(); await proposed.getByRole('button', { name: /Use/ }).first().click();
  // One number is missing: the Engine says which ones can take its place.
  const message = page.locator('#plant-tray').getByText(/T-101.*(reboiler duty|heat duty|distillate)/i).first(); await message.waitFor(); await message.click();
  const data = page.locator('#plant-data'); await data.getByLabel(/Distillate flow/).first().waitFor(); await shot('data');
  await data.getByLabel(/Distillate flow/).first().fill('288'); await page.keyboard.press('Enter');
  await said(/^Ready to calculate/); const started = Date.now(); await button('Calculate').click(); await said(/^Calculated$/, 300000); const seconds = ((Date.now() - started) / 1000).toFixed(1);
  await page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name: /Results/ }).click(); await page.getByRole('navigation', { name: 'Result sheets' }).getByRole('button', { name: /Equipment/ }).click();
  const table = page.getByRole('region', { name: 'Stages of T-101', exact: true }); await table.scrollIntoViewIfNeeded(); await shot('stages');
  const { stages, reboilerHeat } = answer.equipment.find((e) => e.column).column, rows = table.locator('tbody tr'); assert.equal(stages.length, 6); assert.equal(await rows.count(), 6); assert.ok(reboilerHeat > 0);
  assert.match(await rows.nth(3).innerText(), /^4, feed/); assert.match(await rows.nth(5).innerText(), /^6, reboiler/); for (let i = 1; i < 6; i++) assert.ok(stages[i].temperature > stages[i - 1].temperature);
  assert.equal(await page.getByText(/column-1-|stage-0/).count(), 0, 'no inner name is shown'); assert.deepEqual(noise, []);
  console.log(`column through the screen: 6 stages calculated in ${seconds} s and shown in order`);
} catch (error) { await shot('failure'); console.error(noise.slice(0, 5)); throw error; } finally { await browser.close(); }
