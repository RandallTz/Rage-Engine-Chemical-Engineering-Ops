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
// Repairs of the review of the connection. Each case has a browser context, and so a plant, of its own.
const open = async (plant, phase, { size = [1440, 900], routes = {} } = {}) => {
  const p = await (await browser.newContext({ viewport: { width: size[0], height: size[1] } })).newPage(); p.setDefaultTimeout(20000); for (const [url, f] of Object.entries(routes)) await p.route(`**${url}`, f);
  await p.goto(`${base}/plants`, { timeout: 60000 }); await p.evaluate(([k, v]) => localStorage.setItem(k, v), [KEY, JSON.stringify({ savedAt: new Date().toISOString(), document: plant })]); await p.goto(`${base}/plants/calc?phase=${phase}`, { timeout: 60000 });
  return { p, button: (name) => p.getByRole('button', { name, exact: true }), status: (t) => p.getByRole('status').filter({ hasText: t }).first().waitFor({ timeout: 90000 }), nav: () => p.getByRole('navigation', { name: 'Phases' }).innerText(), close: () => p.context().close() };
};
const changed = (plant, f) => { const copy = structuredClone(plant); f(copy); return copy; }, focus = (p) => p.evaluate(() => document.activeElement.tagName);
const cases = (full) => ({
  ...Object.fromEntries([['mixed units', q('0.3', '1'), q('80', 'percent')], ['a sum of 110%', q('30', 'percent'), q('80', 'percent')]].map(([name, sub1, sub2]) => [`a composition that the Engine refuses is never complete: ${name}`, async () => {
    const { p, status, nav, close } = await open(changed(full, (x) => { x.materials[0].composition.fractions = { sub1, sub2 }; }), 'plant'); await status('Not ready to calculate'); assert.doesNotMatch(await nav(), /\bComplete\b/); assert.match(await nav(), /to complete/);
    await p.locator('#plant-missing-toggle').click(); assert.equal(await p.getByText('The plant is complete').count(), 0); await p.getByRole('navigation', { name: 'Phases' }).getByRole('button').first().click(); await p.getByRole('navigation', { name: 'Setup steps' }).getByRole('button', { name: /Feed and product.*to complete/ }).waitFor(); assert.equal(await p.getByText('Setup is complete').count(), 0); await close(); }])),
  async 'a negative fraction is refused where it is written and never kept'() {
    const { p, close } = await open(full, 'setup'); await p.getByRole('navigation', { name: 'Setup steps' }).getByRole('button', { name: /Feed and product/ }).click(); await p.getByLabel('Fraction of Ethanol', { exact: true }).fill('-20'); await p.keyboard.press('Enter'); await p.getByText('Expected a value that is not negative.').waitFor(); await p.waitForTimeout(900);
    assert.equal(await p.evaluate((k) => JSON.parse(localStorage.getItem(k)).document.materials[0].composition.fractions.sub1.text, KEY), '30'); await close(); },
  async 'a feed below the pressure of its vessel says that a pump is needed, and it can still be calculated'() {
    const { p, status, close } = await open(changed(full, (x) => { x.materials[0].pressure = q('0.95', 'bar'); }), 'setup'); await p.getByRole('navigation', { name: 'Setup steps' }).getByRole('button', { name: /Feed and product/ }).click();
    await p.getByRole('article', { name: 'Mash' }).getByText(/arrives at .* needs a pump/).waitFor(); await p.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name: /Plant/ }).click(); await status('Ready to calculate'); await close(); },
  async 'a pressure that would empty a vessel is refused before the run, on its equipment, with what to change'() {
    const { p, button, status, close } = await open(changed(full, (x) => { x.materials[0].amount = q('1300', 'kg/h'); x.blocks.find((b) => b.id === 'eq2').conditions.pressure = q('1.03', 'bar'); }), 'plant'); await status('Not ready to calculate'); assert.equal(await button('Calculate').count(), 0);
    await p.locator('#plant-missing-toggle').click(); const said = p.locator('#plant-tray').getByText(/D-101.*would empty and has no steady state\. Lower its pressure to 1\.0\d\d bar or less or feed more/).first(); await said.waitFor(); await said.click(); await p.locator('#plant-data').getByText(/would empty and has no steady state/).first().waitFor();
    const field = p.locator('#plant-data').getByLabel('Pressure', { exact: true }); assert.equal(await field.evaluate((e) => document.activeElement === e), true, 'the refusal leads to the pressure'); assert.equal(await field.getAttribute('aria-invalid'), 'true');
    assert.match(await field.evaluate((e) => document.getElementById(e.getAttribute('aria-describedby')).textContent), /would empty/); const box = await field.boundingBox(), panel = await p.locator('#plant-data').boundingBox(); assert.ok(box.y >= panel.y && box.y + box.height <= panel.y + panel.height, 'the pressure is in view');
    await field.fill('1.018'); await p.keyboard.press('Enter'); await status('Ready to calculate'); assert.equal(await field.getAttribute('aria-invalid'), 'false'); await p.locator('#plant-data').getByText(/Its liquid level would be very low/).waitFor(); await close(); },
  // 10 % ethanol at 300 K and 100 kW: the case of the review of 15d5851.
  async 'a drum without vapour shows an empty stream, never a zero composition'() {
    const { p, button, status, close } = await open(changed(full, (x) => { Object.assign(x.materials[0], { temperature: q('300', 'K'), composition: { basis: 'mole', fractions: { sub1: q('10', 'percent'), sub2: q('90', 'percent') } } }); x.blocks.find((b) => b.id === 'eq1').conditions.duty = q('1', 'kW'); x.blocks.find((b) => b.id === 'eq2').conditions.duty = q('100', 'kW'); }), 'results'); await status('Ready to calculate'); await button('Calculate').click(); await status(/^Calculated$/);
    assert.equal(await p.getByText(/no vapour forms at these conditions/).count(), 1); await p.getByRole('columnheader', { name: /Spirit.*nothing flows/ }).waitFor(); assert.ok(await p.getByText('unknown', { exact: true }).count() >= 2); await close(); },
  async 'a run that fails after a new name still says so'() {
    let fail; const { p, button, status, close } = await open(full, 'plant', { routes: { '/modelo/resolver': (r) => { fail = () => r.fulfill({ status: 500, contentType: 'application/json', headers: { 'access-control-allow-origin': '*' }, body: JSON.stringify({ detail: { message: 'Failed on purpose.', path: 'flowsheet.connections.s2.from' } }) }); } } });
    await status('Ready to calculate'); await button('Calculate').click(); await status('Solving the equations'); await p.locator('.react-flow__node', { hasText: 'Heating' }).click(); await p.locator('#plant-data').getByLabel('Name', { exact: true }).fill('Renamed'); await p.keyboard.press('Enter'); await p.locator('.react-flow__node', { hasText: 'Renamed' }).waitFor(); await p.waitForTimeout(1200);
    fail(); await status('The calculation failed'); await p.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name: /Results/ }).click(); await p.getByText('Failed on purpose.').waitFor();
    await button('Go to stream 2').click(); await p.locator('#plant-data').getByRole('heading', { name: '2', exact: true }).waitFor(); await close(); },
  async 'another plant never shows the answer of the previous one'() {
    const { p, status, close } = await open(plant, 'plant', { routes: { '/plants/calculation': (r) => (r.request().postData()?.includes('"id":"other"') ? undefined : r.continue()) } }); await status('Not ready to calculate'); await p.locator('#plant-missing-toggle').click(); await p.getByRole('region', { name: 'Units proposed by the Engine' }).waitFor(); await p.waitForTimeout(900);
    await p.evaluate(([v]) => localStorage.setItem('rage.plant.v1.other', v), [JSON.stringify({ savedAt: new Date().toISOString(), document: { ...full, id: 'other', name: 'Other plant' } })]); await p.getByRole('link', { name: 'All plants' }).click(); await p.getByRole('link', { name: 'Other plant' }).first().click();
    await p.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name: /Plant/ }).click(); await status('Checking'); await p.locator('#plant-missing-toggle').click(); await p.waitForTimeout(600); assert.equal(await p.getByRole('region', { name: 'Units proposed by the Engine' }).count(), 0); assert.doesNotMatch(await p.locator('main').innerText(), /Choose the published unit|is complete/); await close(); },
  async 'nothing says calculated before a run'() {
    const { p, status, close } = await open(full, 'plant'); await status('Ready to calculate'); assert.doesNotMatch(await p.locator('.react-flow').innerText(), /calculated/i); assert.equal(await p.locator('.react-flow__node').getByText('To calculate').count(), 2);
    await p.locator('.react-flow__node', { hasText: 'Heating' }).dblclick(); await p.locator('.react-flow__node').getByText('1 unit, to calculate').waitFor(); assert.doesNotMatch(await p.locator('.react-flow').innerText(), /calculated/i); await close(); },
  async 'a double click starts one run, a cancellation is said, and the end keeps the focus'() {
    const { p, button, status, close } = await open(full, 'results'); await button('Calculate').dblclick(); await p.waitForTimeout(900); assert.equal(await button('Cancel').count(), 1, 'still running'); await button('Cancel').click(); await status('Cancelled, ready to calculate again');
    await button('Calculate again').focus(); await p.keyboard.press('Enter'); await status(/^Calculated$/); await p.waitForTimeout(200); assert.notEqual(await focus(p), 'BODY', 'the focus stays in the page'); await close(); },
  async 'the focus stays after a run in the plant'() { const { p, button, status, close } = await open(full, 'plant'); await status('Ready to calculate'); await button('Calculate').focus(); await p.keyboard.press('Enter'); await status(/^Calculated$/); await p.waitForTimeout(200); assert.equal(await focus(p), 'BUTTON'); await close(); },
  ...Object.fromEntries([['older', (r) => r.fulfill({ status: 404, contentType: 'application/json', headers: { 'access-control-allow-origin': '*' }, body: '{"detail":"Not Found"}' }), /older than this screen/], ['down', (r) => r.abort(), /does not answer/]].map(([name, answer, text]) => [`a calculation service that is ${name} is named`, async () => {
    const { p, nav, close } = await open(full, 'results', { routes: { '/plants/calculation': (r) => (r.request().method() === 'OPTIONS' ? r.continue() : answer(r)) } }); await p.getByText(text).first().waitFor(); const all = await p.locator('main').innerText(); assert.doesNotMatch(all, /Not Found|\bchecking\b|needs the missing data/); assert.match(all, /not checked/); assert.doesNotMatch(await nav(), /\bComplete\b/);
    await p.getByRole('navigation', { name: 'Phases' }).getByRole('button').first().click(); await p.getByRole('navigation', { name: 'Setup steps' }).getByRole('button', { name: /Feed and product.*Not checked/ }).click(); await p.getByText(text).first().waitFor(); await shotOf(p, `8-service-${name}`); await close(); }])),
  async 'a long name leaves room for the values at 390 px'() {
    const { p, close } = await open(changed(full, (x) => { x.substances[0].name = 'Averyveryverylongsubstancenamewithoutanyspaceatalltoseewhathappens'; }), 'results', { size: [390, 844] }); const cell = p.getByRole('cell', { name: '1,800' }); await cell.waitFor(); await cell.scrollIntoViewIfNeeded();
    const name = await p.getByRole('rowheader', { name: /^Avery/ }).first().boundingBox(), value = await cell.boundingBox(); assert.ok(name.width < 175, `${name.width}`); assert.ok(value.x >= name.x + name.width - 1 && value.x + value.width <= 390, 'the value is seen beside the name'); await shotOf(p, '9-long-name'); await close(); },
});
const shotOf = async (p, name) => { if (shots) await p.screenshot({ path: path.join(shots, `calc-${name}.png`) }); };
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
  await tray.getByRole('button', { name: /Give its heat duty/ }).click(); const data = page.locator('#plant-data'); await data.getByText('Give its heat duty.').waitFor(); await data.getByText(/^The Engine takes it as/).waitFor(); await shot('2-unit');
  await data.getByLabel('Heat duty', { exact: true }).or(data.getByLabel('Duty', { exact: true })).first().fill('200'); await page.keyboard.press('Enter'); await said('Ready to calculate'); await page.waitForTimeout(900); const full = await doc();

  // Cancel leaves no result; the next run ends.
  await button('Calculate').click(); await button('Cancel').waitFor(); await page.waitForTimeout(800); await button('Cancel').click(); await said('Cancelled, ready to calculate again'); assert.equal(answer, null);
  await button('Calculate again').click(); await said('Solving the equations'); await shot('3-running'); await said(/^Calculated$/); await phase(/Plant/).click(); await page.getByRole('button', { name: /^Back to Stages/ }).click(); await page.locator('.react-flow__node', { hasText: 'Spirit' }).getByText('kg/h').waitFor(); await shot('4-calculated-plant');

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
  const failed = []; await Promise.all(Object.entries(cases(full)).map(async ([name, f]) => { try { await f(); console.log(`ok ${name}`); } catch (e) { failed.push(name); console.log(`FAILED: ${name}\n${e.stack}`); } })); assert.deepEqual(failed, []);
  console.log('plants calculation: one plant calculated through the screen');
} catch (e) { await shot('failure'); console.log(noise.slice(0, 5)); throw e; } finally { await browser.close(); }
