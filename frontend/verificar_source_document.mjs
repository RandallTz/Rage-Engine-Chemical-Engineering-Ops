// Transform source equations: the document Python derives from the recorded assumptions
// (POST /modelo/source-document) against the browser writer it replaces for nonspatial sheets.
// Identities, dimensions, domains, conditions, values and the order of every additive term must
// be equal, because saved transformation selections refer to symbols and term positions.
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
const { iniciarRecorrido, recorridoMateria } = engine("recorridoMateria");
const { importarHojaMotor, leerHojaMotor } = load(path.join(HERE, "app/adimensionalizacion/desdeMotor"));
const { transformationDocument } = load(path.join(HERE, "app/models/transformationSelection"));
const { modeloBalancesDesdeHoja } = load(path.join(HERE, "motores/modelo/desdeHojaBalances"));
const { readSourceDocument } = load(path.join(HERE, "motores/modelo/sourceDocument"));

const BRIDGE = `
import sys, json, warnings
warnings.filterwarnings('ignore')
sys.path.insert(0, '.')
from fastapi import HTTPException
from backend.api_modelo import source_equations
out = []
for m in json.load(sys.stdin):
    try:
        out.append({'ok': source_equations({'modelo': m})})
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

const fixtures = crearHojasPruebaMateria().slice(0, 6), LITRES = fixtures[2], d = (texto, unidad) => ({ texto: String(texto), unidad });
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
const data = (h, datos) => ({ ...structuredClone(h), config: { ...h.config, datos: { ...h.config.datos, ...datos } } });
const named = (nombre, h) => ({ ...h, nombre });
const conversion = fixtures[5];
/** Sheets both writers translate. */
const shared = [
  ...fixtures,
  named("rate laws with literals", data(conversion, { consumo_1: d("0.2*m_A*(1+0.5*t)-0.01*m_B/2", "kg/h"), generacion_2: d("3*sqrt(m_A*m_total)*exp(-t/4)", "g/s"), generacion_1: d("max(0.1*m_A, 0.2*m_B)", "kg/s") })),
  named("powers and negative signs", data(conversion, { consumo_1: d("-(0.2-0.3)*m_A^2/m_total", "kg/s"), generacion_2: d("0.1*m_A^1.5", "kg/s"), consumo_2: d("m_B/(5+m_A)", "kg/s") })),
  sheet("volume state, Q(V)", [variable], { inicial_1: d(100, "L"), entrada_1_1: d("3+t/10", "L/s"), salida_1_2: d("0.1*V", "m3/s") }),
  sheet("prescribed V(t)", [source], { inicial_1: d(4, "kg"), volumen: d("2+0.3*t", "m3"), entrada_1_1: d(1, "kg/s"), salida_1_2: d(.5, "kg/s"), consumo_1: d("0.2*rho", "kg/(m3 s)") }, { cierre: "volumen" }, total),
  sheet("fixed V", [["Fixed boundary", { fija: true }], source], { inicial_1: d(6, "kg"), volumen: d(3000, "L"), entrada_1_1: d(0, "kg/s"), salida_1_2: d(0, "kg/s"), consumo_1: d("0.1*rho^2", "kg/(m3 s)") }, {}, total),
  sheet("uniform local densities", [], { inicial_1: d(2, "kg/m3"), inicial_2: d(0, "kg/m3"), generacion_1: d(0, "kg/(m3 s)"), consumo_1: d("0.2*rho_A", "kg/(m3 s)"), generacion_2: d("0.2*rho_A*rho_total", "kg/(m3 s)"), consumo_2: d(0, "kg/(m3 s)") }, {}, local),
];
/** Forms only Python translates. */
const added = [
  sheet("volume state with consumption", [source], { inicial_1: d(2, "m3"), densidad: d(.8, "kg/L"), entrada_1_1: d(3, "L/s"), salida_1_2: d(1, "L/s"), consumo_1: d("0.05*rho", "kg/(m3 s)") }),
  sheet("prescribed rho(t)", [source], { inicial_1: d(5, "kg"), densidad: d("10+t", "kg/m3"), entrada_1_1: d(0, "kg/s"), salida_1_2: d(0, "kg/s"), consumo_1: d(1, "kg/(m3 s)") }, { cierre: "densidad" }, total),
];
const rejected = [
  [named("step", data(conversion, { consumo_1: d("step(t-1)", "kg/s") })), /step/],
  [named("missing datum", data(conversion, { consumo_1: d("", "kg/s") })), /consumo\.1|consumo_1/],
];
const sheets = [...shared, ...added, ...rejected.map(r => r[0])], answers = python(sheets.map(modeloBalancesDesdeHoja));

/** Structural equality; numbers within rounding of the two unit tables. */
function same(a, b, at = "") {
  if (typeof a === "number" && typeof b === "number") return ok(Math.abs(a - b) <= 1e-14 * Math.max(Math.abs(a), Math.abs(b)), `${at}: ${a} / ${b}`);
  if (Array.isArray(a) && Array.isArray(b)) { ok(a.length === b.length, `${at}: length ${JSON.stringify(a)} / ${JSON.stringify(b)}`); return a.forEach((x, i) => same(x, b[i], `${at}[${i}]`)); }
  if (a && b && typeof a === "object" && typeof b === "object") { ok(Object.keys(a).sort().join() === Object.keys(b).sort().join(), `${at}: keys ${JSON.stringify(a)} / ${JSON.stringify(b)}`); return Object.keys(a).forEach(k => same(a[k], b[k], `${at}.${k}`)); }
  ok(a === b, `${at}: ${JSON.stringify(a)} / ${JSON.stringify(b)}`);
}
for (const [k, h] of shared.entries()) {
  const answer = answers[k];
  ok(!!answer.ok, `${h.nombre}: ${JSON.stringify(answer.error)}`);
  const server = readSourceDocument(answer.ok, h.id), browser = importarHojaMotor(h);
  const { id: _serverId, ...mathematical } = server.mathematical, { id: _browserId, ...reference } = browser.documento.modelo;
  same(mathematical, reference, h.nombre);
  same(Object.fromEntries(Object.entries(server.values).map(([id, v]) => [id, [Number(v.valor), v.unidad]])), Object.fromEntries(Object.entries(browser.valores).map(([id, v]) => [id, [Number(v.valor), v.unidad]])), `${h.nombre} values`);
  same(server.states.map(s => [s.componentId, s.fieldId]), browser.origen.componentes.map(c => [c.id, c.campoId]), `${h.nombre} states`);
  const document = await transformationDocument(h, undefined, async () => answer.ok);
  same(document.formas, browser.documento.formas, `${h.nombre} form`);
}
for (const [k, h] of added.entries()) {
  const answer = answers[shared.length + k];
  ok(!!answer.ok && leerHojaMotor(h).importacion === null, `${h.nombre}: derived by Python only (${JSON.stringify(answer.error)})`);
}
for (const [k, [h, reason]] of rejected.entries()) {
  const { error } = answers[shared.length + added.length + k];
  ok(error && reason.test(error.message), `${h.nombre}: located rejection (${JSON.stringify(error)})`);
  await assert.rejects(transformationDocument(h, undefined, async () => { throw new Error(error.message); }), reason, `${h.nombre}: no fallback to the browser writer`); n++;
}
await assert.rejects(transformationDocument(shared[0], undefined, async () => ({ ...answers[1].ok })), /another model/); n++;
console.log(`Transform source equations: ${n} checks passed on ${shared.length} shared sheets and ${added.length} forms only Python derives.`);
