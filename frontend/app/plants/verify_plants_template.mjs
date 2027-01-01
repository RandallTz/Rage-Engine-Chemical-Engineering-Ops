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
let palette = null; page.on('response', async (r) => { if (!r.url().endsWith('/plants/calculation') || r.request().method() !== 'POST' || !r.ok()) return; const { plant } = r.request().postDataJSON(), said = await r.json().catch(() => null); if (plant.id === 'sample' && said) palette = said.availability.filter((x) => x.status === 'unavailable').map((x) => plant.blocks.find((b) => b.id === x.block).kind).sort(); });
let answer = null; page.on('response', async (r) => { if (r.url().endsWith('/plants/result') && r.request().method() === 'POST' && r.ok()) answer = await r.json(); });
const button = (name) => page.getByRole('button', { name, exact: true }), open = button(`Open a copy of ${NAME}`), saved = () => page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith('rage.plant.v1.')).map((k) => JSON.parse(localStorage.getItem(k)).document));
const view = (name) => page.getByRole('group', { name: 'See the plant as' }).getByRole('button', { name, exact: true }), home = () => page.goto(`${base}/plants`, { timeout: 60000 });
/** No table over an element, its name, a number, another table, or the title and buttons of the drawing. */
const clear = async (where) => { await page.waitForTimeout(500); const hits = await page.evaluate(() => { const box = (e) => e.getBoundingClientRect(), cards = [...document.querySelectorAll('[data-card]')], others = [...document.querySelectorAll('.react-flow__node, .react-flow__node strong, .react-flow__edge-textbg, header h2, [aria-label="See the plant as"], main header p, [data-plate]')], meet = (a, b) => a.left < b.right - 1 && a.right > b.left + 1 && a.top < b.bottom - 1 && a.bottom > b.top + 1;
  return cards.flatMap((c, i) => [...others, ...cards.slice(i + 1)].filter((o) => meet(box(c), box(o))).map((o) => `${c.dataset.card} over ${o.textContent || o.getAttribute('class')}`)); }); assert.deepEqual(hits, [], where); };
try {
  await home(); await open.waitFor(); await page.getByText('Its numbers are an example').waitFor(); assert.deepEqual(await saved(), [], 'showing it saves nothing'); await shot('1-list');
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

  // A unit goes to another stage with its streams, in one step that Undo takes back. The calculated tables then say that they are outdated.
  const phase = (name) => page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name }).click(), data = page.locator('#plant-data'), one = async () => (await saved()).find((p) => p.id === plant.id), until = async (test, text) => { const end = Date.now() + 8000; for (;;) { const p = await one(); if (test(p)) return p; assert.ok(Date.now() < end, text); await page.waitForTimeout(80); } };
  const table = (n) => page.getByRole('group', { name: `Contents of stream ${n}`, exact: true }), node = (name) => page.locator('.react-flow__node').filter({ hasText: name }).first(), pick = async (name) => { await node(name).click(); await data.getByRole('heading', { level: 2 }).waitFor(); await page.waitForTimeout(400); }, parentOf = (p, name) => p.blocks.find((b) => b.id === p.blocks.find((x) => x.name === name).parent).parent;
  await phase(/Plant/); await view('Equipment').click(); const kept = await one(), separation = kept.blocks.find((b) => b.name === 'Separation').id;
  for (const name of ['H-101', 'M-101', 'X-101']) { await pick(name); const to = name === 'X-101' ? 'Preparation' : 'Separation'; await data.getByLabel('Stage', { exact: true }).selectOption({ label: to }); const moved = await until((p) => parentOf(p, name) !== parentOf(kept, name), `${name} moves to ${to}`); assert.deepEqual(moved.streams.filter((s) => s.name).map((s) => [s.id, s.name]).sort(), kept.streams.filter((s) => s.name).map((s) => [s.id, s.name]).sort());
    if (name === 'H-101') { assert.equal(parentOf(moved, name), separation); await shot('6-moved'); await table('3').getByText('outdated', { exact: true }).waitFor(); assert.deepEqual((await table('3').locator('td').allInnerTexts()).map((t) => t.trim()), Array(3).fill('The result is outdated')); assert.equal(await page.getByText('Not calculated yet', { exact: true }).count(), 0); }
    if (name === 'H-101') { const [a, b] = [await page.getByRole('alert').filter({ hasText: 'Removed too' }).boundingBox(), await data.boundingBox()]; assert.ok(a.x + a.width <= b.x, 'the message leaves the data free'); }
    await page.locator('header').getByRole('button', { name: 'Undo', exact: true }).first().click(); assert.deepEqual(await until((p) => parentOf(p, name) === parentOf(kept, name), 'one Undo'), kept); assert.equal(await page.getByRole('alert').filter({ hasText: 'Removed too' }).count(), 0, 'nothing is left to undo'); }

  // The catalogue marks what the Engine cannot calculate, and nothing else. A unit without calculation does not say that it has one.
  const marked = () => page.locator('[data-drawn-only]').evaluateAll((rows) => rows.map((r) => r.dataset.item)), add = (kind) => page.locator(`[data-item="${kind}"]`).click(); await page.locator('[data-item="pump"]').getByText('No calculation yet').waitFor(); const cannot = await marked();
  assert.ok(palette && !cannot.includes('heater') && ['pump', 'turbine'].every((k) => cannot.includes(k)) && !cannot.includes('distillation_column')); assert.deepEqual([...cannot].sort(), palette, 'what the Engine says'); await shot('7-catalogue');
  await add('pump'); await until((p) => p.blocks.some((b) => b.kind === 'pump'), 'it can be drawn'); await pick('P-101'); await data.getByText('It needs a published unit, and none can calculate it now.').waitFor(); assert.equal(await data.getByText('from the laws in its published unit').count(), 0);
  // Work is offered only inside its operation, and it says why.
  await add('turbine'); await until((p) => p.blocks.some((b) => b.kind === 'turbine'), 'a turbine'); const work = await one(); const parentOfUnit = (p, kind) => p.blocks.find((b) => b.kind === kind).parent; if (parentOfUnit(work, 'pump') === parentOfUnit(work, 'turbine')) { await pick('KT-101'); await data.getByLabel('Stage', { exact: true }).selectOption({ label: 'New stage: Finishing' }); await until((p) => parentOfUnit(p, 'pump') !== parentOfUnit(p, 'turbine'), 'apart'); }
  await pick('KT-101'); await data.getByText('Heat and work join only units of the same operation.').waitFor(); const place = data.getByLabel('Shaft work (work)', { exact: true }); assert.deepEqual(await place.locator('option').allInnerTexts(), ['Nothing free to connect']); await shot('8-work'); await button('Close data').click();
  await page.evaluate(([k, d]) => localStorage.setItem(k, JSON.stringify({ savedAt: new Date().toISOString(), document: d })), [`rage.plant.v1.${plant.id}`, kept]);

  // A low window keeps the title off the tables. A narrow one leaves the tables out and says where the numbers are; a message leaves the views free.
  const here = `${base}/plants/${plant.id}?phase=`; for (const [w, h] of [[1280, 560], [1280, 640], [1024, 700]]) { await page.setViewportSize({ width: w, height: h }); await page.goto(`${here}plant`); for (const v of ['Stages', 'Equipment']) { await view(v).click(); await page.locator('[data-card]').first().waitFor(); await clear(`${v} in ${w}x${h}`); } if (h === 560) await shot('9-low'); }
  await page.setViewportSize({ width: 390, height: 844 }); await page.goto(`${here}results`); await page.getByText('The numbers are in Streams').waitFor(); assert.equal(await page.locator('[data-card]').count(), 0); await page.goto(`${here}plant`); await page.getByText('The amounts are in Materials').waitFor(); assert.equal(await page.locator('[data-card]').count(), 0);
  await page.locator('[class*="canvas"]').first().evaluate((e) => { const files = new DataTransfer(); files.items.add(new File(['x'], 'x.txt', { type: 'text/plain' })); e.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: files })); }); const alert = page.getByRole('alert').filter({ hasText: 'This file is not a picture.' }); await alert.waitFor(); const [a, b] = [await alert.boundingBox(), await page.getByRole('group', { name: 'See the plant as' }).boundingBox()]; assert.ok(a.y > b.y + b.height || a.y + a.height < b.y, 'the message leaves the views free'); await shot('10-message');
  await page.setViewportSize({ width: 1440, height: 900 });

  // Another copy is another plant. Without the Engine it opens too, and its units wait to be chosen.
  await page.route('**/plants/calculation', (r) => r.abort()); await home(); await open.click(); await page.waitForURL(/\/plants\/plant-.+phase=plant/); const all = await saved(), second = all.find((p) => p.id !== plant.id);
  assert.equal(all.length, 2); assert.equal(second.name, `${NAME} 2`); assert.ok(second.blocks.every((b) => b.template === null));
  await view('Equipment').click(); await page.getByText('once added, each one says whether it can be calculated').waitFor(); assert.deepEqual(await marked(), [], 'without the Engine nothing is said of what it can do');
  await pick('H-101'); await data.getByText('The Engine has not said yet whether it can calculate it.').waitFor(); assert.equal(await data.getByText('A published unit calculates it.').count(), 0); await button('Close data').click();
  // With another property method the units of these substances do not serve, and the mark blames the setup, not the substances.
  await page.unroute('**/plants/calculation'); await page.evaluate(([k, d]) => localStorage.setItem(k, JSON.stringify({ savedAt: new Date().toISOString(), document: d })), [`rage.plant.v1.${second.id}`, { ...second, propertyPackage: { ...second.propertyPackage, id: 'mezcla-ideal' } }]); await page.goto(`${base}/plants/${second.id}?phase=plant`); await view('Equipment').click();
  await page.locator('[data-item="heater"]').getByText('Not with this setup').waitFor(); await page.locator('[data-item="pump"]').getByText('No calculation yet').waitFor();
  await page.setViewportSize({ width: 390, height: 844 }); await home(); await open.waitFor(); assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'it fits a narrow window'); await open.scrollIntoViewIfNeeded(); await shot('5-narrow');
  assert.deepEqual(noise.filter((t) => !/favicon|Download the React|Failed to load resource/.test(t)), []); console.log('plants template: opened, calculated and opened without the Engine');
} catch (e) { await shot('error'); console.log(noise); throw e; } finally { await browser.close(); }
