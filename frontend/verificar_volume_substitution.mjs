// Density-volume and uniform local forms: parity between the retained browser solver
// (app/motor, used by Solve for the forms its reader cannot map yet) and the common
// Python path, for every closure of m = rho V. Each case also has an analytic solution.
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
const { resultadoDesdeComun, resuelveEngineComun } = engine("resolverEngine");
const { compilarHoja } = engine("modeloHojaMotor");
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
for (const [k, c] of cases.entries()) {
  const name = c.h.nombre, model = models[k], answer = answers[k];
  leerModeloComun(structuredClone(model)); n++;
  ok(balanceEngineState(c.h) === STATES[c.field[0]] && model.matematico === null, `${name}: the browser sends assumptions and data, not equations`);
  ok(!!answer.ok, `${name}: solved by Python (${JSON.stringify(answer.error)})`);
  const result = leerResultados(answer.ok), browser = await resolverMotor(form(c.h.historial), c.h.config);
  const t = result.ejes[0].valores, series = c.field.map(f => result.series.find(s => s.id === `campo.${f}_dominio`)?.valores);
  ok(result.estado === browser.estado && Math.abs(t.at(-1) - browser.tiempos.at(-1)) <= 1e-6 * t.at(-1), `${name}: same status and final time (${result.estado} ${t.at(-1)} / ${browser.estado} ${browser.tiempos.at(-1)})`);
  // Each solver is compared with the analytic solution at its own times, so no interpolation error enters.
  const error = (times, value) => { let e = 0, s = 0; times.forEach((x, q) => c.exact(x).forEach((y, j) => { e = Math.max(e, Math.abs(value(q, j) - y)); s = Math.max(s, Math.abs(y)); })); return e / s; };
  const py = error(t, (q, j) => series[j][q]), js = error(browser.tiempos, (q, j) => browser.valores[q][j][0]);
  ok(py < 1e-6, `${name}: Python agrees with the analytic solution (${py})`);
  ok(js < 1e-6, `${name}: the browser agrees with the analytic solution (${js})`);
  ok(result.verificaciones.length >= c.field.length && result.verificaciones.every(v => v.valor <= v.tolerancia), `${name}: integrated budgets close`);
  const common = STATES[c.field[0]] === "mass";
  ok(resuelveEngineComun(c.h) === common, `${name}: ${common ? "Solve runs on the server" : "Solve keeps the browser solver until its reader maps this state"}`);
  if (common) {
    const read = resultadoDesdeComun(c.h, compilarHoja(c.h), result);
    ok(read.unidadEstado === browser.unidadEstado && read.valores.every((v, q) => v[0][0] === series[0][q]) && read.conservacion.length === 1, `${name}: the Solve reader maps the server result`);
  }
  report.push(`  ${name}: Python ${py.toExponential(1)}, browser ${js.toExponential(1)}`);
}
for (const [k, [name, , reason]] of rejected.entries()) {
  const { error } = answers[cases.length + k];
  ok(error && reason.test(error.mensaje), `${name}: located rejection (${JSON.stringify(error ?? "solved")})`);
}
// Models exported before this change carry their own equations; they still solve to the same trajectory.
const legacy = answers.at(-1);
ok(!!legacy.ok && legacy.ok.series[0].valores.every((v, q) => Math.abs(v - (.1 + .002 * legacy.ok.ejes[0].valores[q])) < 1e-8), "a saved request with written equations is still readable");
console.log(report.join("\n"));
console.log(`Volume substitution: ${n} checks passed.`);
