// The integration method from the Solve page to the server request. The real route component
// (/models/[id]/solve) is rendered, its own select and "Run model" handlers are called, and the request
// they send is answered by the real POST /modelo/resolver function in Python (no server, no browser).
// Contract: docs/contracts/common-model.md 7a. The common compiler runs RK45 and BDF; implicit Euler
// belongs to the browser solver; a saved method is never replaced without the user's selection.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const here = path.dirname(fileURLToPath(import.meta.url)), root = path.dirname(here);
const require = createRequire(import.meta.url), cache = new Map();
const { renderToStaticMarkup } = require('react-dom/server'), jsxRuntime = require('react/jsx-runtime');

let elements = [], saved = [], rejected = [], requests = [];
const record = create => (type, props, key) => { if (type === 'select' || type === 'button') elements.push({ type, props }); return create(type, props, key); };
const externals = {
  'react/jsx-runtime': { ...jsxRuntime, jsx: record(jsxRuntime.jsx), jsxs: record(jsxRuntime.jsxs) },
  'next/navigation': { useRouter: () => ({ push() {}, replace() {} }), usePathname: () => '', notFound() { throw new Error('not found'); }, redirect(url) { throw new Error('redirect ' + url); } },
};
const resultStore = path.join(here, 'app/motor/resultadosMotor.ts');
function load(file) {
  if (fs.existsSync(file) && fs.statSync(file).isDirectory()) file = path.join(file, 'index');
  if (!path.extname(file) || !fs.existsSync(file)) file += fs.existsSync(file + '.ts') ? '.ts' : '.tsx';
  if (file.endsWith('.css')) return { __esModule: true, default: {} };
  if (file.endsWith('.json')) return { __esModule: true, default: JSON.parse(fs.readFileSync(file, 'utf8')) };
  if (cache.has(file)) return cache.get(file).exports;
  const loaded = { exports: {} }; cache.set(file, loaded);
  const code = ts.transpileModule(fs.readFileSync(file, 'utf8'), { fileName: file, compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
  new Function('module', 'exports', 'require', 'process', code)(loaded, loaded.exports, id => id.startsWith('.') ? load(path.resolve(path.dirname(file), id)) : externals[id] ?? require(id), process);
  // IndexedDB does not exist here: keep what the page stores in memory.
  if (file === resultStore) loaded.exports = { ...loaded.exports, guardarResultadoMotor: async (id, result) => { saved.push(result); }, saveRejectedAttempt: async (id, signature, error) => { rejected.push(error); } };
  return loaded.exports;
}

const storage = new Map();
globalThis.window = new EventTarget();
globalThis.localStorage = { getItem: key => storage.get(key) ?? null, setItem: (key, value) => { storage.set(key, value); } };

const BRIDGE = `
import sys, json, warnings
warnings.filterwarnings('ignore')
sys.path.insert(0, '.')
from fastapi import HTTPException
from backend.api_modelo import resolver_modelo
try:
    print(json.dumps({'status': 200, 'body': resolver_modelo(json.load(sys.stdin))}))
except HTTPException as e:
    print(json.dumps({'status': e.status_code, 'body': {'detail': e.detail}}))`;
globalThis.fetch = async (url, init) => {
  assert.match(String(url), /\/modelo\/resolver$/);
  requests.push(JSON.parse(init.body));
  const run = spawnSync('python', ['-c', BRIDGE], { cwd: root, input: init.body, encoding: 'utf8', maxBuffer: 1 << 28, env: { ...process.env, PYTHONIOENCODING: 'utf-8' } });
  if (run.status !== 0) throw new Error(run.stderr);
  const { status, body } = JSON.parse(run.stdout);
  return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
};

const motor = name => load(path.join(here, 'app/motor', name));
const { guardarHoja, leerHojas, hojasServidor } = motor('hojasMotor');
const { methodOptions, methodIssue } = motor('integrationMethods');
const { executionPath, resolverHojaEngine } = motor('resolverEngine');
const { resolverHoja } = motor('modeloHojaMotor');
const { default: Page } = load(path.join(here, 'app/models/[id]/[[...workspace]]/page.tsx'));

let checks = 0;
const equal = (actual, expected, message) => { checks++; assert.deepEqual(actual, expected, message); };
const ok = (value, message) => { checks++; assert.ok(value, message); };
const stored = id => leerHojas().find(model => model.id === id);

async function solvePage(id) {
  hojasServidor.splice(0, hojasServidor.length, ...leerHojas()); // server snapshot of the store hook
  elements = [];
  const html = renderToStaticMarkup(await Page({ params: Promise.resolve({ id, workspace: ['solve'] }), searchParams: Promise.resolve({}) }));
  const select = elements.find(e => e.type === 'select' && /integration method/i.test(e.props['aria-label'] ?? ''));
  assert.ok(select, 'the page has a method selector');
  const run = elements.find(e => e.type === 'button' && e.props.children === 'Run model');
  return { html, value: select.props.value, choose: value => select.props.onChange({ target: { value } }), run: run.props.onClick, disabled: run.props.disabled,
    options: select.props.children.flat().filter(Boolean).map(o => [o.props.value, !!o.props.disabled]) };
}
/** Press Run and wait until the page has stored a result or a rejected attempt. */
async function press(page) {
  saved = []; rejected = []; requests = []; page.run();
  for (let i = 0; i < 1200 && !saved.length && !rejected.length; i++) await new Promise(resolve => setTimeout(resolve, 50));
  assert.ok(saved.length || rejected.length, 'the run finished');
  await new Promise(resolve => setTimeout(resolve, 20));
}
const COMMON = [['rk45', false], ['bdf', false]], BROWSER = [['rk45', false], ['euler_implicito', false]];

const matter = motor('hojasPruebaMateria').crearHojasPruebaMateria();
const energy = motor('hojasPruebaEnergia').crearHojasPruebaEnergia(), coupled = motor('hojasPruebaAcoplamiento').crearHojasPruebaAcoplamiento();
const common = [matter, energy, coupled].map(list => list.find(model => executionPath(model) === 'common'));
const volumeState = matter[2]; // the control volume is the state (constant density)
common.push(volumeState);
const local = matter.filter(model => executionPath(model) === 'browser');
const { analizarHoja } = motor('modeloHojaMotor'), { recorridoMateria } = motor('recorridoMateria');
// The only temporal sheets left in the browser solver are those with declared state rules.
const temporal = { ...structuredClone(volumeState), id: 'state-rules', historial: recorridoMateria(volumeState.historial, { tipo: 'cambiar', titulo: 'Constant concentration as a declared rule',
  cambios: { densidadMediaConstante: false, reglasEstado: { densidades: [{ variableId: 'concentracion_media_c1', fuente: 'dato', constanciaTemporal: 'asumida' }] } } }) };
assert.equal(executionPath(temporal), 'browser'); assert.equal(analizarHoja(temporal).modo, 'temporal');
const spatial = local.find(model => analizarHoja(model).modo === '1d');
assert.ok(common.every(Boolean) && temporal && spatial, 'one sheet of every path');

// 1. Common path (matter, energy, coupled volumes): choose BDF, run, and Python receives and runs BDF.
for (const model of common) {
  guardarHoja(model);
  let page = await solvePage(model.id);
  equal(page.options, COMMON, `${model.nombre}: RK45 and BDF are offered`);
  page.choose('bdf');
  equal(stored(model.id).config.metodo, 'bdf', `${model.nombre}: the choice is stored`);
  page = await solvePage(model.id);
  equal([page.value, page.disabled], ['bdf', false], `${model.nombre}: BDF is selected and can run`);
  await press(page);
  equal(rejected.map(String), [], `${model.nombre}: accepted`);
  equal(requests.map(r => r.modelo.estudio.metodoSolicitado), ['bdf'], `${model.nombre}: the request asks for BDF`);
  ok(/BDF/.test(saved[0].metodo), `${model.nombre}: Python ran BDF (${saved[0].metodo})`);
}

// 2. A saved implicit Euler on the common path: readable, unchanged, explained, blocked until the user selects.
for (const source of [common[0], volumeState]) {
  const model = { ...structuredClone(source), id: 'saved-euler-' + source.id }; model.config.metodo = 'euler_implicito';
  guardarHoja(model);
  let page = await solvePage(model.id);
  equal([page.value, page.disabled], ['euler_implicito', true], 'the saved method is shown and cannot run');
  equal(page.options, [['euler_implicito', true], ...COMMON], 'the saved method is listed as unavailable');
  ok(/role="alert"[^>]*>[^<]*saved with implicit Euler[^<]*not changed/.test(page.html), 'the page explains the saved method');
  equal(stored(model.id).config.metodo, 'euler_implicito', 'opening the page does not translate the saved method');
  await press(page); // a request that still carries the old value is rejected by Python, not aliased
  equal(requests[0].modelo.estudio.metodoSolicitado, 'euler_implicito', 'the request is not translated either');
  equal(rejected[0].diagnostics?.[0]?.code, 'unsupported_method', 'Python rejects implicit Euler');
  page.choose('bdf'); page = await solvePage(model.id);
  equal([page.value, page.disabled, page.options], ['bdf', false, COMMON], 'selecting BDF resolves it');
  ok(!/saved with implicit Euler/.test(page.html), 'the message disappears');
}

// 3. Browser path: implicit Euler stays, sends no request; BDF is refused instead of running Euler.
{
  guardarHoja(temporal);
  let page = await solvePage(temporal.id);
  equal(page.options, BROWSER, 'the browser solver offers RK45 and implicit Euler');
  page.choose('euler_implicito'); page = await solvePage(temporal.id);
  equal(page.disabled, false, 'implicit Euler can run in the browser');
  await press(page);
  equal([requests.length, saved.length], [0, 1], 'solved without a request');
  ok(/Euler/.test(saved[0].metodo), `the browser ran implicit Euler (${saved[0].metodo})`);
  guardarHoja({ ...stored(temporal.id), config: { ...stored(temporal.id).config, metodo: 'bdf' } });
  page = await solvePage(temporal.id);
  equal([page.value, page.disabled], ['bdf', true], 'a saved BDF is blocked on the browser path');
  await assert.rejects(() => resolverHojaEngine(stored(temporal.id)), /\(bdf\) is not available/); checks++;
  await assert.rejects(() => resolverHoja({ ...common[0], config: { ...common[0].config, metodo: 'bdf' } }), /\(bdf\) is not available/); checks++;
  guardarHoja(spatial);
  equal((await solvePage(spatial.id)).options, [['rk45', false]], '1D offers only RK45');
  equal(executionPath({ ...temporal, transformation: {} }), 'common', 'a scaled formulation uses the common path');
}

// 4. Reduced hydraulics always uses the common path. The stored example still requests implicit Euler.
{
  const { pressureExamples } = load(path.join(here, 'testing/pressureExamples'));
  const model = pressureExamples().find(example => example.config.metodo === 'euler_implicito');
  guardarHoja(model);
  let page = await solvePage(model.id);
  equal(page.options, [['euler_implicito', true], ...COMMON], 'hydraulics lists the saved method as unavailable');
  ok(/saved with implicit Euler/.test(page.html) && page.disabled, 'hydraulics explains it and blocks the run');
  page.choose('bdf'); page = await solvePage(model.id);
  equal(page.options, COMMON, 'hydraulics offers RK45 and BDF');
  await press(page);
  equal(rejected.map(String), [], 'hydraulics accepted');
  equal(requests.map(r => r.modelo.estudio.metodoSolicitado), ['bdf'], 'the hydraulic request asks for BDF');
  ok(/BDF/.test(saved[0].metodo), `Python ran BDF for hydraulics (${saved[0].metodo})`);
}

equal(methodOptions('rk45', 'common').some(option => option.value === 'euler_implicito'), false, 'never offered on the common path');
equal(methodIssue('bdf', 'common'), '', 'BDF has no issue on the common path');
console.log(`Integration method, page to request: ${checks} checks passed.`);
