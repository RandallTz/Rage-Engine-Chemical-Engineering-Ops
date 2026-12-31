// A spatial model through the screen, from its recorded deduction to its results: a body in 3D in steady state and a plate in
// time, both with the largest meshes that the screen allows. Needs the served frontend (first argument) with its Engine,
// Python (PYTHON) and Playwright (PLAYWRIGHT_MODULE). SPATIAL_SHOTS=folder keeps pictures. Run it from frontend/.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { load } from './modules/load-module.mjs';

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE ?? 'playwright');
const base = process.argv[2] ?? 'http://localhost:3000', shots = process.env.SPATIAL_SHOTS, KEY = 'rage.motor.hojas.v1';
const { nuevaHoja } = load('app/motor/hojasMotor'), { ENERGIA_FUNDAMENTAL } = load('app/motor/recorridoEnergia'), { equationSource } = load('app/models/modelRequest');
const sample = JSON.parse(fs.readFileSync('testing/spatialExecution.json', 'utf8'));
const box = JSON.parse(execFileSync(process.env.PYTHON ?? 'python', ['tests/spatial_models.py', '--body'], { cwd: '..', encoding: 'utf8', maxBuffer: 1e8, env: { ...process.env, PYTHONUTF8: '1' } }));

/** The model that the library keeps for a recorded deduction. */
function modelOf(name, draft) {
  let formulacion = structuredClone(ENERGIA_FUNDAMENTAL);
  const pasos = [{ titulo: 'First law', origen: null, formulacion }];
  for (const { title, changes } of draft.energyJournal.volumes.dominio.operations) {
    formulacion = { ...formulacion, ...changes }; pasos.push({ titulo: title, origen: null, formulacion, operation: { kind: title, changes } });
  }
  const model = { ...nuevaHoja(name), energia: { historial: { activo: pasos.length - 1, rehacer: [], pasos } }, equationWorkbench: draft.definition }, sent = equationSource(model).draft;
  assert.deepEqual(sent.definition, draft.definition);
  assert.deepEqual(sent.energyJournal.volumes.dominio.operations.map((o) => o.changes), draft.energyJournal.volumes.dominio.operations.map((o) => o.changes));
  return model;
}

const browser = await chromium.launch({ headless: true });
/** One model in its own window: mesh in Transform, data in Solve, and the page of its results. */
async function walk({ name, draft, cells, count, values, time, check }) {
  const model = modelOf(name, draft), context = await browser.newContext({ viewport: { width: 1440, height: 1000 } }), page = await context.newPage(), noise = [];
  page.setDefaultTimeout(60000); page.on('pageerror', (e) => noise.push(String(e))); page.on('console', (m) => { if (m.type() === 'error') noise.push(m.text()); });
  const shot = async (part) => { if (shots) { fs.mkdirSync(shots, { recursive: true }); 
    // The page scrolls inside its own frame: the window grows to show all of it.
    await page.setViewportSize({ width: 1440, height: await page.evaluate(() => document.querySelector('main').scrollHeight + 100) }); await page.waitForTimeout(800);
    await page.screenshot({ path: path.join(shots, `${name}-${part}.png`) }); await page.setViewportSize({ width: 1440, height: 1000 });
  } };
  try {
    await page.goto(base + '/models'); await page.evaluate(([k, v]) => localStorage.setItem(k, v), [KEY, JSON.stringify([model])]);
    await page.goto(`${base}/models/${model.id}/transform`);
    const mesh = page.getByRole('region', { name: 'Spatial discretization' }), inputs = mesh.getByLabel('Cells', { exact: true });
    await inputs.first().waitFor(); assert.equal(await inputs.count(), cells.length);
    for (const [n, value] of cells.entries()) await inputs.nth(n).fill(String(value));
    await mesh.getByRole('button', { name: 'Use this mesh' }).click(); await mesh.getByText(`${count} cells, with one unknown value`).waitFor(); await shot('mesh');
    await mesh.getByRole('link', { name: /Continue to Solve/ }).click();
    const solve = page.getByRole('region', { name: 'Spatial solution' }); await solve.getByRole('heading', { name: 'Data' }).waitFor();
    for (const [id, [text, unit]] of Object.entries(values)) {
      await solve.getByLabel(id, { exact: true }).fill(text); const units = solve.getByLabel(`Unit of ${id}`, { exact: true });
      if (await units.evaluate((e) => e.tagName) === 'SELECT') await units.selectOption(unit); else await units.fill(unit);
    }
    if (time) { await solve.getByLabel('Duration', { exact: true }).fill(time[0]); await solve.getByLabel('Unit of the duration').selectOption(time[1]); await solve.getByLabel('Intervals between results').fill(time[2]); }
    await shot('data'); const begin = Date.now(); await solve.getByRole('button', { name: 'Solve', exact: true }).click();
    const results = page.getByRole('region', { name: 'Error estimate' }), refused = solve.getByRole('alert');
    await results.or(refused).first().waitFor({ timeout: 400000 });
    if (await refused.count()) throw new Error(await refused.first().textContent());
    const seconds = (Date.now() - begin) / 1000, region = (label) => page.getByRole('region', { name: label, exact: true });
    await shot('results'); await check({ page, region, results });
    // The results are kept: they open again in a page that starts from nothing.
    const again = Date.now(); await page.reload(); await results.waitFor(); console.log(`${name}: solved and shown in ${seconds.toFixed(0)} s, opened again in ${((Date.now() - again) / 1000).toFixed(1)} s`);
    assert.deepEqual(noise, []);
  } catch (e) { await shot('failure'); console.log(name, noise.slice(0, 5)); throw e; } finally { await context.close(); }
}
/** Milliseconds until the page has drawn what a control changes. */
const drawn = async (page, act) => { const begin = Date.now(); await act(); await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))); return Date.now() - begin; };
const number = (text) => Number(text.replace(/[,\s]/g, '').replace('−', '-').match(/-?[\d.]+(e[+-]?\d+)?/i)[0]);

try {
  await Promise.all([
    walk({
      name: 'box', draft: box, cells: [40, 40, 40], count: '64,000', values: { k: ['15', 'W/(m*K)'], T_w: ['80', 'degC'], T_inf: ['25', 'degC'], h: ['40', 'W/(m2*K)'] },
      async check({ page, region, results }) {
        await results.getByText(/solved with an iterative method \(Krylov with multigrid\) on both meshes/).waitFor();
        // One wall in series with a film: 0.01 m2 · 55 K / (0.2/15 + 1/40) = 14.348 W.
        const row = region('Heat through each side').getByRole('row').filter({ hasText: 'right' }); assert.ok(Math.abs(number(await row.getByRole('cell').nth(2).textContent()) - 0.55 / (0.2 / 15 + 1 / 40)) < 0.01, await row.textContent());
        const field = region('Field'), slow = [];
        for (const act of [() => field.getByRole('button', { name: 'Cut across x' }).click(), () => field.getByLabel('Position along x').fill('39'), () => field.getByRole('button', { name: /along y$/ }).click()]) slow.push(await drawn(page, act));
        console.log('box: changes of the cut drawn in', slow.join(', '), 'ms'); assert.ok(Math.max(...slow) < 5000);
      },
    }),
    walk({
      name: 'plate', draft: sample.transient.draft, cells: [100, 100], count: '10,000', time: ['20', 'min', '10'],
      values: Object.fromEntries(Object.entries(sample.transient.recipe.values).map(([id, v]) => [id, [v.text, v.unit]])),
      async check({ page, region, results }) {
        await results.getByText(/The equations were solved with/).waitFor(); await region('History').waitFor();
        const slow = []; for (const n of ['0', '5']) slow.push(await drawn(page, () => region('Instant').getByLabel('Instant shown').fill(n)));
        await region('Field').getByRole('heading', { name: /at t = 600 s/ }).waitFor(); console.log('plate: changes of the instant drawn in', slow.join(', '), 'ms'); assert.ok(Math.max(...slow) < 5000);
      },
    }),
  ]);
  console.log('spatial screen: mesh, data, solution and results of a body in 3D and of a plate in time');
} finally { await browser.close(); }
