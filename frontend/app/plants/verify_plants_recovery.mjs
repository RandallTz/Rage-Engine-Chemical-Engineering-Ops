// What /plants does when something goes wrong or the window is narrow: changes that cannot be saved, a plant deleted or
// damaged in another window, inherited identities, kept declarations, fields in use, and widths of 700 and 390 px.
// Same needs as verify_plants_screen.mjs: served frontend (first argument) with its API, and Playwright (PLAYWRIGHT_MODULE).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE ?? 'playwright');
const base = process.argv[2] ?? 'http://localhost:3000', shots = process.env.PLANTS_SHOTS, KEY = 'rage.plant.v1.';
const browser = await chromium.launch({ headless: true });
const quantity = (text, unit) => ({ text, unit });
const plantOf = (id, [sub, raw, stage] = ['sub1', 'raw1', 'stage1']) => ({ format: 'rage.plant', version: 1, id, name: 'Trial', substances: [{ id: sub, name: 'Water', cas: '7732-18-5' }, { id: 'sub2', name: 'Starch', cas: null }], propertyPackage: null,
  materials: [{ id: raw, role: 'raw_material', name: 'Potato', state: 'solid', composition: { basis: 'mass', fractions: { [sub]: quantity('0.9', '1'), sub2: quantity('10', 'percent') } }, temperature: null, pressure: null, amount: null, pieceSize: null }],
  blocks: [{ id: stage, level: 'stage', parent: null, kind: 'reaction', name: 'Reaction', basis: { type: 'assumed', declarations: [{ id: 'd1', kind: 'energy_use', value: quantity('3', 'kWh/t'), source: 'A book' }] }, conditions: {}, template: null }], streams: [], layout: {} });
const noise = [], shot = async (page, name) => { if (shots) { fs.mkdirSync(shots, { recursive: true }); await page.screenshot({ path: path.join(shots, `${name}.png`) }); } };
async function open(id, phase, ids, viewport = { width: 1440, height: 900 }) {
  const context = await browser.newContext({ viewport, acceptDownloads: true }), page = await context.newPage(); page.setDefaultTimeout(8000);
  page.on('pageerror', (e) => noise.push(String(e))); page.on('console', (m) => { if (m.type() === 'error') noise.push(m.text()); });
  await page.goto(`${base}/plants`);
  await page.evaluate(([k, v]) => localStorage.setItem(k, v), [KEY + id, JSON.stringify({ savedAt: new Date().toISOString(), document: plantOf(id, ids) })]);
  await page.reload(); await page.getByRole('link', { name: 'Trial' }).click(); await page.getByRole('heading', { level: 1, name: 'Trial' }).waitFor();
  if (phase === 'substances') await phaseButton(page, /Setup/).click();
  if (phase === 'plant') { await phaseButton(page, /Plant/).click(); await page.locator('.react-flow__node').first().waitFor(); }
  return { context, page };
}
const phaseButton = (page, name) => page.getByRole('navigation', { name: 'Phases' }).getByRole('button', { name });
const button = (page, name) => page.getByRole('button', { name, exact: true });
const stored = (page, id) => page.evaluate((k) => { const v = localStorage.getItem(k); try { return v && JSON.parse(v).document; } catch { return v; } }, KEY + id);
const until = async (f, text) => { const end = Date.now() + 6000; do { const v = await f(); if (v) return v; await new Promise((r) => setTimeout(r, 60)); } while (Date.now() < end); assert.fail(text); };
const breakStorage = (page) => page.evaluate(() => { const real = Storage.prototype.setItem; window.__restore = () => { Storage.prototype.setItem = real; }; Storage.prototype.setItem = () => { throw new DOMException('full', 'QuotaExceededError'); }; });
// The end of the entry animation, however long the machine takes to draw it.
const settled = (page, selector) => page.locator(selector).evaluate((e) => Promise.all(e.getAnimations().map((a) => a.finished.catch(() => {}))));
const toggleOf = (page, id) => page.locator(`#plant-${id}-toggle`);
const add = async (page, item) => { if (await toggleOf(page, 'add').getAttribute('aria-expanded') !== 'true') await toggleOf(page, 'add').click(); await page.locator(`[data-item="${item}"]`).click(); };
const pick = async (page, name) => { const close = button(page, 'Close data'); if (await close.count()) await close.click(); await page.locator('.react-flow__node', { hasText: name }).click(); await close.waitFor(); await page.waitForTimeout(550); };
const downloaded = async (page, action) => { const wait = page.waitForEvent('download'); await action(); return fs.readFileSync(await (await wait).path(), 'utf8'); };

const cases = {
  async 'changes that cannot be saved are not lost by leaving'() {
    const { context, page } = await open('p1', 'plant'), asked = []; page.on('dialog', async (d) => { asked.push(d.type()); await d.dismiss(); });
    await breakStorage(page); await add(page, 'separation'); await page.getByText('Not saved', { exact: true }).waitFor();
    const url = page.url(), dialog = page.getByRole('dialog');
    await page.getByRole('link', { name: 'All plants' }).click(); await dialog.waitFor(); assert.equal(page.url(), url, 'the link is stopped'); await shot(page, '8-not-saved');
    const copy = JSON.parse(await downloaded(page, () => dialog.getByRole('button', { name: 'Export a copy' }).click())); assert.equal(copy.blocks.length, 2, 'the export has the change');
    await dialog.getByRole('button', { name: 'Stay here' }).click(); await dialog.waitFor({ state: 'detached' });
    await button(page, 'Trial').click(); await page.getByRole('link', { name: 'Engine', exact: true }).click(); await dialog.waitFor(); await page.keyboard.press('Escape'); await dialog.waitFor({ state: 'detached' }); assert.equal(page.url().split('?')[0], url.split('?')[0]); await phaseButton(page, /Plant/).click();
    await page.evaluate(() => { setTimeout(() => location.reload(), 0); }); await until(() => asked.length === 1, 'the browser asks before a reload'); assert.equal(asked[0], 'beforeunload'); assert.equal(await page.locator('.react-flow__node').count(), 3);
    // Back cannot be stopped: the plant is kept and offered.
    await page.evaluate(() => history.back()); await page.getByText('The last changes to “Trial” are not saved.').waitFor(); assert.equal((await stored(page, 'p1')).blocks.length, 1); await shot(page, '9-kept');
    await page.evaluate(() => { setTimeout(() => location.reload(), 0); }); await until(() => asked.length === 2, 'the browser asks in the list too');
    await page.getByRole('link', { name: 'Open it' }).click(); await phaseButton(page, /Plant/).click(); await until(async () => await page.locator('.react-flow__node').count() === 3, 'the change is still there'); await page.waitForTimeout(900); // The opening sheet settles and the plant tries to save by itself.
    await page.evaluate(() => window.__restore()); await button(page, 'Save again').click(); await page.getByText(/^Saved in this browser/).waitFor(); assert.equal((await stored(page, 'p1')).blocks.length, 2);
    // While the dialog is open the shortcuts change nothing; a save that succeeds closes it and stays on the plant.
    await breakStorage(page); await add(page, 'preparation'); await page.getByText('Not saved', { exact: true }).waitFor(); const back = page.getByRole('link', { name: 'All plants' }); await back.click(); await dialog.waitFor();
    for (const keys of ['Control+z', 'Control+y', 'Control+Shift+z']) { await page.keyboard.press(keys); await page.waitForTimeout(100); assert.equal(await page.locator('.react-flow__node').count(), 4, `${keys} does nothing behind the dialog`); }
    await page.keyboard.press('Control+s'); await page.waitForTimeout(200); assert.ok(await dialog.isVisible(), 'a save that fails leaves the dialog open');
    await page.evaluate(() => window.__restore()); await page.keyboard.press('Control+s'); await dialog.waitFor({ state: 'detached' }); assert.equal((await stored(page, 'p1')).blocks.length, 3); assert.equal(page.url().split('?')[0], url.split('?')[0]);
    await breakStorage(page); await button(page, 'Undo').click(); await page.getByText('Not saved', { exact: true }).waitFor(); await page.waitForTimeout(400); assert.equal(await dialog.count(), 0, 'a later failure does not open an old dialog'); await page.evaluate(() => window.__restore()); await button(page, 'Save again').click(); await page.getByText(/^Saved in this browser/).waitFor(); assert.equal((await stored(page, 'p1')).blocks.length, 2);
    // Undoing back to the saved version is saved; leaving without saving is the person's choice.
    await breakStorage(page); await add(page, 'finishing'); await page.getByText('Not saved', { exact: true }).waitFor(); await button(page, 'Undo').click(); await page.getByText(/^Saved in this browser/).waitFor();
    await add(page, 'finishing'); await page.getByText('Not saved', { exact: true }).waitFor(); await page.getByRole('link', { name: 'All plants' }).click(); await button(page, 'Leave without saving').click(); await page.waitForURL('**/plants');
    await page.getByRole('heading', { level: 1, name: 'Plants' }).waitFor(); assert.equal(await page.getByText('are not saved.').count(), 0); assert.equal((await stored(page, 'p1')).blocks.length, 2);
    await page.reload(); assert.equal(asked.length, 2, 'nothing pending, nothing asked'); await context.close();
  },
  async 'a plant deleted or damaged in another window'() {
    const { context, page } = await open('p2', 'plant'), other = await context.newPage(); await other.goto(`${base}/plants`);
    await button(other, 'Delete Trial').click(); await button(other, 'Delete').click(); await other.getByText('There are no plants in this browser.').waitFor();
    await add(page, 'separation'); await page.getByRole('alert').filter({ hasText: 'was deleted in another window' }).waitFor(); assert.equal(await button(page, 'Open the other version').count(), 0);
    await button(page, 'Save it again as it is here').click(); await page.getByText(/^Saved in this browser/).waitFor(); assert.equal((await stored(page, 'p2')).blocks.length, 2);
    // It changes elsewhere, and is deleted before the person asks to open that version.
    await other.evaluate((k) => { const v = JSON.parse(localStorage.getItem(k)); v.document.name = 'Elsewhere'; localStorage.setItem(k, JSON.stringify(v)); }, `${KEY}p2`);
    await add(page, 'finishing'); await button(page, 'Open the other version').waitFor(); await other.evaluate((k) => localStorage.removeItem(k), `${KEY}p2`); await button(page, 'Open the other version').click();
    await page.getByRole('alert').filter({ hasText: 'was deleted in another window' }).waitFor(); assert.equal(await page.locator('.react-flow__node').count(), 4, 'this copy stays open'); await button(page, 'Save it again as it is here').click(); await page.getByText(/^Saved in this browser/).waitFor();
    await other.evaluate((k) => localStorage.setItem(k, '{"document":'), `${KEY}p2`); await add(page, 'product'); await page.getByRole('alert').filter({ hasText: 'that copy cannot be opened' }).waitFor();
    assert.equal(await downloaded(page, () => button(page, 'Export the damaged copy').click()), '{"document":'); await button(page, 'Replace it with this version').click(); await until(async () => (await stored(page, 'p2'))?.materials?.length === 2, 'this version replaces it'); await context.close();
  },
  async 'inherited identities, kept declarations, undo from a radio button'() {
    const { context, page } = await open('valueOf', 'plant', ['constructor', 'toString', 'hasOwnProperty']); assert.equal(await page.locator('.react-flow__node').count(), 2);
    await pick(page, 'Potato'); assert.equal(await page.getByLabel('Fraction of Water', { exact: true }).inputValue(), '0.9');
    await until(async () => await page.getByText('The sum of its fractions was not checked').count() === 0, 'the Engine adds 0.9 and 10 percent');
    await pick(page, 'Reaction'); const before = await stored(page, 'valueOf'), basis = async () => (await stored(page, 'valueOf')).blocks[0].basis, choose = (name) => page.locator('label', { hasText: name }).last().click();
    await choose('To calculate'); await page.getByText(/Its declared value is kept but not used/).waitFor(); await until(async () => (await basis()).type === 'calculated', 'calculated is saved');
    assert.equal(await page.evaluate(() => document.activeElement.type), 'radio'); await page.keyboard.press('Control+z'); await until(async () => (await basis()).type === 'assumed', 'Ctrl+Z works from a radio button'); await page.keyboard.press('Control+y'); await until(async () => (await basis()).type === 'calculated', 'redo');
    await choose('Assumed'); await until(async () => (await basis()).type === 'assumed', 'assumed again'); assert.deepEqual(await basis(), before.blocks[0].basis); assert.equal(await page.getByLabel('Source').inputValue(), 'A book');
    // In a text field Ctrl+Z belongs to the browser.
    await page.getByLabel('Name', { exact: true }).fill('Typed'); await page.keyboard.press('Control+z'); await page.waitForTimeout(400); assert.equal((await basis()).type, 'assumed'); await context.close();
  },
  async 'text still in a field is saved when the page closes'() {
    const { context, page } = await open('p4', 'plant'); await pick(page, 'Potato');
    await page.getByLabel('Temperature', { exact: true }).fill('21.5'); await page.reload(); assert.deepEqual((await stored(page, 'p4')).materials[0].temperature, quantity('21.5', 'degC'));
    await pick(page, 'Potato'); await page.getByLabel('Amount', { exact: true }).fill('7'); await page.keyboard.press('Control+s'); assert.equal((await stored(page, 'p4')).materials[0].amount.text, '7'); assert.equal(await page.evaluate(() => document.activeElement.getAttribute('aria-label')), 'Amount');
    await page.getByLabel('Pressure', { exact: true }).fill('2'); await page.evaluate(() => history.back()); await page.getByRole('heading', { level: 1, name: 'Plants' }).waitFor(); assert.equal((await stored(page, 'p4')).materials[0].pressure.text, '2'); await context.close();
  },
  async 'the catalog is in English and the package limits say whose they are'() {
    const { context, page } = await open('p5', 'substances'); await button(page, 'Data of Water').click(); await page.getByText('Vapour pressure').waitFor(); const data = await page.locator('main').innerText();
    await page.getByRole('button', { name: /^Properties/ }).click(); await page.getByText('They are not the range of your mixture').waitFor(); assert.ok(await page.getByText('Package limits').count() > 3); const text = data + await page.locator('main').innerText(); assert.match(text, /5th ed\., appendix A/); assert.match(text, /at 298\.15 K/); assert.doesNotMatch(text, /apendice|\d+a ed\.| a 298|\bagua\b|l[ií]quid[oa]/i); await context.close();
  },
  async 'a product after a raw material, one hint, and Enter'() {
    const { context, page } = await open('p8', 'plant'), nodes = page.locator('.react-flow__node');
    await add(page, 'raw_material'); await add(page, 'product'); await until(async () => (await stored(page, 'p8')).materials.length === 3, 'the product is added after the raw material'); assert.equal((await stored(page, 'p8')).streams.length, 0); assert.deepEqual(await page.locator('main').getByRole('alert').allInnerTexts(), [], 'no error');
    await add(page, 'raw_material'); await nodes.filter({ hasText: 'Raw material 2' }).focus(); await page.keyboard.press('Enter'); await until(() => page.evaluate(() => !!document.activeElement.closest('#plant-data')), 'Enter opens the data and the focus goes there'); await page.keyboard.press('Escape');
    
    await nodes.filter({ hasText: 'Reaction' }).dblclick(); await page.getByText('Add the operations of this stage.').waitFor(); assert.equal(await page.getByText('Draw the plant').count(), 0, 'one hint'); await page.getByRole('button', { name: 'Back to Stages' }).filter({ hasText: /1 stage$/ }).waitFor(); await shot(page, '10-empty-level'); await context.close();
  },
  async 'a composition that is not a whole says so'() {
    const { context, page } = await open('p9', 'plant'); await pick(page, 'Potato'); const fraction = async (name, text) => { await page.getByLabel(`Fraction of ${name}`, { exact: true }).fill(text); await page.getByLabel(`Fraction of ${name}, unit`, { exact: true }).fill('1'); await page.keyboard.press('Enter'); };
    await fraction('Water', '0.9'); await fraction('Starch', '0.6'); await page.getByLabel('Amount', { exact: true }).fill('100'); await page.getByLabel('Amount, unit', { exact: true }).fill('kg/h'); await page.keyboard.press('Enter'); await toggleOf(page, 'materials').click();
    const flag = page.locator('.react-flow__node', { hasText: 'Potato' }), row = (name) => page.locator('#plant-tray').getByRole('row', { name: new RegExp(`^${name}`) }).innerText(); await flag.getByText('Adds up to 1.5, not 1').waitFor(); await flag.locator('[data-problem=wrong]').waitFor();
    await page.locator('#plant-tray').getByText('Its fractions add up to 1.5, not 1.').waitFor(); await page.locator('#plant-tray').getByText('contradictory data').waitFor(); assert.match(await row('Water'), /unknown/); assert.doesNotMatch(await row('Water') + await row('Starch'), /\b(90|60)\b/, 'no amount from a composition that is not a whole'); await shot(page, '11-not-a-whole');
    await fraction('Starch', '0.1'); await flag.getByText('Water 0.9, Starch 0.1').waitFor(); await until(async () => /\b90\b/.test(await row('Water')) && /\b10\b/.test(await row('Starch')), 'the supplied amounts are back'); await until(async () => await page.locator('[data-problem=wrong]').count() === 0, 'no red frame'); await context.close();
  },
  async 'the letters come from this server, with no other host'() {
    const context = await browser.newContext(), page = await context.newPage(), outside = [], own = new Set(['localhost', '127.0.0.1', new URL(base).hostname]);
    await context.route((url) => !own.has(url.hostname) && url.protocol.startsWith('http'), (r) => { outside.push(r.request().url()); return r.abort(); }); const fonts = []; page.on('response', (r) => { if (r.url().includes('.woff2')) fonts.push([new URL(r.url()).hostname, r.status()]); });
    await page.goto(`${base}/plants`); await page.evaluate(() => document.fonts.ready); assert.deepEqual(outside, [], 'nothing is asked to another host'); assert.ok(fonts.length && fonts.every(([h, s]) => own.has(h) && s === 200), JSON.stringify(fonts));
    assert.ok(await page.evaluate(() => { const name = getComputedStyle(document.querySelector('h1')).fontFamily.split(',')[0].replace(/["']/g, ''); return /archivo/i.test(name) && [...document.fonts].some((f) => f.family.replace(/["']/g, '') === name && f.status === 'loaded'); }), 'Archivo is loaded'); await context.close();
  },
  async 'Setup defines what enters and leaves, and the plant receives it'() {
    const { context, page } = await open('p10', 'substances'), doc = () => stored(page, 'p10'); await page.getByRole('button', { name: /^Feed and product/ }).click(); const potato = page.getByRole('article', { name: 'Potato' }); await potato.getByText('Give its temperature, pressure, amount and piece size.').or(potato.getByText(/^Give its temperature/)).first().waitFor();
    await potato.getByLabel('Amount', { exact: true }).fill('7'); await page.keyboard.press('Enter'); await until(async () => (await doc()).materials[0].amount?.text === '7', 'the feed is saved'); await button(page, 'Add product').click(); await until(async () => (await doc()).materials.length === 2, 'the product is added'); await shot(page, '12-setup-feed');
    await button(page, 'Enter the plant').click(); await page.locator('.react-flow__node').nth(2).waitFor(); await button(page, 'Undo').waitFor(); await pick(page, 'Reaction'); await page.locator('.react-flow__node', { hasText: 'Reaction' }).press('Delete'); await until(async () => !(await doc()).blocks.length, 'no stage');
    await add(page, 'preparation'); const p = await until(async () => { const x = await doc(); return x.blocks.length && x.streams.length ? x : null; }, 'the first stage takes the only raw material'); assert.deepEqual(p.streams.map((s) => [s.from.material, s.to.block]), [['raw1', p.blocks[0].id]]);
    const product = p.materials.find((m) => m.role === 'product').id; assert.ok(p.layout[product][0] >= p.layout[p.blocks[0].id][0] + 200, 'the new stage does not cover the product'); await context.close();
  },
  async 'narrow windows'() {
    for (const [width, height] of [[1000, 700], [700, 800], [390, 844]]) {
      const { context, page } = await open('p6', 'plant', undefined, { width, height }), box = (s) => page.locator(s).first().boundingBox(), fits = async (where) => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('main, main > *')].every((e) => e.scrollWidth <= innerWidth)), `${where} fits in ${width} px`);
      const canvas = await box('.react-flow'); assert.ok(canvas.width >= width - 2 && canvas.height >= 150, `the diagram measures ${canvas.width} by ${canvas.height} at ${width} px`); await fits('Plant'); await shot(page, `narrow-${width}-plant`);
      const inside = (id) => page.evaluate((x) => document.getElementById(x).contains(document.activeElement), id), focused = () => page.evaluate(() => document.activeElement.id);
      for (const id of ['add', 'materials', 'missing']) { // By keyboard, closed with Escape and with its button.
        const toggle = toggleOf(page, id); await toggle.focus(); await page.keyboard.press('Enter'); await until(() => inside('plant-tray'), `the focus enters ${id}`); await fits(id); await page.keyboard.press('Escape'); await until(async () => await focused() === `plant-${id}-toggle`, 'Escape returns the focus');
        await toggle.click(); await until(() => inside('plant-tray'), 'the focus enters again'); assert.equal(await page.locator('#plant-tray').count(), 1, 'one drawer at a time'); await toggle.click(); await until(async () => await focused() === `plant-${id}-toggle`, 'the button keeps the focus');
      }
      await add(page, 'separation'); await until(async () => (await stored(page, 'p6')).blocks.length === 2, 'added from the drawer'); await page.keyboard.press('Escape');
      await page.locator('.react-flow__node', { hasText: 'Separation' }).click(); await page.getByRole('heading', { name: 'Separation', exact: true }).waitFor(); await settled(page, '#plant-data'); const data = await page.getByRole('complementary', { name: 'Data' }).boundingBox(); assert.ok(data.x >= 0 && data.x + data.width <= width + 1, 'the data are inside the window'); await fits('Data'); await shot(page, `narrow-${width}-data`);
      await page.keyboard.press('Escape'); await page.getByRole('complementary', { name: 'Data' }).waitFor({ state: 'detached' });
      await phaseButton(page, /Setup/).click(); await page.getByLabel('Use Water').waitFor(); await fits('Substances'); await shot(page, `narrow-${width}-substances`);
      await phaseButton(page, /Results/).click(); await page.getByText('Nothing has been calculated yet').waitFor(); await fits('Results'); await page.goto(`${base}/plants`); await page.getByRole('link', { name: 'Trial' }).waitFor(); await fits('The list'); await shot(page, `narrow-${width}-list`); await context.close();
    }
const { context, page } = await open('p7', 'plant', undefined, { width: 1280, height: 720 }); assert.equal(await page.getByRole('complementary', { name: 'Data' }).count(), 0, 'the drawing is clean until something is chosen'); await context.close();
  },
};
const failed = [];
// Three at a time: ten pages at once wait for each other, and not for what they check.
const waiting = Object.entries(cases), worker = async () => { for (let next; (next = waiting.shift());) await next[1]().then(() => console.log(`ok: ${next[0]}`), (e) => { failed.push(next[0]); console.error(`FAILED: ${next[0]}\n${e.stack}`); }); };
await Promise.all([worker(), worker(), worker()]);
await browser.close();
assert.deepEqual(failed, []); assert.deepEqual(noise, [], 'no console errors');
console.log(`plants recovery: ${Object.keys(cases).length} cases passed`);
