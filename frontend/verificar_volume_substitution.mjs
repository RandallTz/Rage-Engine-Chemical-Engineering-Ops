// Density-volume and uniform local forms: Solve runs them on the common Python path, for every
// closure of m = rho V. What its reader returns is compared with the analytic solution and with
// the old browser solver (app/motor), which Solve can no longer reach for these states.
// One Python process solves all models through the function behind POST /modelo/resolver.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const HERE = path.dirname(fileURLToPath(import.meta.url)), ROOT = path.resolve(HERE, "..");
const cache = new Map();
function load(route) {
  const file = [route + ".ts", route + ".tsx", route].find(x => fs.existsSync(x));
  if (cache.has(file)) return cache.get(file);
  const m = { exports: {} }; cache.set(file, m.exports);
  const js = ts.transpileModule(fs.readFileSync(file, "utf8"), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true } }).outputText;
  new Function("exports", "module", "require", "process", js)(m.exports, m, r => {
    if (!r.startsWith(".")) throw new Error("external dependency: " + r);
    const p = path.resolve(path.dirname(file), r);
    return p.endsWith(".json") ? { __esModule: true, default: JSON.parse(fs.readFileSync(p, "utf8")) } : load(p);
  }, { env: {} });
  cache.set(file, m.exports); return m.exports;
}
const engine = n => load(path.join(HERE, "app/motor", n));
const { crearHojasPruebaMateria } = engine("hojasPruebaMateria");
const { resolverMotor } = engine("integracionMotor");
const { resolverHojaEngine, resuelveEngineComun, executionPath, stateIdentity, MOTOR_ENGINE_COMUN } = engine("resolverEngine");
const { methodIssue, methodOptions } = engine("integrationMethods");
const { datosGraficasMotor } = engine("datosGraficasMotor");
const { iniciarRecorrido, recorridoMateria } = engine("recorridoMateria");
const { modelRequest } = load(path.join(HERE, "app/models/modelRequest"));
const { balanceEngineState } = load(path.join(HERE, "motores/modelo/desdeHojaBalances"));
const { modeloDesdeHojaMotor } = load(path.join(HERE, "motores/modelo/desdeHojaMotor"));
const { leerModeloComun } = load(path.join(HERE, "motores/modelo/lector"));
const { leerResultados } = load(path.join(HERE, "motores/resultados/lector"));

const BRIDGE = `
import sys, json, warnings
warnings.filterwarnings('ignore')
sys.path.insert(0, '.')
from fastapi import HTTPException
from backend.api_modelo import resolver_modelo
out = []
for m in json.load(sys.stdin):
    try:
        out.append({'ok': resolver_modelo({'modelo': m})})
    except HTTPException as e:
        out.append({'error': e.detail})
print(json.dumps(out))`;
function python(models) {
  const r = spawnSync("python", ["-c", BRIDGE], { cwd: ROOT, input: JSON.stringify(models), encoding: "utf8", maxBuffer: 1 << 28, env: { ...process.env, PYTHONIOENCODING: "utf-8" } });
  if (r.status !== 0) throw new Error(r.stderr);
  return JSON.parse(r.stdout);
}
let n = 0;
const ok = (v, m) => { n++; assert.ok(v, m); };

const [, , LITRES] = crearHojasPruebaMateria(), d = (texto, unidad) => ({ texto: String(texto), unidad });
const change = (h, titulo, cambios) => recorridoMateria(h, { tipo: "cambiar", titulo, cambios });
const form = h => h.pasos[h.activo].formulacion;
/** Extends the recorded deduction of a sheet; forms are reached through the same operations as in the editor. */
function sheet(name, steps, data, config = {}, base = LITRES) {
  const h = structuredClone(base); let journal = h.historial;
  for (const [title, changes] of steps) journal = change(journal, title, typeof changes === "function" ? changes(form(journal)) : changes);
  return { ...h, nombre: name, historial: journal, config: { ...h.config, rtol: 1e-8, atol: 1e-12, tiempo: d(10, "s"), ...config, datos: data } };
}
const total = structuredClone(LITRES); total.historial.activo = total.historial.pasos.findIndex(p => p.formulacion.cantidadVolumen);
ok(total.historial.activo > 0 && !form(total.historial).densidadMediaConstante, "the fixture records m = rho V as its own step");
const source = ["Consumption proportional to the volume", f => ({ campo: { ...f.campo, sinReaccion: false, sinGeneracion: true }, consumoUniforme: true })];
const variable = ["Ports vary with time", f => ({ fronteras: f.fronteras.map(p => ({ ...p, constante: false })) })];
const local = (() => {
  let h = change(iniciarRecorrido(), "Declare A and B", { componentes: [{ id: 1, nombre: "A", simbolo: "A" }, { id: 2, nombre: "B", simbolo: "B" }] });
  h = change(h, "Uniform in the three coordinates", { invariantes: [true, true, true], expandida: true });
  return { ...structuredClone(LITRES), historial: h };
})();
const exp = Math.exp;
const cases = [
  { h: LITRES, field: ["V"], exact: t => [.1 + .002 * t] },
  { h: sheet("Volume state, outflow Q(V)", [variable], { inicial_1: d(100, "L"), entrada_1_1: d(3, "L/s"), salida_1_2: d("0.1*V", "m3/s") }), field: ["V"], exact: t => [.03 + .07 * exp(-.1 * t)] },
  { h: sheet("Volume state, consumption", [source], { inicial_1: d(2, "m3"), densidad: d(.8, "kg/L"), entrada_1_1: d(3, "L/s"), salida_1_2: d(1, "L/s"), consumo_1: d("0.05*rho", "kg/(m3 s)") }), field: ["V"], exact: t => [.04 + 1.96 * exp(-.05 * t)] },
  { h: sheet("Volume state until empty", [], { inicial_1: d(100, "L"), entrada_1_1: d(0, "L/s"), salida_1_2: d(20, "L/s") }), field: ["V"], exact: t => [.1 - .02 * t] },
  { h: sheet("Prescribed V(t)", [source], { inicial_1: d(4, "kg"), volumen: d("2+0.3*t", "m3"), entrada_1_1: d(1, "kg/s"), salida_1_2: d(.5, "kg/s"), consumo_1: d("0.2*rho", "kg/(m3 s)"), densidad: d(999, "kg/m3") }, { cierre: "volumen" }, total), field: ["m_A"], exact: t => [2.5 + 1.5 * exp(-.2 * t)] },
  { h: sheet("Prescribed rho(t)", [source], { inicial_1: d(5, "kg"), densidad: d("10+t", "kg/m3"), entrada_1_1: d(0, "kg/s"), salida_1_2: d(0, "kg/s"), consumo_1: d(1, "kg/(m3 s)") }, { cierre: "densidad" }, total), field: ["m_A"], exact: t => [50 / (10 + t)] },
  { h: sheet("Fixed V", [["Fixed boundary", { fija: true }], source], { inicial_1: d(6, "kg"), volumen: d(3000, "L"), entrada_1_1: d(0, "kg/s"), salida_1_2: d(0, "kg/s"), consumo_1: d("0.1*rho^2", "kg/(m3 s)") }, {}, total), field: ["m_A"], exact: t => [6 / (1 + .2 * t)] },
  { h: sheet("Constant rho, mass flows", [["Constant mean density", { densidadMediaConstante: true }], source], { inicial_1: d(4, "kg"), densidad: d(2, "kg/m3"), entrada_1_1: d(1, "kg/s"), salida_1_2: d(.5, "kg/s"), consumo_1: d(.4, "kg/(m3 s)") }, {}, total), field: ["m_A"], exact: t => [2.5 + 1.5 * exp(-.2 * t)] },
  { h: sheet("Uniform local densities", [], { inicial_1: d(2, "kg/m3"), inicial_2: d(0, "kg/m3"), generacion_1: d(0, "kg/(m3 s)"), consumo_1: d("0.2*rho_A", "kg/(m3 s)"), generacion_2: d("0.2*rho_A", "kg/(m3 s)"), consumo_2: d(0, "kg/(m3 s)") }, {}, local), field: ["rho_A", "rho_B"], exact: t => [2 * exp(-.2 * t), 2 - 2 * exp(-.2 * t)] },
];
// Limits and units of the volume and density states.
const flows = (inicial, entrada, salida) => ({ inicial_1: inicial, entrada_1_1: entrada, salida_1_2: salida }), none = d(0, "kg/(m3 s)");
cases.push(
  { h: sheet("Zero initial volume", [], flows(d(0, "L"), d(3, "L/s"), d(1, "L/s"))), field: ["V"], exact: t => [.002 * t] },
  { h: sheet("Volume state, BDF", [source], { ...flows(d(2000, "L"), d(3, "L/s"), d(1, "L/s")), densidad: d(.8, "kg/L"), consumo_1: d("0.05*rho", "kg/(m3 s)") }, { metodo: "bdf" }), browserMethod: "rk45", field: ["V"], exact: t => [.04 + 1.96 * exp(-.05 * t)] },
  { h: sheet("Prescribed V(t) reaching zero", [source], { inicial_1: d(4, "kg"), volumen: d("2-0.4*t", "m3"), entrada_1_1: d(0, "kg/s"), salida_1_2: d(0, "kg/s"), consumo_1: d("0.2*rho", "kg/(m3 s)") }, { cierre: "volumen" }, total), field: ["m_A"], exact: t => [4 * exp(-.2 * t)], stop: 5 },
  { h: sheet("Local density in kg/L until depleted", [], { inicial_1: d(.002, "kg/L"), inicial_2: d(1, "kg/m3"), generacion_1: none, consumo_1: d(.4, "kg/(m3 s)"), generacion_2: d(.4, "kg/(m3 s)"), consumo_2: none }, {}, local), field: ["rho_A", "rho_B"], exact: t => [2 - .4 * t, 1 + .4 * t], stop: 5 },
  { h: sheet("Gross rate reaching zero", [], { inicial_1: d(2, "kg/m3"), inicial_2: d(1, "kg/m3"), generacion_1: d("1-0.5*t", "kg/(m3 s)"), consumo_1: none, generacion_2: none, consumo_2: none }, {}, local), field: ["rho_A", "rho_B"], exact: t => [2 + t - .25 * t * t, 1], stop: 2 },
);
cases[3].stop = 5;
const STATES = { V: "volume", m_A: "mass", rho_A: "density" };

// Forms the server must reject, with the reason and the located datum.
const rejected = [
  ["no closure selected", sheet("Pending closure", [], { inicial_1: d(4, "kg"), entrada_1_1: d(1, "kg/s"), salida_1_2: d(1, "kg/s") }, {}, total), /needs the volume or the mean density/],
  ["constant port with a time function", sheet("Port", [], { inicial_1: d(100, "L"), entrada_1_1: d("3+t", "L/s"), salida_1_2: d(1, "L/s") }), /caudalIds\.1: the port is declared constant/],
  ["missing outflow", sheet("Missing", [], { inicial_1: d(100, "L"), entrada_1_1: d(3, "L/s"), salida_1_2: d("", "L/s") }), /corrientes\.puerto\.2/],
  ["legacy implicit method", sheet("Implicit", [], LITRES.config.datos, { metodo: "euler_implicito" }), /BDF/],
];

const models = cases.map(c => modelRequest(c.h).modelo);
const answers = python([...models, ...rejected.map(r => modelRequest(r[1]).modelo), ...cases.slice(0, 1).map(c => modeloDesdeHojaMotor(c.h))]);
// A sheet authored before Solve supplies data keeps its equations: missing data are omitted, not referenced.
const drafts = [sheet("Volume draft", [], {}), sheet("Mass draft", [], {}, {}, total), sheet("Local draft", [], {}, {}, local)].map(h => modelRequest(h).modelo);
for (const m of drafts) ok(Object.keys(m.volumenes[0].inicial.cantidades.datoIds).length === 0, `${m.nombre}: missing initial data are omitted`);
const authored = spawnSync("python", ["-c", `
import sys, json
sys.path.insert(0, '.')
from core.modelo.equation_workbench import describe_for_authoring
from core.modelo.lector import leer_modelo_comun
print(json.dumps([len(describe_for_authoring(leer_modelo_comun(m))['equations']) for m in json.load(sys.stdin)]))`],
  { cwd: ROOT, input: JSON.stringify(drafts), encoding: "utf8", env: { ...process.env, PYTHONIOENCODING: "utf-8" } });
ok(authored.status === 0 && JSON.parse(authored.stdout).every(k => k > 0), `drafts keep their authoring equations (${authored.stdout || authored.stderr})`);

const report = [];
// Any use of the browser compiler or solver while Solve runs a volume or density state is counted.
let browserCalls = 0;
for (const [module, names] of [["modeloNumerico", ["compilarMotor"]], ["integracionMotor", ["resolverMotor", "resolverSistemaMotor"]]])
  for (const name of names) { const original = engine(module)[name]; engine(module)[name] = (...args) => { browserCalls++; return original(...args); }; }
for (const [k, c] of cases.entries()) {
  const name = c.h.nombre, model = models[k], answer = answers[k];
  leerModeloComun(structuredClone(model)); n++;
  ok(balanceEngineState(c.h) === STATES[c.field[0]] && model.matematico === null, `${name}: the browser sends assumptions and data, not equations`);
  ok(!!answer.ok, `${name}: solved by Python (${JSON.stringify(answer.error)})`);
  const result = leerResultados(answer.ok), browser = await resolverMotor(form(c.h.historial), { ...c.h.config, metodo: c.browserMethod ?? c.h.config.metodo });
  const t = result.ejes[0].valores, series = c.field.map(f => result.series.find(s => s.id === `campo.${f}_dominio`)?.valores);
  ok(result.estado === browser.estado && Math.abs(t.at(-1) - browser.tiempos.at(-1)) <= 1e-6 * t.at(-1), `${name}: same status and final time (${result.estado} ${t.at(-1)} / ${browser.estado} ${browser.tiempos.at(-1)})`);
  // Each solver is compared with the analytic solution at its own times, so no interpolation error enters.
  const error = (times, value) => { let e = 0, s = 0; times.forEach((x, q) => c.exact(x).forEach((y, j) => { e = Math.max(e, Math.abs(value(q, j) - y)); s = Math.max(s, Math.abs(y)); })); return e / s; };
  const py = error(t, (q, j) => series[j][q]), js = error(browser.tiempos, (q, j) => browser.valores[q][j][0]);
  ok(py < 1e-6, `${name}: Python agrees with the analytic solution (${py})`);
  ok(js < 1e-6, `${name}: the browser agrees with the analytic solution (${js})`);
  ok(result.verificaciones.length >= c.field.length && result.verificaciones.every(v => v.valor <= v.tolerancia), `${name}: integrated budgets close`);
  if (c.stop) ok(result.estado === "parcial" && Math.abs(t.at(-1) - c.stop) < 1e-6 * c.stop && !!result.procedencia.mensaje, `${name}: stops at t = ${c.stop} s with a reason (${t.at(-1)}: ${result.procedencia.mensaje})`);
  ok(resuelveEngineComun(c.h) && executionPath(c.h) === "common", `${name}: Solve runs on the server`);
  // What the user gets: the complete Solve path, with this answer as the server's response.
  browserCalls = 0;
  const read = await resolverHojaEngine(c.h, { transporte: async () => structuredClone(answer.ok) });
  ok(STATES[c.field[0]] === "mass" || browserCalls === 0, `${name}: Solve does not call the browser compiler or solver`);
  ok(read.motor === MOTOR_ENGINE_COMUN && read.estado === browser.estado && read.mensaje === (result.procedencia.mensaje ?? ""), `${name}: status and reason reach Solve`);
  ok(read.unidadEstado === browser.unidadEstado && JSON.stringify(read.componentes) === JSON.stringify(browser.componentes) && JSON.stringify(read.variablesNumericas) === JSON.stringify(browser.variablesNumericas), `${name}: same names, units and tolerances`);
  ok(read.valores.every((v, q) => v.length === c.field.length && v.every((x, j) => x[0] === series[j][q])), `${name}: Solve shows the published series`);
  const solve = error(read.tiempos, (q, j) => read.valores[q][j][0]);
  ok(solve < 1e-6, `${name}: Solve agrees with the analytic solution (${solve})`);
  const same = read.tiempos.map((x, q) => [q, browser.tiempos.findIndex(y => Math.abs(x - y) <= 1e-9 * c.h.config.muestras)]).filter(([, q]) => q >= 0);
  const size = Math.max(...browser.valores.flat(2).map(Math.abs)), gap = Math.max(...same.flatMap(([q, b]) => read.valores[q].map((v, j) => Math.abs(v[0] - browser.valores[b][j][0])))) / size;
  ok(same.length >= read.tiempos.length - 1 && gap < 1e-6, `${name}: Solve agrees with the old browser solver at ${same.length} common times (${gap})`);
  ok(read.conservacion.length === c.field.length && read.conservacion.every(x => Math.abs(x) < 1e-8 * Math.max(size, 1)), `${name}: budget of every state closes`);
  const charts = datosGraficasMotor(c.h, read, "tiempo"), before = datosGraficasMotor(c.h, browser, "tiempo");
  ok(charts.filas.length === read.tiempos.length && JSON.stringify(charts.variables) === JSON.stringify(before.variables), `${name}: Results offers the same variables`);
  report.push(`  ${name}: Python ${py.toExponential(1)}, browser ${js.toExponential(1)}, difference ${gap.toExponential(1)}`);
}
for (const [k, [name, , reason]] of rejected.entries()) {
  const { error } = answers[cases.length + k];
  ok(error && reason.test(error.mensaje), `${name}: located rejection (${JSON.stringify(error ?? "solved")})`);
}
// A state series with a missing value is refused: it never becomes a gap in a solved result.
for (const k of [0, 8]) for (const id of [`campo.${cases[k].field[0]}_dominio`, `campo.aux_${cases[k].field[0]}_dominio`]) {
  const broken = structuredClone(answers[k].ok); broken.series.find(s => s.id === id).valores[2] = null;
  await assert.rejects(() => resolverHojaEngine(cases[k].h, { transporte: async () => broken }), new RegExp(`no value for the series ${id} at sample 3`)); n++;
}
// A rejected model and an unavailable service end in an error; the browser never answers instead.
{
  const volume = cases[0].h, density = cases[8].h; browserCalls = 0;
  const refused = answers[cases.length + 2].error, missing = rejected[2][1];
  await assert.rejects(() => resolverHojaEngine(missing, { transporte: async () => { throw new Error(refused.mensaje); } }), /corrientes\.puerto\.2/); n++;
  const original = globalThis.fetch;
  try {
    for (const h of [volume, density]) for (const [failure, reason] of [
      [async () => { throw new TypeError("fetch failed"); }, /calculation service is not available \(fetch failed\)\. Nothing was calculated/],
      [async () => new Response("", { status: 503 }), /calculation service is not available \(HTTP 503\)\. Nothing was calculated/],
      [async () => new Response('{"formato": "rage.resu', { status: 200, headers: { "Content-Type": "application/json" } }), /answer of the calculation service is incomplete or unreadable \(HTTP 200\)\. No result was accepted/],
    ]) { globalThis.fetch = failure; await assert.rejects(() => resolverHojaEngine(h), reason); n++; }
  } finally { globalThis.fetch = original; }
  ok(browserCalls === 0, "no failure falls back to the browser solver");
}
// A saved implicit Euler stays in the document, is explained and is not offered; BDF is stored under its own name.
for (const k of [0, 8]) {
  const h = structuredClone(cases[k].h); h.config.metodo = "euler_implicito";
  ok(stateIdentity(h).unidadEstado === (k ? "kg/m3" : "m3") && modelRequest(h).modelo.estudio.metodoSolicitado === "euler_implicito" && h.config.metodo === "euler_implicito", "the saved method is read and sent unchanged");
  ok(/saved with implicit Euler.*not changed.*Adaptive implicit BDF/.test(methodIssue(h.config.metodo, executionPath(h))), "the saved method is explained");
  ok(JSON.stringify(methodOptions("bdf", executionPath(h)).map(o => o.value)) === '["rk45","bdf"]', "the implicit option stores bdf");
}
// Models exported before this change carry their own equations; they still solve to the same trajectory.
const legacy = answers.at(-1);
ok(!!legacy.ok && legacy.ok.series[0].valores.every((v, q) => Math.abs(v - (.1 + .002 * legacy.ok.ejes[0].valores[q])) < 1e-8), "a saved request with written equations is still readable");
console.log(report.join("\n"));
console.log(`Volume substitution: ${n} checks passed.`);
