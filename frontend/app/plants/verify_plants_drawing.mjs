// The drawing in 3D of the units of a plant, through the screen: open, write, keep, refuse, close, delete, narrow window.
// Needs a served frontend (first argument, default http://localhost:3000) and Playwright (PLAYWRIGHT_MODULE); not the Engine.
// PLANTS_SHOTS=folder keeps pictures.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE ?? 'playwright');
const base = process.argv[2] ?? 'http://localhost:3000', shots = process.env.PLANTS_SHOTS, KEY = 'rage.plant.v1.drawn', KEPT = 'rage.plant-drawings.v1.drawn', noise = [];
const KINDS = { h: ['heater', 'H-101'], d: ['flash_drum', 'D-101'], m: ['mixer', 'M-101'], e: ['heat_exchanger', 'E-101'], t: ['distillation_column', 'T-101'], v: ['valve', 'V-101'] }, ids = Object.keys(KINDS);
const block = (id, level, parent, kind, name) => ({ id, level, parent, kind, name, basis: { type: 'calculated' }, conditions: {}, template: null });
const plant = { format: 'rage.plant', version: 1, id: 'drawn', name: 'Drawn', propertyPackage: null, substances: [], materials: [], streams: [], blocks: [block('s', 'stage', null, 'preparation', 'Cook'), block('o', 'operation', 's', 'heating', 'Warm'), ...ids.map((id) => block(id, 'equipment', 'o', ...KINDS[id]))], layout: { s: [200, 100], o: [200, 100], ...Object.fromEntries(ids.flatMap((id, i) => { const at = [(i % 3) * 260, 60 + Math.floor(i / 3) * 220]; return [[id, at], [`${id}@*`, at]]; })) } };
const browser = await chromium.launch({ args: ['--use-angle=d3d11', '--enable-gpu'] }), context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce', acceptDownloads: true }), page = await context.newPage(); page.setDefaultTimeout(10000);
page.on('console', (m) => { if (m.type() === 'error' && !/ERR_CONNECTION_REFUSED/.test(m.text())) noise.push(m.text()); }); page.on('pageerror', (e) => noise.push(String(e)));
const shot = async (name) => { if (shots) { fs.mkdirSync(shots, { recursive: true }); await page.waitForTimeout(300); await page.screenshot({ path: path.join(shots, `drawing-${name}.png`) }); } };
const button = (name) => page.getByRole('button', { name, exact: true }), node = (name) => page.locator('.react-flow__node').filter({ hasText: name }).first(), read = (k) => page.evaluate((x) => JSON.parse(localStorage.getItem(x) ?? 'null'), k), kept = async () => (await read(KEPT))?.document.units ?? {}, doc = async () => (await read(KEY)).document;
const pick = async (name) => { if (await button('Close data').count()) await button('Close data').click(); await node(name).click(); const data = page.locator('#plant-data'); await data.waitFor({ timeout: 1500 }).catch(() => node(name).click()); await data.waitFor(); };
const panel = (name) => page.getByRole('region', { name: `${name} in 3D` }), ready = async (name) => { await panel(name).locator('[role="application"][aria-busy="false"]').waitFor(); await page.waitForTimeout(150); }, open = async (name) => { await pick(name); await button(`See ${name} in 3D`).click(); await ready(name); };
const picture = async () => (await page.getByRole('application', { name: /three-dimensional/ }).screenshot()).toString('base64'), diameter = page.getByLabel(/^Shell outside diameter/);
try {
  await page.goto(`${base}/plants`, { timeout: 60000 }); await page.evaluate(([k, v]) => localStorage.setItem(k, v), [KEY, JSON.stringify({ savedAt: new Date().toISOString(), document: plant })]); await page.goto(`${base}/plants/drawn?phase=plant`);
  await page.getByRole('group', { name: 'See the plant as' }).getByRole('button', { name: 'Equipment', exact: true }).click(); await node('D-101').waitFor(); const before = await doc();

  // From the data of a unit to its drawing. Until something is written, every dimension is said to be an example.
  await pick('D-101'); await button('See D-101 in 3D').scrollIntoViewIfNeeded(); await shot('0-data'); await open('D-101'); await shot('1-drum'); const fields = await panel('D-101').locator('form input').count(); assert.equal(await panel('D-101').getByText('example', { exact: true }).count(), fields); assert.deepEqual(await kept(), {}, 'looking keeps nothing');
  const first = await picture(); await diameter.fill('1450'); await page.waitForTimeout(200); assert.notEqual(await picture(), first); assert.deepEqual(await kept(), { d: { shape: 'flash-drum', dimensions: { diameter: 1.45 } } }, 'only what was written'); assert.equal(await panel('D-101').getByText('example', { exact: true }).count(), fields - 1);
  await diameter.fill('-3'); await panel('D-101').getByText('only those are kept').waitFor(); assert.equal((await kept()).d.dimensions.diameter, 1.45, 'a refused dimension is not kept'); await diameter.fill('1450');

  // The keyboard does not go to what the drawing covers, and it can go there again afterwards.
  const covered = () => page.evaluate(() => { const own = document.querySelector('section[aria-label$=" in 3D"]'), box = own.getBoundingClientRect(), a = document.activeElement, r = a.getBoundingClientRect(); return !own.contains(a) && a !== document.body && r.left + r.width / 2 > box.left && r.left + r.width / 2 < box.right && r.top + r.height / 2 > box.top && r.top + r.height / 2 < box.bottom ? a.textContent || a.getAttribute('aria-label') || a.tagName : null; });
  await panel('D-101').focus(); let inside = 0; for (let i = 0; i < 90; i++) { await page.keyboard.press(i < 60 ? 'Tab' : 'Shift+Tab'); assert.equal(await covered(), null, 'the focus is under the drawing'); inside += await panel('D-101').evaluate((e) => Number(e.contains(document.activeElement))); } assert.ok(inside > 10);
  assert.ok(await page.locator('#plant-data').evaluate((e) => e.inert)); assert.ok((await doc()).blocks.some((b) => b.id === 'd'));

  // The keys of the board do not act under the drawing. Escape leaves the part first, then the drawing, and the focus goes back.
  await button('Front').focus(); await page.keyboard.press('Delete'); await page.keyboard.press('Control+z'); await page.getByRole('application', { name: /three-dimensional/ }).focus(); await page.keyboard.press('n'); await page.keyboard.press('Delete'); await page.keyboard.press('Escape'); assert.equal(await panel('D-101').count(), 1); await page.keyboard.press('Escape'); await panel('D-101').waitFor({ state: 'detached' });
  assert.equal(await page.evaluate(() => document.activeElement?.textContent), 'See D-101 in 3D'); assert.equal(await page.locator('[inert]').count(), 0); assert.deepEqual(await doc(), before, 'the plant itself does not change');

  // The other shapes; one kind without a shape.
  for (const [name, shape] of [['H-101', 'stirred tank reactor'], ['E-101', 'shell-and-tube exchanger'], ['T-101', 'distillation column'], ['V-101', 'pipe with a valve']]) { await open(name); await panel(name).getByText(`Drawn with the shape of: ${shape}.`).waitFor(); await shot(name); await button('Back to the board').click(); }
  await pick('M-101'); await page.getByText('There is no shape for this kind of equipment yet.').waitFor(); assert.equal(await button('See M-101 in 3D').count(), 0);

  // Each unit keeps its own, after a reload. A picture has the name of the unit.
  await open('H-101'); await diameter.fill('2100'); await button('Back to the board').click(); await page.reload(); await node('D-101').waitFor(); await open('D-101'); assert.equal(await diameter.inputValue(), '1450'); const [file] = await Promise.all([page.waitForEvent('download'), button('Save PNG').click()]); assert.equal(file.suggestedFilename(), 'D-101.png');
  await button('Back to the board').click(); await open('H-101'); assert.equal(await diameter.inputValue(), '2100'); await button('Restore the example values').click(); assert.deepEqual(Object.keys(await kept()), ['d']); await button('Back to the board').click();

  // Two windows: each one writes only the dimension that changed in it, also after a refused one.
  const other = await context.newPage(); other.setDefaultTimeout(10000); await other.goto(`${base}/plants/drawn?phase=plant`); const shell = (p, name) => p.getByLabel(new RegExp(`^${name}`));
  await other.getByRole('group', { name: 'See the plant as' }).getByRole('button', { name: 'Equipment', exact: true }).click(); await other.locator('.react-flow__node').filter({ hasText: 'D-101' }).first().click(); await other.locator('#plant-data').waitFor(); await other.getByRole('button', { name: 'See D-101 in 3D', exact: true }).click(); await shell(other, 'Shell height').waitFor();
  await page.bringToFront(); await open('D-101'); await diameter.fill('1460'); await other.bringToFront(); await shell(other, 'Shell thickness').fill('900'); await shell(other, 'Shell height').fill('2700'); assert.deepEqual((await kept()).d.dimensions, { diameter: 1.46 }, 'refused, so not kept'); await shell(other, 'Shell thickness').fill('17');
  assert.deepEqual((await kept()).d.dimensions, { diameter: 1.46, height: 2.7, wall: 0.017 }); await other.close(); await page.bringToFront(); await button('Restore the example values').click(); await diameter.fill('1450'); assert.deepEqual((await kept()).d.dimensions, { diameter: 1.45 }); await button('Back to the board').click();

  // A deleted unit that comes back has its dimensions.
  await pick('D-101'); await button('Delete D-101').click(); await node('D-101').waitFor({ state: 'detached' }); assert.ok((await kept()).d); await page.keyboard.press('Control+z'); await open('D-101'); assert.equal(await diameter.inputValue(), '1450'); await button('Back to the board').click();

  // It has them also when another unit was added meanwhile: the new one has another identity and starts from the examples.
  const units = async (n) => { for (let i = 0; i < 50; i++) { const all = (await doc()).blocks.filter((b) => b.level === 'equipment'); if (all.length === n) return all.at(-1); await page.waitForTimeout(100); } assert.fail(`${n} units`); }, add = async () => { await page.locator('[data-item="flash_drum"]').click(); return units(7); };
  const made = await add(); assert.equal(made.id, 'eq1'); await open(made.name); await diameter.fill('1500'); await button('Back to the board').click(); await pick(made.name); await button(`Delete ${made.name}`).click(); await units(6);
  const next = await add(); assert.notEqual(next.id, made.id); await open(next.name); assert.equal(await diameter.inputValue(), '1200', 'a new unit starts from the examples'); await diameter.fill('1700'); await button('Back to the board').click();
  await page.locator('#plant-data').focus(); await page.keyboard.press('Control+z'); await units(6); await page.keyboard.press('Control+z'); assert.equal((await units(7)).id, made.id); await open(made.name); assert.equal(await diameter.inputValue(), '1500', 'it is back with its own'); await button('Back to the board').click(); await page.keyboard.press('Control+z'); await units(6);
  // Something added or a drawer opened while a drawing is open is seen: the drawing leaves.
  await open('D-101'); await page.locator('#plant-materials-toggle').click(); await panel('D-101').waitFor({ state: 'detached' }); await page.locator('#plant-materials-toggle').click();
  await open('D-101'); await button('Sheets').click(); await page.getByRole('list', { name: /^Sheets/ }).getByRole('button', { name: 'Notes', exact: true }).click(); await panel('D-101').waitFor({ state: 'detached' }); await button('Back to the plant').click(); await button('Sheets').click();

  // The screen says what an exported plant does not carry.
  await pick('D-101'); await page.getByText('an exported plant does not carry them').waitFor();
  await page.setViewportSize({ width: 390, height: 844 }); await button('See D-101 in 3D').click(); await ready('D-101');
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'nothing is wider than the window'); await shot('2-narrow'); await button('Back to the board').click();
  await page.goto(`${base}/plants`); await page.getByText('The dimensions of its drawings in 3D are not in that copy.').waitFor(); await button('Delete Drawn').click(); await button('Delete').click(); await page.getByText('Deleted "Drawn".').waitFor(); assert.equal(await read(KEPT), null, 'it goes with the plant');
  assert.deepEqual(noise, []); console.log('plants drawing: units of a plant in 3D, through the screen');
} catch (e) { await shot('failure'); console.log(noise.slice(0, 5)); throw e; } finally { await browser.close(); }
