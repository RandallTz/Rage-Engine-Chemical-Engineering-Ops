// Uses the /plants screen as a person does: create, choose, draw three levels, connect, undo, save, reload, export, import.
// Needs a served frontend (first argument, default http://localhost:3000) whose API answers, and Playwright (PLAYWRIGHT_MODULE).
// PLANTS_SHOTS=folder keeps one picture of each phase.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE ?? 'playwright');
const base = process.argv[2] ?? 'http://localhost:3000', shots = process.env.PLANTS_SHOTS;
const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
const page = await context.newPage(), noise = [];
page.setDefaultTimeout(8000);
page.on('console', (m) => { if ((m.type() === 'error' || m.type() === 'warning') && !m.text().includes('was preloaded using link preload')) noise.push(m.text()); }); page.on('pageerror', (e) => noise.push(String(e)));
const shot = async (name) => { if (shots) { fs.mkdirSync(shots, { recursive: true }); await page.screenshot({ path: path.join(shots, `${name}.png`) }); } };
const stored = () => page.evaluate(() => { const k = Object.keys(localStorage).filter((x) => x.startsWith('rage.plant.v1.')); return k.map((x) => JSON.parse(localStorage.getItem(x)).document); });
const until = async (f, text) => { const end = Date.now() + 6000; let v; do { v = await f(); if (v) return v; await page.waitForTimeout(80); } while (Date.now() < end); assert.fail(text); };
const plant = (test, text) => until(async () => { const p = (await stored())[0]; return p && test(p) ? p : null; }, text);
const button = (name, exact = true) => page.getByRole('button', { name, exact });
const diagram = page.locator('.react-flow'), nodeOf = (name) => diagram.locator('.react-flow__node').filter({ hasText: name }).first();
const add = (item) => page.locator(`[data-item="${item}"]`).click();
const portOf = (id, p) => page.locator(`[data-port="${id}:${p}"]`);
async function drag(from, to) {
  const a = await from.boundingBox(), b = await to.boundingBox(); assert.ok(a && b, 'both ends are visible');
  await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2); await page.mouse.down(); await page.mouse.move((a.x + b.x) / 2, (a.y + b.y) / 2, { steps: 6 }); await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 6 }); await page.mouse.up();
}
const fill = async (label, text, unit) => { await page.getByLabel(label, { exact: true }).fill(text); if (unit) await page.getByLabel(`${label}, unit`, { exact: true }).fill(unit); await page.keyboard.press('Enter'); };
try {
  await page.goto(`${base}/models`); await page.getByRole('link', { name: 'Plants', exact: true }).click(); await page.waitForURL('**/plants');
  await page.getByText('There are no plants in this browser.').waitFor();
  await page.getByLabel('New plant').fill('Trial plant'); await button('Create').click(); await page.waitForURL('**/plants/plant-*');

  // Substances: the list is the one of the Engine.
  await page.getByLabel('Use Water', { exact: true }).check(); await page.getByLabel('Use Ethanol', { exact: true }).check(); await page.getByLabel('Use UNIFAC, Dortmund').check();
  await page.getByLabel(/Material that is not in the list/).fill('Starch'); await button('Add').click(); await page.getByText('No property data').waitFor();
  await page.getByText('Vapour pressure').waitFor(); await plant((p) => p.substances.length === 3 && p.propertyPackage?.id === 'unifac-dortmund-public', 'substances are saved'); await shot('1-substances');

  // Plant: raw material, two stages by click, one dropped, and a product.
  await page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name: /Plant/ }).click();
  await page.getByText('Start with the fundamental stages').waitFor();
  await add('raw_material');
  await page.locator('label', { hasText: 'Solid' }).click(); await fill('Temperature', '20', 'degC'); await fill('Pressure', '1', 'kg'); await fill('Amount', 'ten'); await page.getByText('Write a number, for example 25.5.').waitFor(); await fill('Amount', '500', 'kg/h'); await fill('Piece size', '40', 'mm');
  await fill('Fraction of Water', '0.8'); await fill('Fraction of Starch', '0.1');
  const missing = page.getByRole('region', { name: 'What is missing' });
  await missing.getByText('"kg" is not a unit for its pressure.').waitFor(); await missing.getByText('adds up to 0.9, not 1').waitFor();
  await fill('Pressure', '1', 'bar'); await fill('Fraction of Starch', '0.2'); await missing.getByText('adds up to').waitFor({ state: 'detached' });
  for (const item of ['preparation', 'reaction', 'separation', 'finishing', 'product']) await add(item);
  await button('Fit').click(); await page.waitForTimeout(300);
  let p = await plant((x) => x.blocks.length === 4 && x.materials.length === 2, 'the stages are saved'); const stage = Object.fromEntries(p.blocks.map((b) => [b.kind, b.id])), [raw, product] = p.materials.map((m) => m.id);
  await drag(portOf(raw, 'out'), portOf(stage.preparation, 'in')); await drag(portOf(stage.preparation, 'out'), portOf(stage.reaction, 'in')); await drag(portOf(stage.reaction, 'out'), portOf(stage.separation, 'in')); await drag(portOf(stage.separation, 'out'), portOf(stage.finishing, 'in')); await drag(portOf(stage.finishing, 'out'), portOf(product, 'in'));
  p = await plant((x) => x.streams.length === 5, 'five streams are drawn'); assert.equal(await diagram.locator('.react-flow__edge').count(), 5);
  await drag(portOf(raw, 'out'), portOf(stage.reaction, 'in')); await page.getByRole('alert').filter({ hasText: 'Already used' }).waitFor(); await button('Close').click();

  // Assumed behaviour with its source; then a move, undone and redone.
  await nodeOf('Separation').click(); await button('Recovery').click(); await page.getByLabel('Substance', { exact: true }).selectOption({ label: 'Ethanol' }); await page.getByLabel('Recovered in').selectOption({ index: 1 }); await fill('Value', '0.95'); await page.getByLabel('Source').fill('Value used only by this check'); await page.getByLabel('Source').blur();
  await plant((x) => x.blocks.find((b) => b.kind === 'separation').basis.declarations?.[0]?.source, 'the declaration is saved');
  const before = (await stored())[0].layout[stage.reaction], box = await nodeOf('Reaction').boundingBox();
  await page.mouse.move(box.x + 90, box.y + 30); await page.mouse.down(); await page.mouse.move(box.x + 90, box.y + 110, { steps: 8 }); await page.mouse.up();
  const moved = (await plant((x) => x.layout[stage.reaction][1] !== before[1], 'the move is saved')).layout[stage.reaction]; await page.keyboard.press('Control+z'); await plant((x) => x.layout[stage.reaction][1] === before[1], 'undo returns the stage'); await page.keyboard.press('Control+y'); await plant((x) => x.layout[stage.reaction][1] === moved[1], 'redo'); await page.keyboard.press('Control+z');
  await page.mouse.click(box.x + 90, box.y - 120); await shot('2-plant-stages');

  // Into a stage and an operation, by mouse and by keyboard.
  await nodeOf('Preparation').dblclick(); await page.getByText('Preparation is empty').waitFor({ state: 'detached' }).catch(() => {}); await page.getByText('Enters here').waitFor(); await page.getByText('Leaves here').waitFor();
  await add('washing'); await add('cooking'); await button('Fit').click(); await page.waitForTimeout(300);
  p = await plant((x) => x.blocks.length === 6, 'operations'); const op = Object.fromEntries(p.blocks.filter((b) => b.level === 'operation').map((b) => [b.kind, b.id])), [s1, s2] = p.streams.map((s) => s.id);
  await drag(portOf(`@${s1}`, 'out'), portOf(op.washing, 'in')); await drag(portOf(op.washing, 'out'), portOf(op.cooking, 'in')); await drag(portOf(op.cooking, 'out'), portOf(`@${s2}`, 'in')); await plant((x) => x.streams.length === 8, 'the inner streams'); await shot('3-plant-operations');
  await nodeOf('Cooking').click(); await page.keyboard.press('Enter'); await page.locator('[aria-current="location"]', { hasText: 'Cooking' }).waitFor();
  await add('pump'); await add('cooker'); await add('heat_exchanger'); await button('Fit').click(); await page.waitForTimeout(300); await page.getByText('Not available yet. The Engine has no published template').waitFor();
  p = await plant((x) => x.blocks.length === 9, 'equipment'); const eq = Object.fromEntries(p.blocks.filter((b) => b.level === 'equipment').map((b) => [b.kind, b.id])), inner = p.streams.filter((s) => s.parent === stage.preparation);
  await drag(portOf(`@${inner[1].id}`, 'out'), portOf(eq.pump, 'inlet')); await drag(portOf(eq.pump, 'outlet'), portOf(eq.cooker, 'inlet')); await drag(portOf(eq.cooker, 'outlet'), portOf(eq.heat_exchanger, 'hot_in'));
  await nodeOf('E-101').click(); await page.getByLabel('Hot outlet').selectOption({ label: `Stream ${p.streams[1].name}` }); await nodeOf('CK-101').click(); await fill('Temperature', '95', 'degC'); p = await plant((x) => x.streams.length === 12 && x.blocks.find((b) => b.id === eq.cooker).conditions.temperature, 'equipment streams and conditions'); await shot('4-plant-equipment');
  await page.keyboard.press('Escape'); await nodeOf('E-101').click(); await page.keyboard.press('Delete'); await plant((x) => x.blocks.length === 8 && x.streams.length === 10, 'delete with its streams'); await page.keyboard.press('Control+z'); await plant((x) => x.blocks.length === 9 && x.streams.length === 12, 'undo the deletion');
  await page.keyboard.press('Alt+ArrowUp'); await page.locator('[aria-current="location"]', { hasText: 'Preparation' }).waitFor(); await button('Trial plant').click(); await page.locator('[aria-current="location"]', { hasText: 'Trial plant' }).waitFor();
  await missing.getByRole('button', { name: /E-101 Not connected/ }).click(); await page.locator('[aria-current="location"]', { hasText: 'Cooking' }).waitFor(); await page.getByRole('heading', { name: 'Heat exchanger' }).waitFor();

  // Results: no number of the process.
  await page.getByRole('button', { name: /Results/ }).click(); await page.getByText('Nothing has been calculated yet').waitFor(); await shot('5-results');

  // Reload, export, delete and import.
  const kept = (await stored())[0]; await page.reload(); await page.getByText('Nothing has been calculated yet').waitFor(); assert.deepEqual((await stored())[0], kept);
  const download = page.waitForEvent('download'); await button('Export').click(); const file = await (await download).path(), text = fs.readFileSync(file, 'utf8'); assert.deepEqual(JSON.parse(text), kept);
  await page.getByRole('link', { name: 'Plants', exact: true }).last().click(); await page.waitForURL('**/plants'); await button('Delete Trial plant').click(); await button('Delete').click(); await page.getByText('There are no plants in this browser.').waitFor();
  const input = page.getByLabel('Plant file'), send = (name, body) => input.setInputFiles({ name, mimeType: 'application/json', buffer: Buffer.from(body) });
  await send('bad.json', '{"format":"rage.plant","version":9}'); await page.getByRole('alert').filter({ hasText: 'not a valid plant file' }).waitFor();
  await send('plant.json', text); await page.getByRole('link', { name: 'Trial plant' }).waitFor(); assert.deepEqual((await stored())[0], kept, 'an imported plant is the exported one');
  await send('plant.json', text); await until(async () => (await stored()).length === 2, 'a second import is a copy'); assert.notEqual((await stored())[0].id, (await stored())[1].id);

  // A full storage and an offline service are said plainly.
  await page.getByRole('link', { name: 'Trial plant' }).first().click(); await page.getByText('Substances in the Engine').waitFor();
  await page.evaluate(() => { const real = Storage.prototype.setItem; window.__restore = () => { Storage.prototype.setItem = real; }; Storage.prototype.setItem = () => { throw new DOMException('full', 'QuotaExceededError'); }; });
  await page.getByLabel('Use Acetone').check(); await page.getByRole('alert').filter({ hasText: 'The browser storage is full' }).waitFor(); await page.evaluate(() => window.__restore()); await button('Save again').click(); await page.getByText(/^Saved in this browser/).waitFor();
  // Dropping from the library, and a change made in another window.
  await page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name: /Plant/ }).click(); const openId = new URL(page.url()).pathname.split('/').pop(), mine = async () => (await stored()).find((x) => x.id === openId);
  await page.locator('[data-item="separation"]').dragTo(diagram, { targetPosition: { x: 420, y: 90 } }); await until(async () => (await mine()).blocks.filter((b) => b.level === 'stage').length === 5, 'a dropped stage');
  await page.evaluate((id) => { const k = `rage.plant.v1.${id}`, v = JSON.parse(localStorage.getItem(k)); v.document.name = 'Changed elsewhere'; localStorage.setItem(k, JSON.stringify(v)); }, openId);
  await add('product'); await page.getByRole('alert').filter({ hasText: 'was changed in another window' }).waitFor(); assert.equal((await mine()).name, 'Changed elsewhere', 'the other version is not overwritten');
  await button('Open the other version').click(); await page.getByRole('heading', { level: 1, name: 'Changed elsewhere' }).waitFor(); await page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name: /Substances/ }).click();
  assert.deepEqual(noise, [], 'no console errors');
  await page.route('**/motor/catalogo', (r) => r.abort()); await page.reload(); await page.getByText('The calculation service does not answer.').waitFor(); await page.getByRole('button', { name: 'Remove Acetone' }).waitFor(); await shot('6-offline');
  await page.setViewportSize({ width: 1280, height: 720 }); await page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name: /Plant/ }).click(); await page.waitForTimeout(500);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'fits in 1280 px'); await shot('7-plant-1280');
  console.log('plants screen: walkthrough passed');
} catch (e) { await shot('failure'); console.error(noise.join('\n')); throw e; } finally { await browser.close(); }
