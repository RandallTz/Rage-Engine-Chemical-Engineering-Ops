// Uses /equipment-3d as a person does: choose, change and refuse dimensions, turn, select, change style, save, narrow window.
// Needs a served frontend (first argument, default http://localhost:3000) and Playwright (PLAYWRIGHT_MODULE). EQUIPMENT_SHOTS=folder keeps pictures.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE ?? 'playwright');
const base = process.argv[2] ?? 'http://localhost:3000', shots = process.env.EQUIPMENT_SHOTS, noise = [];
const browser = await chromium.launch({ args: ['--use-angle=d3d11', '--enable-gpu', '--enable-precise-memory-info'] });
const context = await browser.newContext({ viewport: { width: 1360, height: 860 }, acceptDownloads: true, reducedMotion: 'reduce' }), page = await context.newPage(); page.setDefaultTimeout(8000);
page.on('console', (m) => { if (['error', 'warning'].includes(m.type()) && !/preload|ERR_CONNECTION_REFUSED|GPU stall/.test(m.text())) noise.push(m.text()); }); page.on('pageerror', (e) => noise.push(String(e)));
const shot = async (name) => { if (shots) { fs.mkdirSync(shots, { recursive: true }); await page.screenshot({ path: path.join(shots, `${name}.png`) }); } };
const button = (name) => page.getByRole('button', { name, exact: true }), paper = page.getByRole('application'), look = async () => { await page.waitForTimeout(120); return (await paper.screenshot({ style: '[role=application]::after { border: 0 !important; }' })).toString('base64'); }, open = async (p = page, query = '') => { await p.goto(`${base}/equipment-3d${query}`); await p.locator('[role=application][aria-busy=false]').waitFor(); };
const piece = (name) => page.getByRole('navigation', { name: 'Equipment' }).getByRole('button', { name, exact: true });
const changed = async (act, text) => { const before = await look(); await act(); assert.notEqual(await look(), before, text); };
await open(); await shot('tank');
const kinds = ['Distillation column', 'Shell-and-tube exchanger', 'Vertical flash drum', 'Pipe with a valve', 'All together', 'Stirred tank reactor'];
for (const k of kinds) { await changed(() => piece(k).click(), k); assert.equal(await piece(k).getAttribute('aria-pressed'), 'true'); await shot(k.toLowerCase().replaceAll(' ', '-')); }

// Dimensions: a new one is drawn, a wrong one is explained and leaves the last drawing.
const diameter = page.getByLabel('Shell outside diameter');
await changed(() => diameter.fill('1900'), 'a new diameter'); const good = await look();
await diameter.fill('600'); assert.match(await page.locator('#problem-impeller').innerText(), /must fit/); assert.equal(await page.getByLabel('Impeller diameter').getAttribute('aria-invalid'), 'true'); assert.equal(await look(), good, 'a refused dimension leaves the drawing');
await diameter.fill('abc'); assert.equal(await page.locator('#problem-diameter').innerText(), 'Write a number.'); await diameter.fill('1900,5'); assert.equal(await page.getByRole('alert').filter({ hasText: /./ }).count(), 0, 'a decimal comma is read');
await piece('Distillation column').click(); await piece('Stirred tank reactor').click(); assert.equal(await diameter.inputValue(), '1900,5', 'each piece keeps its dimensions'); await button('Restore the example values').click(); assert.equal(await diameter.inputValue(), '1600');

// Views, by button and by key; pointer, wheel and keyboard.
for (const v of ['Front', 'Top', 'Side', 'Isometric']) await changed(() => button(v).click(), v);
const iso = await look(); await paper.focus(); await changed(() => page.keyboard.press('2'), 'key 2'); await page.keyboard.press('1'); assert.equal(await look(), iso, 'the keys and the buttons give the same views');
for (const k of ['ArrowLeft', 'Shift+ArrowUp', '+', '0']) await changed(() => page.keyboard.press(k), k);
const b = await paper.boundingBox(), cx = b.x + b.width / 2, cy = b.y + b.height / 2;
await changed(async () => { await page.mouse.move(cx, cy); await page.mouse.down(); await page.mouse.move(cx + 90, cy + 30, { steps: 5 }); await page.mouse.up(); }, 'drag'); assert.equal(await page.locator('aside [aria-pressed=true]').count(), 0, 'a drag selects nothing');
await changed(() => page.mouse.wheel(0, -300), 'wheel'); await button('Isometric').click();
await page.mouse.click(cx - 70, cy - 120); await page.waitForTimeout(100); const picked = await page.locator('aside [aria-pressed=true]').innerText(); assert.ok(picked.length > 2); assert.match(await page.locator('[role=status]').allInnerTexts().then((t) => t.join()), new RegExp(`${picked} selected`));
await paper.focus(); await page.keyboard.press('n'); assert.notEqual(await page.locator('aside [aria-pressed=true]').innerText(), picked); await page.keyboard.press('Escape'); assert.equal(await page.locator('aside [aria-pressed=true]').count(), 0);

// Options and styles.
for (const o of ['Dimensions', 'Centre lines', 'Cutaway']) { await changed(() => page.getByLabel(o, { exact: true }).uncheck(), o); await page.getByLabel(o, { exact: true }).check(); }
for (const s of ['shaded', 'blueprint', 'drawing']) { await changed(() => page.getByLabel('Style').selectOption(s), s); await shot(`style-${s}`); }

// The frame of the keyboard focus is seen on every paper, over the drawing.
const pixel = async (dx, dy) => { const shot = await paper.screenshot(); return page.evaluate(async ([data, x, y]) => { const i = await createImageBitmap(await (await fetch(`data:image/png;base64,${data}`)).blob()), c = new OffscreenCanvas(i.width, i.height).getContext('2d'); c.drawImage(i, 0, 0); return [...c.getImageData(x, y, 1, 1).data].slice(0, 3); }, [shot.toString('base64'), dx, dy]); }, bright = (c) => c.reduce((a, v) => a + v, 0) / 3;
for (const s of ['shaded', 'blueprint', 'drawing']) { await page.getByLabel('Style').selectOption(s); await paper.blur(); const before = await pixel(1, 200); await paper.focus(); await page.keyboard.press('1'); await page.waitForTimeout(150); const ring = await pixel(1, 200); assert.ok(Math.abs(bright(ring) - bright(before)) > 100, `${s}: the focus frame ${ring} on ${before}`); if (shots) await shot(`focus-${s}`); }

// A part that is no longer drawn is no longer selected.
await piece('Shell-and-tube exchanger').click(); const chosen = page.locator('aside [aria-pressed=true]'); await button('Tubes').click(); assert.equal(await chosen.innerText(), 'Tubes'); await page.getByLabel('Cutaway', { exact: true }).uncheck(); assert.equal(await chosen.count(), 0); assert.doesNotMatch((await page.locator('[role=status]').allInnerTexts()).join(), /Tubes/); await page.getByLabel('Cutaway', { exact: true }).check(); assert.equal(await chosen.count(), 0); await piece('Stirred tank reactor').click();

// A lost drawing is told, and nothing is saved until it is back.
const saved = []; page.on('download', (d) => saved.push(d.suggestedFilename())); const complete = await look();
await page.evaluate(() => { const gl = document.querySelector('[role=application] canvas').getContext('webgl2'); window.loss = gl.getExtension('WEBGL_lose_context'); window.loss.loseContext(); }); await page.getByText('The graphics card closed the drawing').first().waitFor();
for (const name of ['Save PNG', 'Save SVG']) { await button(name).click(); await page.getByText('Nothing was saved.').waitFor(); await page.waitForTimeout(200); } assert.deepEqual(saved, [], 'a lost drawing is not saved'); await shot('lost');
await page.evaluate(() => window.loss.restoreContext()); await page.locator('[role=application][aria-busy=false]').waitFor(); await page.waitForTimeout(300); assert.equal(await look(), complete, 'the drawing comes back as it was'); await piece('Distillation column').click(); await look();
// The browser writes about the lost memory, and three.js about what it held there. A new page starts the rest without them.
noise.splice(0, noise.length, ...noise.filter((n) => !/Context Lost|Context Restored|delete\w*: object does not belong to this context/i.test(n))); await open();

// Pictures.
const take = async (name) => { const [d] = await Promise.all([page.waitForEvent('download'), button(name).click()]); return { name: d.suggestedFilename(), data: fs.readFileSync(await d.path()) }; };
const png = await take('Save PNG'), svg = await take('Save SVG'); assert.equal(png.name, 'stirred-tank.png'); assert.deepEqual([...png.data.subarray(1, 4)], [80, 78, 71]); assert.ok(png.data.readUInt32BE(16) > b.width * 2.5); if (shots) { fs.writeFileSync(path.join(shots, 'saved.png'), png.data); fs.writeFileSync(path.join(shots, 'saved.svg'), svg.data); }
const text = svg.data.toString(); for (const t of ['Ø1600', '2000', '1050']) assert.ok(text.includes(`>${t}</text>`), t); assert.ok(!/NaN|undefined/.test(text)); assert.ok(text.length < 1.5e6, `${text.length} characters`);
await look(); assert.ok(await page.evaluate(() => [...document.querySelectorAll('[role=application] canvas')].every((c) => c.width > 100)), 'the screen is back after the picture');

// Leaving and coming back many times keeps one drawing alive: old ones give their memory back (a browser holds 16).
for (let i = 0; i < 18; i++) { await page.getByRole('link', { name: 'Home', exact: true }).click(); await page.getByRole('link', { name: 'Equipment in 3D' }).click(); await page.locator('[role=application][aria-busy=false]').waitFor(); }
assert.equal(await page.locator('[role=application] canvas').count(), 2); assert.ok(!noise.some((n) => /Too many active WebGL/.test(n)));

// Twenty pieces: time to turn the view one step, drawn and finished.
await open(page, '?copies=4'); await piece('All together').click(); await page.waitForTimeout(800); assert.equal(await page.locator('aside li').count(), 20); await shot('twenty');
const times = await page.evaluate(async () => { const el = document.querySelector('[role=application]'), gl = el.querySelector('canvas').getContext('webgl2'), out = [], px = new Uint8Array(4); for (let i = 0; i < 40; i++) { const t = performance.now(); el.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true })); await new Promise((r) => requestAnimationFrame(() => setTimeout(r))); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px); out.push(performance.now() - t); } const card = gl.getExtension('WEBGL_debug_renderer_info'); return { middle: out.sort((a, b) => a - b)[20], slow: out[37], card: card && gl.getParameter(card.UNMASKED_RENDERER_WEBGL) }; });
if (!/SwiftShader/.test(times.card)) assert.ok(times.middle < 40, JSON.stringify(times));

// Touch in a narrow window: one finger turns, two enlarge, and nothing is wider than the window.
const phone = await browser.newContext({ viewport: { width: 390, height: 800 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 }), small = await phone.newPage(); await open(small); const cdp = await phone.newCDPSession(small), sheet = small.getByRole('application');
if (shots) await small.screenshot({ path: path.join(shots, 'narrow.png'), fullPage: false }); assert.ok(await small.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
const finger = async (points) => { for (const [type, p] of points) await cdp.send('Input.dispatchTouchEvent', { type, touchPoints: p.map(([x, y], id) => ({ x, y, id })) }); await small.waitForTimeout(150); }, view = async () => (await sheet.screenshot()).toString('base64'), r = await sheet.boundingBox(), x = r.x + 190, y = r.y + 200;
let was = await view(); await finger([['touchStart', [[x, y]]], ['touchMove', [[x + 40, y]]], ['touchMove', [[x + 80, y + 10]]], ['touchEnd', []]]); assert.notEqual(await view(), was, 'one finger turns'); was = await view();
await finger([['touchStart', [[x - 30, y], [x + 30, y]]], ['touchMove', [[x - 60, y], [x + 60, y]]], ['touchMove', [[x - 90, y], [x + 90, y]]], ['touchEnd', []]]); assert.notEqual(await view(), was, 'two fingers enlarge');

// Without WebGL the page explains it and its data can still be changed.
const plain = await browser.newContext(), poor = await plain.newPage(); await poor.addInitScript(() => { const real = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (t, ...a) { return /webgl/.test(t) ? null : real.call(this, t, ...a); }; });
await poor.goto(`${base}/equipment-3d`); await poor.getByText('The drawing needs WebGL').waitFor(); await poor.getByLabel('Shell outside diameter').fill('1700'); assert.equal(await poor.getByLabel('Shell outside diameter').inputValue(), '1700');
// three.js travels only to this page.
const other = await context.newPage(), files = []; other.on('response', (q) => { if (/\.js/.test(q.url())) files.push(q); }); await other.goto(`${base}/checklist`); await other.waitForLoadState('load'); for (const f of files) assert.ok(!/WebGLRenderer/.test(await f.text().catch(() => '')), `three.js in ${f.url()}`);
assert.deepEqual(noise, []); await browser.close();
console.log(`equipment screen: every check passed; twenty pieces turn in ${times.middle.toFixed(1)} ms a step (slow ones ${times.slow.toFixed(1)} ms) on ${times.card}`);
