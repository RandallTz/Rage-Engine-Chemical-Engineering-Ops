// A drawn plant with a recycle, finished and calculated through the screen: fraction of the splitter, its closed outlet, and
// heat duty or outlet temperature. Needs the served frontend (first argument) with its Engine and certified units, and
// Playwright (PLAYWRIGHT_MODULE). PLANTS_SHOTS=folder keeps pictures. The numbers are read from the answer of the Engine.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE ?? 'playwright');
const base = process.argv[2] ?? 'http://localhost:3000', shots = process.env.PLANTS_SHOTS, KEY = 'rage.plant.v1.loop', q = (text, unit) => ({ text, unit });
const block = (id, level, parent, kind, name, conditions = {}) => ({ id, level, parent, kind, name, basis: { type: 'calculated' }, conditions, template: null }), port = (b, p) => ({ block: b, port: p });
const stream = (id, parent, name, from, to) => ({ id, parent, name, from, to });
const plant = { format: 'rage.plant', version: 1, id: 'loop', name: 'Loop', propertyPackage: { id: 'unifac-dortmund-public', version: '1' },
  substances: [{ id: 'sub1', name: 'Ethanol', cas: '64-17-5' }, { id: 'sub2', name: 'Water', cas: '7732-18-5' }],
  materials: [{ id: 'raw', role: 'raw_material', name: 'Mash', state: 'liquid', composition: { basis: 'mole', fractions: { sub1: q('30', 'percent'), sub2: q('70', 'percent') } }, temperature: q('46.85', 'degC'), pressure: q('1.01325', 'bar'), amount: q('1800', 'kg/h'), pieceSize: null }, { id: 'top', role: 'product', name: 'Spirit' }, { id: 'low', role: 'product', name: 'Residue' }],
  blocks: [block('st', 'stage', null, 'separation', 'Separation'), block('op', 'operation', 'st', 'flash', 'Flash'), block('m', 'equipment', 'op', 'mixer', 'M-101'), block('h', 'equipment', 'op', 'heater', 'H-101', { duty: q('50', 'kW') }), block('d', 'equipment', 'op', 'flash_drum', 'D-101', { duty: q('200', 'kW'), pressure: q('1.01325', 'bar') }), block('x', 'equipment', 'op', 'splitter', 'X-101')],
  streams: [stream('s1', null, '1', { material: 'raw' }, { block: 'st' }), stream('s2', null, '2', { block: 'st' }, { material: 'top' }), stream('s3', null, '3', { block: 'st' }, { material: 'low' }), stream('i1', 'st', null, { boundary: 's1' }, { block: 'op' }), stream('i2', 'st', null, { block: 'op' }, { boundary: 's2' }), stream('i3', 'st', null, { block: 'op' }, { boundary: 's3' }),
    stream('e1', 'op', null, { boundary: 'i1' }, port('m', 'inlet1')), stream('e2', 'op', '4', port('m', 'outlet'), port('h', 'inlet')), stream('e3', 'op', '5', port('h', 'outlet'), port('d', 'feed')), stream('e4', 'op', null, port('d', 'vapour'), { boundary: 'i2' }), stream('e5', 'op', '6', port('d', 'liquid'), port('x', 'inlet')), stream('e6', 'op', null, port('x', 'outlet1'), { boundary: 'i3' })],
  layout: { m: [230, 170], h: [380, 170], d: [540, 150], x: [700, 330] } };
const browser = await chromium.launch({ headless: true }), page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage(); page.setDefaultTimeout(20000);
const noise = [], shot = async (name) => { if (shots) { fs.mkdirSync(shots, { recursive: true }); await page.waitForTimeout(600); await page.screenshot({ path: path.join(shots, `loop-${name}.png`) }); } };
page.on('pageerror', (e) => noise.push(String(e))); page.on('console', (m) => { if (m.type() === 'error') noise.push(m.text()); });
let answer = null; page.on('response', async (r) => { if (r.url().endsWith('/plants/result') && r.request().method() === 'POST' && r.ok()) answer = await r.json(); });
const button = (name) => page.getByRole('button', { name, exact: true }), phase = (name) => page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name }).click(), doc = async () => { await page.waitForTimeout(700); return page.evaluate((k) => JSON.parse(localStorage.getItem(k)).document, KEY); };
const said = (text) => page.getByRole('status').filter({ hasText: text }).first().waitFor({ timeout: 90000 }), data = page.locator('#plant-data'), node = (name) => page.locator('.react-flow__node').filter({ hasText: name }), of = (p, id) => p.blocks.find((b) => b.id === id).conditions;
const fill = async (label, text) => { await data.getByLabel(label, { exact: true }).fill(text); await page.keyboard.press('Enter'); }, choose = (label) => data.locator('label').filter({ has: page.locator('input[type=radio]'), hasText: label }).click(), field = (label) => data.getByLabel(label, { exact: true });
const pick = async (name) => { await node(name).click(); await data.getByRole('heading', { level: 2 }).waitFor(); if (await data.getByLabel('Name', { exact: true }).inputValue() !== name) await page.waitForTimeout(400); assert.equal(await data.getByLabel('Name', { exact: true }).inputValue(), name); };
try {
  await page.goto(`${base}/plants`, { timeout: 60000 }); await page.evaluate(([k, v]) => localStorage.setItem(k, v), [KEY, JSON.stringify({ savedAt: new Date().toISOString(), document: plant })]); await page.goto(`${base}/plants/loop?phase=plant`, { timeout: 60000 });
  await node('Separation').dblclick(); await node('Flash').dblclick(); await node('X-101').waitFor(); await page.locator('#plant-data-toggle').or(button('Data of Flash')).first().click();
  // A mixer needs two of its three inlets, whichever they are; the outlet that the Engine refuses is not offered.
  await page.locator('#plant-missing-toggle').click(); await page.getByText('Not connected: a second inlet.').first().waitFor(); await page.locator('#plant-missing-toggle').click();
  await pick('X-101'); await data.getByText('Outlet 2', { exact: true }).waitFor(); assert.equal(await data.getByText('Outlet 3', { exact: true }).count(), 0); assert.equal(await node('X-101').locator('.react-flow__handle').count(), 3);
  await data.getByLabel('Outlet 2', { exact: true }).selectOption({ label: 'M-101 · Inlet 3' }); await page.getByText(/Not connected: a second inlet/).waitFor({ state: 'detached' });
  await page.locator('#plant-missing-toggle').click(); await button('Use these 4 units').click(); await page.locator('#plant-missing-toggle').click();

  // The fraction: needed, kept, and refused by the Engine at its field when it is too large.
  await pick('X-101'); await said('Not ready to calculate'); await fill('Fraction to outlet 2', '0.95'); await field('Fraction to outlet 2').and(page.locator('[aria-invalid=true]')).waitFor(); await fill('Fraction to outlet 2', '0.5'); await said(/^Ready to calculate$/); assert.deepEqual(of(await doc(), 'x').split_fraction, q('0.5', '1')); await shot('1-splitter');

  // Heat duty or outlet temperature. Choosing keeps the value until the other one is written; then it takes its place, also in Undo.
  await pick('H-101'); assert.equal(await field('Heat duty').inputValue(), '50'); await choose('Temperature'); await data.getByText('The heat duty of 50 kW is used until you write the other one.').waitFor(); assert.equal(await field('Heat duty').count(), 0); assert.deepEqual(of(await doc(), 'h'), { duty: q('50', 'kW') });
  await fill('Outlet temperature', '75'); await fill('Outlet temperature', ''); assert.equal(await field('Heat duty').count(), 0, 'a cleared temperature waits for another one'); await fill('Outlet temperature', '75'); assert.deepEqual(of(await doc(), 'h'), { temperature: q('75', 'degC') }); await data.getByText(/A heat duty of .+ gives 75 °C\./).waitFor(); await shot('2-temperature');
  // The heat found is not announced beside a refusal.
  await pick('X-101'); await fill('Fraction to outlet 2', '1.5'); await field('Fraction to outlet 2').and(page.locator('[aria-invalid=true]')).waitFor(); await pick('H-101'); await page.waitForTimeout(1500); assert.equal(await data.getByText(/A heat duty of .+ gives/).count(), 0, 'no heat announced under a refusal'); await button('Undo').click(); await data.getByText(/A heat duty of .+ gives 75 °C\./).waitFor();
  for (let i = 0; i < 3; i += 1) await button('Undo').click(); assert.equal(await field('Heat duty').inputValue(), '50'); for (let i = 0; i < 3; i += 1) await button('Redo').click(); assert.equal(await field('Outlet temperature').inputValue(), '75'); await said(/^Ready to calculate$/);

  // The run, and the recycle closed in it.
  await phase(/Results/); await button('Calculate').click(); await said(/^Calculated$/); const flow = (id) => answer.streams.find((s) => s.id === id), heat = (id) => answer.equipment.find((e) => e.block === id).heat, back = (await doc()).streams.find((s) => s.from.port === 'outlet2');
  assert.ok(Math.abs(flow('e3').temperature - 348.15) < 0.01, 'the wanted temperature'); assert.ok(Math.abs(flow(back.id).massFlow / flow('e5').massFlow - 0.5) < 1e-6, 'the given fraction'); assert.ok(Math.abs(flow('e2').massFlow - flow('s1').massFlow - flow(back.id).massFlow) < 1e-6 * flow('e2').massFlow, 'feed and recycle are mixed');
  assert.ok(Math.abs(answer.balance.mass.relative) < 1e-8 && Math.abs(answer.balance.energy.relative) < 1e-6); assert.deepEqual([heat('m'), heat('x')], [0, 0]); assert.ok(heat('h') > 0);
  const map = page.getByRole('region', { name: 'The plant with its results', exact: true }); for (const name of ['Separation', 'Flash']) if (await map.locator('.react-flow__node').filter({ hasText: 'X-101' }).count() === 0) await map.locator('.react-flow__node').filter({ hasText: name }).first().dblclick();
  await map.locator('.react-flow__node').filter({ hasText: 'X-101' }).waitFor(); await page.getByRole('navigation', { name: 'Result sheets' }).getByRole('button', { name: /Equipment/ }).click(); await page.getByText(/heat found for its outlet temperature/).waitFor(); await page.getByRole('navigation', { name: 'Result sheets' }).getByRole('button', { name: /Streams/ }).click(); await shot('3-results');

  // An outdated table still says how it was calculated, not how the plant is now.
  const how = async (text) => { await phase(/Results/); await page.getByRole('navigation', { name: 'Result sheets' }).getByRole('button', { name: /Equipment/ }).click(); await page.getByRole('row').filter({ hasText: 'H-101' }).filter({ hasText: text }).waitFor(); return page.getByText(/heat found for its outlet temperature/).count(); };
  const kept = await doc(); await phase(/Plant/); await (async () => { for (const name of ['Separation', 'Flash']) if (await node(name).count()) await node(name).dblclick(); })(); await node('X-101').waitFor(); await pick('H-101'); await choose('Heat'); await fill('Heat duty', '50'); assert.deepEqual(of(await doc(), 'h'), { duty: q('50', 'kW') }); assert.equal(await how(/./), 1, 'it was calculated with a temperature');
  await button('Undo').click(); assert.deepEqual(of(await doc(), 'h'), of(kept, 'h'));

  // A plant kept before with both data, or with outlet 3 in use, still opens and shows them.
  const old = await doc(); of(old, 'h').duty = q('50', 'kW'); old.streams.find((s) => s.from.port === 'outlet2').from.port = 'outlet3';
  await page.goto(`${base}/plants`); await page.evaluate(([k, v]) => localStorage.setItem(k, v), [KEY, JSON.stringify({ savedAt: new Date().toISOString(), document: old })]); await page.goto(`${base}/plants/loop?phase=plant`); await node('Separation').dblclick(); await node('Flash').dblclick(); await node('X-101').waitFor(); await page.locator('#plant-data-toggle').or(button('Data of Flash')).first().click();
  await pick('X-101'); await data.getByText('Outlet 3', { exact: true }).waitFor(); await pick('H-101'); await field('Heat duty').waitFor(); await field('Outlet temperature').waitFor(); await data.getByText(/not both/).first().waitFor(); await shot('4-both'); await choose('Heat'); assert.deepEqual(of(await doc(), 'h'), { duty: q('50', 'kW') });
  // A recycle between two stages at one height is a line of its own, below them, and not over the stream that goes forward.
  const two = { ...plant, blocks: [block('a', 'stage', null, 'preparation', 'Prepare'), block('b', 'stage', null, 'separation', 'Divide')], layout: { raw: [0, 181], a: [220, 120], b: [480, 120], top: [760, 181] }, materials: plant.materials.slice(0, 2),
    streams: [stream('s1', null, '1', { material: 'raw' }, { block: 'a' }), stream('s2', null, '2', { block: 'a' }, { block: 'b' }), stream('s3', null, '3', { block: 'b' }, { block: 'a' }), stream('s4', null, '4', { block: 'b' }, { material: 'top' })] };
  await page.goto(`${base}/plants`); await page.evaluate(([k, v]) => localStorage.setItem(k, v), [KEY, JSON.stringify({ savedAt: new Date().toISOString(), document: two })]);
  for (const place of ['plant', 'results']) {
    await page.goto(`${base}/plants/loop?phase=${place}`); await node('Divide').first().waitFor(); await page.waitForTimeout(600); const boxes = await Promise.all(['Prepare', 'Divide'].map((name) => node(name).first().boundingBox())), line = (id) => page.locator(`.react-flow__edge[data-id="${id}"] .react-flow__edge-path`).boundingBox(), forward = await line('s2'), returning = await line('s3'), floor = Math.max(...boxes.map((b) => b.y + b.height));
    assert.ok(returning.y + returning.height > floor + 10, `${place}: the recycle goes below the stages`); assert.ok(forward.y + forward.height < floor, `${place}: the other stream does not`); const canvas = await page.locator('.react-flow').boundingBox(); assert.ok(returning.y + returning.height < canvas.y + canvas.height, `${place}: the recycle is in view`); await shot(`5-stages-${place}`);
  }
  // Low windows: the stages and the lines below them are fitted together, also with two recycles and with a node beside the source.
  const three = { ...two, blocks: [...two.blocks, block('c', 'stage', null, 'finishing', 'Finish')], layout: { raw: [0, 181], a: [220, 120], b: [480, 120], c: [740, 120], top: [1000, 181] }, streams: [stream('s1', null, '1', { material: 'raw' }, { block: 'a' }), stream('s2', null, '2', { block: 'a' }, { block: 'b' }), stream('s5', null, '5', { block: 'b' }, { block: 'c' }), stream('s4', null, '4', { block: 'c' }, { material: 'top' }), stream('s3', null, '3', { block: 'c' }, { block: 'a' }), stream('s6', null, '6', { block: 'b' }, { block: 'a' })] };
  const one = { ...three, streams: three.streams.slice(0, 5) }, plain = { ...three, streams: three.streams.slice(0, 4) }, size = {};
  for (const [name, kept] of [['none', plain], ['one', one], ['two', three]]) for (const height of [640, 560]) {
    await page.goto(`${base}/plants`); await page.evaluate(([k, v]) => localStorage.setItem(k, v), [KEY, JSON.stringify({ savedAt: new Date().toISOString(), document: kept })]); await page.setViewportSize({ width: 1280, height }); await page.goto(`${base}/plants/loop?phase=plant`); await node('Finish').first().waitFor(); await page.waitForTimeout(700);
    size[`${name} ${height}`] = parseInt(await page.locator('[role=group][aria-label=View]').getByRole('button', { name: /percent/ }).textContent(), 10); const canvas = await page.locator('.react-flow').boundingBox(), head = await page.locator('#plant-data-toggle').or(button('Tidy up')).first().boundingBox();
    for (const box of [...await Promise.all(['Prepare', 'Divide', 'Finish'].map((n) => node(n).first().boundingBox())), ...await Promise.all((await page.locator('.react-flow__edge-path').all()).map((p) => p.boundingBox()))]) assert.ok(box.y >= head.y + head.height - 1 && box.y + box.height <= canvas.y + canvas.height + 1, `${name} ${height}: everything is in view, below the title`); await shot(`6-low-${name}-${height}`);
  }
  console.log('fit in low windows, percent:', JSON.stringify(size)); await page.setViewportSize({ width: 1440, height: 900 });
  assert.deepEqual(noise, []); console.log('plants recycle: mixer, splitter, recycle and wanted temperature through the screen');
} catch (e) { await shot('failure'); console.log(noise.slice(0, 5)); throw e; } finally { await browser.close(); }
