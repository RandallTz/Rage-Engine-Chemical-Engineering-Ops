// One plant seen as stages and as equipment, through the screen: beginning with the equipment, going from one view to the other,
// joining across stages, moving a unit, and old plants. Needs the served frontend (first argument) with its Engine, and
// Playwright (PLAYWRIGHT_MODULE). PLANTS_SHOTS=folder keeps pictures.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE ?? 'playwright');
const base = process.argv[2] ?? 'http://localhost:3000', shots = process.env.PLANTS_SHOTS, KEY = 'rage.plant.v1.views', q = (text, unit) => ({ text, unit });
const plant = { format: 'rage.plant', version: 1, id: 'views', name: 'Potato spirit', propertyPackage: { id: 'unifac-dortmund-public', version: '1' }, substances: [{ id: 'sub1', name: 'Ethanol', cas: '64-17-5' }, { id: 'sub2', name: 'Water', cas: '7732-18-5' }],
  materials: [{ id: 'raw', role: 'raw_material', name: 'Mash', state: 'liquid', composition: { basis: 'mole', fractions: { sub1: q('30', 'percent'), sub2: q('70', 'percent') } }, temperature: q('46.85', 'degC'), pressure: q('1.01325', 'bar'), amount: q('1800', 'kg/h'), pieceSize: null }], blocks: [], streams: [], layout: { raw: [0, 181] } };
const browser = await chromium.launch({ headless: true }), context = await browser.newContext({ viewport: { width: 1440, height: 900 } }), page = await context.newPage(); page.setDefaultTimeout(10000);
const noise = [], shot = async (name) => { if (shots) { fs.mkdirSync(shots, { recursive: true }); await page.waitForTimeout(450); await page.screenshot({ path: path.join(shots, `views-${name}.png`) }); } };
page.on('pageerror', (e) => noise.push(String(e))); page.on('console', (m) => { if (m.type() === 'error') noise.push(m.text()); });
const put = async (doc) => { await page.goto(`${base}/plants`, { timeout: 60000 }); await page.evaluate(([k, v]) => localStorage.setItem(k, v), [KEY, JSON.stringify({ savedAt: new Date().toISOString(), document: doc })]); await page.goto(`${base}/plants/views?phase=plant`, { timeout: 60000 }); };
const doc = () => page.evaluate((k) => JSON.parse(localStorage.getItem(k)).document, KEY), until = async (test, text) => { const end = Date.now() + 6000; for (;;) { const p = await doc(); if (test(p)) return p; if (Date.now() > end) assert.fail(text); await page.waitForTimeout(80); } };
const button = (name) => page.getByRole('button', { name, exact: true }), node = (name) => page.locator('.react-flow__node').filter({ hasText: name }).first(), title = () => page.locator('header h2').first().innerText(), port = (id, p) => page.locator(`[data-port="${id}:${p}"]`);
const view = (name) => page.getByRole('group', { name: 'See the plant as' }).getByRole('button', { name, exact: true }), add = (item) => page.locator(`[data-item="${item}"]`).click(), stages = (p) => p.blocks.filter((b) => b.level === 'stage').map((b) => b.name);
const drag = async (from, to) => { const a = await from.boundingBox(), b = await to.boundingBox(); await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2); await page.mouse.down(); await page.mouse.move((a.x + b.x) / 2, (a.y + b.y) / 2, { steps: 5 }); await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 5 }); await page.mouse.up(); };
const close = async () => { if (await button('Close data').count()) { await button('Close data').click(); await page.waitForTimeout(300); } };
const pick = async (name) => { await close(); await node(name).click(); const data = page.locator('#plant-data'); await data.waitFor({ timeout: 1500 }).catch(() => node(name).click()); await data.waitFor(); await page.waitForTimeout(500); };
try {
  // The program is beige, not grey: more red than blue.
  await put({ ...plant, materials: [], layout: {} }); await page.getByText('Draw the plant').waitFor(); await shot('0-empty');
  const [red, , blue] = (await page.locator('footer').last().evaluate((e) => getComputedStyle(e).backgroundColor)).match(/\d+/g).map(Number); assert.ok(red - blue > 20, `beige, not grey: ${red}, ${blue}`);
  await button('Begin with the equipment').click(); assert.equal(await title(), 'Equipment');

  // Equipment first, without a word about stages. Each one follows the one before it.
  await put(plant); assert.equal(await title(), 'Equipment', 'it opens as it was seen last'); await add('heater'); let p = await until((x) => x.blocks.length === 3 && x.streams.length === 3, 'the heater takes the raw material'); await add('flash_drum'); p = await until((x) => x.blocks.length === 6, 'a second unit'); await add('product'); await add('product');
  p = await until((x) => x.materials.length === 3, 'two products'); const H = p.blocks.find((b) => b.kind === 'heater').id, D = p.blocks.find((b) => b.kind === 'flash_drum').id, [top, low] = p.materials.slice(1).map((m) => m.id); await close();
  assert.equal(await page.locator('.react-flow__edge').count(), 2, 'one line for each stream, from end to end'); await button('Fit').click(); await page.waitForTimeout(300); await drag(port(D, 'vapour'), port(top, 'in')); await until((x) => x.streams.some((s) => s.to.material === top), 'the vapour leaves'); await drag(port(D, 'liquid'), port(low, 'in')); p = await until((x) => x.streams.some((s) => s.to.material === low), 'the liquid leaves');
  assert.deepEqual(stages(p), ['Preparation', 'Separation']); await button('Tidy up').click(); await close(); await button('Fit').click(); await shot('1-equipment'); const whole = (await doc()).layout; assert.ok(whole[`${H}@*`] && whole[`${D}@*`]);
  await button('Open the stage Separation').waitFor();

  // The stages were drawn meanwhile, and are joined. The two views are planes of the pile too.
  await view('Stages').click(); assert.equal(await title(), 'Stages'); await node('Preparation').waitFor(); assert.equal(await page.locator('.react-flow__edge').count(), 4); await shot('2-stages');
  const pile = page.getByRole('list', { name: /^Sheets/ }); await pile.getByRole('button', { name: 'Equipment', exact: true }).click(); assert.equal(await title(), 'Equipment'); await pile.getByRole('button', { name: 'Stages', exact: true }).click(); assert.equal(await title(), 'Stages');
  await pile.getByRole('button', { name: 'Notes', exact: true }).click(); await page.getByText('You are drawing on').waitFor(); await pile.getByRole('button', { name: 'Equipment', exact: true }).click(); assert.equal(await title(), 'Equipment'); assert.equal(await page.getByText('You are drawing on').count(), 0, 'from a sheet straight to the equipment');

  // What is selected goes from one view to the other, and a stage opens from its area.
  await pick('D-101'); await view('Stages').click(); assert.equal(await title(), 'Flash separation'); assert.equal(await page.locator('.react-flow__node.selected').innerText().then((t) => /D-101/.test(t)), true); await view('Equipment').click(); assert.equal(await page.locator('.react-flow__node.selected').count(), 1);
  await button('Open the stage Preparation').click(); assert.equal(await title(), 'Preparation'); await view('Stages').click(); assert.equal(await title(), 'Stages'); await view('Equipment').click();

  // A unit goes to another stage with its streams.
  await pick('H-101'); await shot('3-data'); const names = (x) => x.streams.filter((s) => s.name).map((s) => s.id).sort(), before = names(p); await page.getByLabel('Stage', { exact: true }).selectOption({ label: 'Separation' }); p = await until((x) => stages(x).length === 1, 'it moves, and the empty stage goes'); assert.deepEqual(names(p), before); await page.getByRole('alert').getByText('Removed too, because nothing was left inside: Heating, Preparation.').waitFor(); await page.getByRole('alert').getByRole('button', { name: 'Undo' }).click(); await until((x) => stages(x).length === 2, 'undone');
  await close(); await node('H-101').click(); await page.keyboard.press('Delete'); p = await until((x) => !x.blocks.some((b) => b.id === H), 'deleted'); assert.deepEqual(stages(p), ['Separation']); await page.keyboard.press('Control+z'); await until((x) => x.blocks.some((b) => b.id === H), 'back');

  // Drawings on the sheets belong to their view, the materials follow every unit, and the results have both views.
  await page.locator('#plant-materials-toggle').click(); await page.locator('#plant-tray').getByRole('columnheader', { name: /H-101/ }).waitFor(); await shot('4-materials');
  await page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name: /Results/ }).click(); await page.getByRole('region', { name: 'The plant with its results' }).waitFor(); await node('D-101').waitFor(); await view('Stages').click(); await node('Separation').waitFor(); await view('Equipment').click(); await node('H-101').waitFor(); await shot('5-results');

  // A plant kept before, drawn with stages: what is empty is there, and a stream that waits is taken to its equipment.
  const block = (id, level, parent, kind, name) => ({ id, level, parent, kind, name, basis: { type: 'calculated' }, conditions: {}, template: null });
  await put({ ...plant, blocks: [block('s1', 'stage', null, 'preparation', 'Cook'), block('s2', 'stage', null, 'reaction', 'Ferment'), block('o1', 'operation', 's1', 'heating', 'Warm'), block('h', 'equipment', 'o1', 'heater', 'H-101')], streams: [{ id: 'a', parent: null, name: '1', from: { material: 'raw' }, to: { block: 's1' } }, { id: 'b', parent: null, name: '2', from: { block: 's1' }, to: { block: 's2' } }], layout: { raw: [0, 181], s1: [220, 120], s2: [480, 120], o1: [220, 160], h: [220, 160] } });
  await node('Ferment').waitFor(); await node('Goes to Cook').waitFor(); await shot('6-old'); await drag(port('@a', 'out'), port('h', 'inlet')); await until((x) => x.streams.length === 4, 'the stream reaches the heater'); await drag(port('h', 'outlet'), port('s2', 'in')); p = await until((x) => x.streams.length === 6, 'and leaves it'); assert.equal(p.streams.filter((s) => s.parent === null).length, 2, 'no stream is repeated'); assert.equal(await node('Goes to Cook').count(), 0); assert.deepEqual(p.layout.s1, [220, 120], 'the stages stay where they were');
  await node('Ferment').dblclick(); assert.equal(await title(), 'Ferment');
  await page.setViewportSize({ width: 390, height: 844 }); await view('Equipment').click(); await node('H-101').waitFor(); await shot('7-narrow');
  assert.deepEqual(noise, []); console.log('plants views: stages and equipment, one plant through the screen');
} catch (e) { await shot('failure'); console.log(noise.slice(0, 5)); throw e; } finally { await browser.close(); }
