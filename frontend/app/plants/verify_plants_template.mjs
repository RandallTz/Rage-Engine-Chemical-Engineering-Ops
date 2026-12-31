// The finished plant of the list: opened as a copy, ready to calculate without another step, calculated, and opened without the
// Engine. Needs the served frontend (first argument) with its Engine and certified units, and Playwright (PLAYWRIGHT_MODULE).
// PLANTS_SHOTS=folder keeps pictures.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE ?? 'playwright');
const base = process.argv[2] ?? 'http://localhost:3000', shots = process.env.PLANTS_SHOTS, NAME = 'Ethanol and water';
const browser = await chromium.launch({ headless: true }), page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage(); page.setDefaultTimeout(15000);
const noise = [], shot = async (name) => { if (shots) { fs.mkdirSync(shots, { recursive: true }); await page.waitForTimeout(600); await page.screenshot({ path: path.join(shots, `template-${name}.png`) }); } };
page.on('pageerror', (e) => noise.push(String(e))); page.on('console', (m) => { if (m.type() === 'error') noise.push(m.text()); });
let answer = null; page.on('response', async (r) => { if (r.url().endsWith('/plants/result') && r.request().method() === 'POST' && r.ok()) answer = await r.json(); });
const button = (name) => page.getByRole('button', { name, exact: true }), open = button(`Open a copy of ${NAME}`), saved = () => page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith('rage.plant.v1.')).map((k) => JSON.parse(localStorage.getItem(k)).document));
const view = (name) => page.getByRole('group', { name: 'See the plant as' }).getByRole('button', { name, exact: true }), home = () => page.goto(`${base}/plants`, { timeout: 60000 });
/** No table over an element, its name, a number or another table. */
const clear = async (where) => { await page.waitForTimeout(500); const hits = await page.evaluate(() => { const box = (e) => e.getBoundingClientRect(), cards = [...document.querySelectorAll('[data-card]')], others = [...document.querySelectorAll('.react-flow__node, .react-flow__node strong, .react-flow__edge-textbg')], meet = (a, b) => a.left < b.right - 1 && a.right > b.left + 1 && a.top < b.bottom - 1 && a.bottom > b.top + 1;
  return cards.flatMap((c, i) => [...others, ...cards.slice(i + 1)].filter((o) => meet(box(c), box(o))).map((o) => `${c.dataset.card} over ${o.textContent || o.getAttribute('class')}`)); }); assert.deepEqual(hits, [], where); };
try {
  await home(); await open.waitFor(); assert.deepEqual(await saved(), [], 'showing it saves nothing'); await shot('1-list');
  await open.click(); await page.waitForURL(/\/plants\/plant-.+phase=plant/); const [plant] = await saved(), units = plant.blocks.filter((b) => b.level === 'equipment');
  assert.equal(plant.name, NAME); assert.equal(units.length, 4); assert.ok(units.every((b) => b.template?.fingerprint), 'its units are chosen');
  await page.getByRole('status').filter({ hasText: /^Ready to calculate$/ }).first().waitFor({ timeout: 60000 });
  await view('Stages').click(); await page.locator('[data-card]').first().waitFor(); await clear('Stages'); await shot('2-stages'); await view('Equipment').click(); await page.locator('.react-flow__node').filter({ hasText: 'D-101' }).waitFor(); assert.equal(await page.locator('[data-card]').count(), 7); await clear('Equipment'); await shot('3-equipment');

  await button('Calculate').first().click(); const end = Date.now() + 100000; while (!answer) { assert.ok(Date.now() < end, 'no result'); await page.waitForTimeout(200); }
  // Hand checks: the balances close, half of the liquid returns, the heater reaches its temperature, and the vapour is richer in ethanol.
  const flow = (n) => answer.streams.find((s) => s.id === plant.streams.find((x) => x.name === String(n)).id), ethanol = (n) => answer.materials.mole.find((m) => m.id === flow(n).id).shares[0].percent;
  assert.ok(Math.abs(answer.balance.mass.relative) < 1e-8 && Math.abs(answer.balance.energy.relative) < 1e-6); assert.ok(Math.abs(flow(7).massFlow / flow(5).massFlow - 0.5) < 1e-6); assert.ok(Math.abs(flow(3).temperature - 348.15) < 0.01); assert.ok(Math.abs(flow(4).massFlow + flow(6).massFlow - 0.5) < 1e-8);
  assert.equal(flow(4).phase, 'vapour'); assert.ok(ethanol(4) > 30 && ethanol(6) < 30, 'separated');
  await page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name: /Results/ }).click(); await page.locator('[data-card]').first().waitFor(); await clear('Results'); await shot('4-results');

  // Another copy is another plant. Without the Engine it opens too, and its units wait to be chosen.
  await page.route('**/plants/calculation', (r) => r.abort()); await home(); await open.click(); await page.waitForURL(/\/plants\/plant-.+phase=plant/); const all = await saved(), second = all.find((p) => p.id !== plant.id);
  assert.equal(all.length, 2); assert.equal(second.name, `${NAME} 2`); assert.ok(second.blocks.every((b) => b.template === null));
  await page.setViewportSize({ width: 390, height: 844 }); await home(); await open.waitFor(); assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'it fits a narrow window'); await open.scrollIntoViewIfNeeded(); await shot('5-narrow');
  assert.deepEqual(noise.filter((t) => !/favicon|Download the React|Failed to load resource/.test(t)), []); console.log('plants template: opened, calculated and opened without the Engine');
} catch (e) { await shot('error'); console.log(noise); throw e; } finally { await browser.close(); }
