// The sheets beside one calculation, through the screen: mixture diagram, units, kept result, versions and a study. Needs the
// served frontend (first argument) with its Engine, and Playwright (PLAYWRIGHT_MODULE). PLANTS_SHOTS=folder keeps pictures.
// The numbers are compared with the answers of the Engine, never fixed here.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE ?? 'playwright');
const base = process.argv[2] ?? 'http://localhost:3000', shots = process.env.PLANTS_SHOTS, KEY = 'rage.plant.v1.study', q = (text, unit) => ({ text, unit });
const block = (id, level, parent, kind, name, conditions = {}) => ({ id, level, parent, kind, name, basis: { type: 'calculated' }, conditions, template: null });
const inside = (id, parent, from, to) => ({ id, parent, name: null, from, to }), outer = (id, name, from, to) => ({ id, parent: null, name, from, to });
const plant = { format: 'rage.plant', version: 1, id: 'study', name: 'Warm wine', propertyPackage: { id: 'unifac-dortmund-public', version: '1' },
  substances: [{ id: 'sub1', name: 'Ethanol', cas: '64-17-5' }, { id: 'sub2', name: 'Water', cas: '7732-18-5' }],
  materials: [{ id: 'raw1', role: 'raw_material', name: 'Wine', state: 'liquid', composition: { basis: 'mole', fractions: { sub1: q('30', 'percent'), sub2: q('70', 'percent') } }, temperature: q('46.85', 'degC'), pressure: q('1.01325', 'bar'), amount: q('1800', 'kg/h'), pieceSize: null }, { id: 'product1', role: 'product', name: 'Warm wine out' }],
  blocks: [block('stage1', 'stage', null, 'preparation', 'Heating'), block('op1', 'operation', 'stage1', 'heating', 'Heat'), block('eq1', 'equipment', 'op1', 'heater', 'H-101', { duty: q('25', 'kW') })],
  streams: [outer('s1', '1', { material: 'raw1' }, { block: 'stage1' }), outer('s2', '2', { block: 'stage1' }, { material: 'product1' }), inside('s5', 'stage1', { boundary: 's1' }, { block: 'op1' }), inside('s6', 'stage1', { block: 'op1' }, { boundary: 's2' }),
    inside('s10', 'op1', { boundary: 's5' }, { block: 'eq1', port: 'inlet' }), inside('s11', 'op1', { block: 'eq1', port: 'outlet' }, { boundary: 's6' })], layout: { raw1: [0, 181], stage1: [220, 120], product1: [480, 181] } };
const browser = await chromium.launch({ headless: true }), context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true }), page = await context.newPage(); page.setDefaultTimeout(20000);
const noise = [], shot = async (name) => { if (shots) { fs.mkdirSync(shots, { recursive: true }); await page.waitForTimeout(500); await page.screenshot({ path: path.join(shots, `study-${name}.png`) }); } };
page.on('pageerror', (e) => noise.push(String(e))); page.on('console', (m) => { if (m.type() === 'error') noise.push(m.text()); });
const answers = []; page.on('response', async (r) => { if (r.url().endsWith('/plants/result') && r.request().method() === 'POST' && r.ok()) answers.push(await r.json()); });
const button = (name) => page.getByRole('button', { name, exact: true }), phase = (name) => page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name }).click(), sheet = (name) => page.getByRole('navigation', { name: 'Result sheets' }).getByRole('button', { name }).click();
const said = (text) => page.getByRole('status').filter({ hasText: text }).first().waitFor({ timeout: 90000 }), region = (name) => page.getByRole('region', { name, exact: true }), number = (x) => Number(x.toPrecision(6)).toLocaleString('en', { maximumFractionDigits: 10 });
const doc = () => page.evaluate((k) => JSON.parse(localStorage.getItem(k)).document, KEY), kept = () => page.evaluate(() => JSON.parse(localStorage.getItem('rage.plant-results.v1.study')).document);
try {
  await page.goto(`${base}/plants`, { timeout: 60000 }); await page.evaluate(([k, v]) => localStorage.setItem(k, v), [KEY, JSON.stringify({ savedAt: new Date().toISOString(), document: plant })]);
  // The mixture, before any calculation. It changes nothing in the plant.
  await page.goto(`${base}/plants/study?phase=setup`, { timeout: 60000 }); await page.getByRole('navigation', { name: 'Setup steps' }).getByRole('button', { name: /Behaviour/ }).click(); assert.equal(await page.getByLabel('Pressure', { exact: true }).last().inputValue(), '1.01325', 'the pressure of the feed');
  const before = JSON.stringify(await doc()), asked = page.waitForResponse((r) => r.url().endsWith('/diagramas/trazar') && r.request().method() === 'POST', { timeout: 60000 }); await button('Draw').click(); const drawn = await (await asked).json(), azeotrope = drawn.puntosEspeciales.find((e) => e.tipo === 'azeotropo');
  await page.getByText(`Azeotrope at ${number(azeotrope.T - 273.15)} °C with ${number(azeotrope.xEje)} of Ethanol in moles`, { exact: false }).waitFor(); await shot('1-mixture');
  const chart = page.getByRole('group', { name: 'Temperature against Mole fraction of Ethanol' }); await chart.focus(); await page.keyboard.press('ArrowRight'); await page.getByRole('status').filter({ hasText: `Liquid. Mole fraction of Ethanol: 0. Temperature, °C: ${number(drawn.puntos.find((p) => p.xEje === 0).T - 273.15)}.` }).waitFor({ state: 'attached' });
  await page.getByText('Values of the diagram').click(); assert.equal(await page.locator('details table tbody tr').count(), drawn.puntos.length); assert.equal(JSON.stringify(await doc()), before, 'only for looking');
  await page.locator('form').getByText('Temperature', { exact: true }).click(); await button('Draw').click(); await page.getByText('Write the temperature, for example 60.').waitFor(); await page.locator('#mixture-value').fill('900'); await button('Draw').click(); await page.getByText(/outside the range of the property method/).waitFor();

  // One calculation, in the units of a plant and in SI, and the table for a spreadsheet.
  await phase(/Plant/); await page.locator('#plant-missing-toggle').click(); await button('Use this unit').click(); await said('Ready to calculate'); await phase(/Results/); await button('Calculate').click(); await said(/^Calculated$/); const one = answers.at(-1), out = one.streams.find((s) => s.id === 's2');
  const card = region('What leaves the plant').getByRole('listitem').filter({ hasText: 'Warm wine out' }); assert.match(await card.innerText(), new RegExp(`${number(out.massFlow * 3600)}[\\s\\S]*kg/h[\\s\\S]*${number(out.temperature - 273.15).replace('.', '\\.')} °C`)); await shot('2-summary');
  await sheet(/Streams/); const row = region('Streams').getByRole('row', { name: /^2 / }); assert.ok((await row.innerText()).includes(number(out.temperature - 273.15))); await button('SI').click(); assert.ok((await row.innerText()).includes(number(out.temperature))); await button('Plant units').click(); await shot('3-streams');
  const fraction = async (value) => region('Composition of the streams').getByRole('row', { name: /^2 / }).getByRole('cell', { name: number(value), exact: true }).waitFor(); const ethanol = out.substances.find((s) => s.substance === 'sub1'); await fraction(ethanol.massFraction); await button('Moles').click(); await fraction(ethanol.moleFraction);
  const [file] = await Promise.all([page.waitForEvent('download'), button('Download table').click()]), csv = fs.readFileSync(await file.path(), 'utf8'); assert.equal(file.suggestedFilename(), 'warm-wine-results.csv'); assert.match(csv, /Temperature \(°C\)/); assert.ok(csv.includes(String(out.temperature - 273.15)));
  await sheet(/Equipment/); await region('Equipment').getByRole('cell', { name: '25', exact: true }).waitFor(); await sheet(/Balances/); await region('Balance of each substance').waitFor(); await shot('4-balances');

  // The drawing stays above the tables with the values on it: what is picked there is found in its table.
  const map = region('The plant with its results'), brief = (x) => Number(x.toPrecision(4)).toLocaleString('en', { maximumFractionDigits: 6 }); await map.getByText(`${brief(out.temperature - 273.15)} °C`, { exact: true }).waitFor(); assert.equal(await map.locator('.react-flow__node.draggable').count(), 0, 'only to read');
  await map.locator('.react-flow__node').filter({ hasText: 'Warm wine out' }).click(); await region('Streams').locator('tr[data-on=true]').getByRole('rowheader', { name: '2', exact: true }).waitFor();
  await map.locator('.react-flow__node').filter({ hasText: 'Heating' }).dblclick(); await map.getByRole('navigation', { name: 'Level' }).getByText('Heating').waitFor(); await map.locator('.react-flow__node').filter({ hasText: 'Heat' }).nth(0).waitFor(); await map.locator('.react-flow__node').filter({ hasText: '1 unit' }).dblclick();
  await map.getByText(`${brief(one.equipment[0].heat / 1000)} kW, ${brief(one.equipment[0].temperature - 273.15)} °C`).waitFor(); await map.locator('.react-flow__node').filter({ hasText: 'H-101' }).click(); await region('Equipment').locator('tr[data-on=true]').getByText('H-101').waitFor(); await shot('9-map-equipment');
  await button('Hide the plant').click(); assert.equal(await map.count(), 0); await button('Show the plant').click(); await map.getByRole('button', { name: 'Stages' }).click(); await sheet(/Summary/);

  // It is there after a reload, and a version of it can be compared and brought back.
  assert.equal((await kept()).last.result.sourceSignature, one.sourceSignature); await page.reload(); await said(/^Calculated$/); await card.waitFor(); assert.equal(answers.length, 1, 'nothing was calculated again');
  await sheet(/Versions/); await page.getByLabel('Name', { exact: true }).fill('First'); await button('Keep this version').click(); await page.getByText('The plant is now the version “First”.').waitFor();

  // The study: each point is a calculation of the Engine, and one of them goes to the plant with its result.
  await sheet(/Study/); await page.getByLabel('Change', { exact: true }).selectOption({ label: 'H-101: heat duty' }); await button('Calculate the study').click(); await page.getByText('Write the first and the last value.').waitFor();
  await page.getByLabel('From', { exact: true }).fill('10'); await page.getByLabel('To', { exact: true }).fill('40'); await page.getByLabel('Points', { exact: true }).fill('3'); await button('Calculate the study').click(); await said('Calculating point 1 of 3'); await said('3 points calculated');
  const points = answers.slice(-3), study = region('Result of the study'); assert.equal(answers.length, 4); assert.deepEqual(points.map((p) => p.equipment[0].heat), [10000, 25000, 40000]); await page.getByLabel('Show', { exact: true }).selectOption('H-101');
  for (const p of points) await study.getByRole('cell', { name: number(p.equipment[0].temperature - 273.15), exact: true }).waitFor(); assert.ok(points[0].equipment[0].temperature < points[2].equipment[0].temperature); assert.ok(Math.abs(points[1].equipment[0].temperature - one.equipment[0].temperature) < 1e-6, 'the same data give the same result'); await shot('5-study');
  await button('Use 40 kW in the plant').click(); await said(/^Calculated$/); assert.equal((await kept()).last.result.equipment[0].heat, 40000); await page.waitForTimeout(500); assert.equal((await doc()).blocks[2].conditions.duty.text, '40'); assert.equal(answers.length, 4, 'its result was already calculated');
  await sheet(/Versions/); await page.getByLabel('Name', { exact: true }).fill('More heat'); await button('Keep this version').click(); const table = region('Comparison'); await table.getByRole('row', { name: /H-101, heat duty/ }).getByRole('cell', { name: '40 kW' }).waitFor();
  const hot = table.getByRole('row', { name: /^H-101, temperature/ }); for (const p of [one, points[2]]) assert.ok((await hot.innerText()).includes(number(p.equipment[0].temperature - 273.15))); await shot('6-versions');
  await button('Go back to First').click(); await page.getByText('The plant is now the version “First”.').waitFor(); await said(/^Calculated$/); await page.waitForTimeout(500); assert.equal((await doc()).blocks[2].conditions.duty.text, '25'); await button('Undo').click(); await page.getByText('The plant is now the version “More heat”.').waitFor(); await said(/^Calculated$/);

  // A value of the study goes to the plant only while the datum exists in the unit of the study: 40 kW is never written as 40 W, and a cleared datum is not invented.
  const open = async () => { await phase(/Results/); await sheet(/Equipment/); await region('Equipment').getByRole('button', { name: 'H-101' }).click(); }, data = page.locator('#plant-data'), offered = () => study.getByRole('button', { name: /in the plant$/ }).count();
  const put = async (label, text, held) => { await open(); await data.getByLabel(label, { exact: true }).fill(text); await page.keyboard.press('Enter'); await page.waitForTimeout(500); assert.deepEqual((await doc()).blocks[2].conditions.duty ?? null, held); await phase(/Results/); await sheet(/Study/); };
  await sheet(/Study/); assert.equal(await offered(), 2);
  for (const [label, text, held] of [['Heat duty, unit', 'W', q('40', 'W')], ['Heat duty', '', null]]) { await put(label, text, held); await study.getByText(/no longer has this value in the unit of the study/).waitFor(); assert.equal(await offered(), 0); assert.equal(await study.getByText('In the plant', { exact: true }).count(), 0); }
  await open(); await data.getByLabel('Heat duty, unit', { exact: true }).fill('kW'); await put('Heat duty', '40', q('40', 'kW')); assert.equal(await offered(), 2);

  // Other data outdate the study; a stopped study keeps its points; a point that cannot be calculated says why.
  await sheet(/Study/); await page.getByLabel('Change', { exact: true }).selectOption({ label: 'H-101: heat duty' }); await page.getByLabel('From', { exact: true }).fill('20'); await page.getByLabel('To', { exact: true }).fill('4000'); await page.getByLabel('Points', { exact: true }).fill('4'); await button('Calculate the study').click();
  await said('1 of 4 points have a result'); const refusals = await study.locator('tbody td[colspan]').allInnerTexts(); assert.ok(refusals.length >= 2 && refusals.every((t) => t.length > 20 && !/not complete/.test(t)), 'each one with its own reason'); await study.locator('tbody tr').last().scrollIntoViewIfNeeded(); await shot('7-refused');
  await page.getByLabel('To', { exact: true }).fill('30'); await button('Calculate the study').click(); await said('Calculating point 2 of 4'); await button('Stop').click(); await said(/Stopped after [123] of 4 points/);
  await page.setViewportSize({ width: 390, height: 844 }); for (const name of [/Summary/, /Versions/, /Study/]) { await sheet(name); assert.ok(await page.getByRole('navigation', { name: 'Result sheets' }).getByRole('button', { name }).evaluate((b) => { const r = b.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; }), 'every sheet is in view'); } await shot('8-narrow'); assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'nothing is wider than a narrow window');
  // Deleting the plant deletes what was kept of it.
  await page.setViewportSize({ width: 1440, height: 900 }); await page.getByRole('link', { name: 'All plants' }).click(); await button('Delete Warm wine').click(); await button('Delete').click(); await page.getByText('Deleted "Warm wine".').waitFor(); assert.equal(await page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith('rage.plant')).filter((k) => !k.includes('units')).length), 0);
  assert.deepEqual(noise, []); console.log('plants studies: mixture, units, kept result, study and versions through the screen');
} catch (e) { await shot('failure'); console.log(noise.slice(0, 5)); throw e; } finally { await browser.close(); }
