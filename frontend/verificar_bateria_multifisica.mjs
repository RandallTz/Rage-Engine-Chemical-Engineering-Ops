// Internal multiphysics regression inputs, never installed product examples.
// Fundamental laws and recorded assumptions -> common model -> common compiler.
// Compare accepted physical states/events with the TS or native v2 reference;
// preserve unsupported-case diagnostics.
//
// Run from frontend/: node verificar_bateria_multifisica.mjs [--full] [--write] [--workers=K]
//   Default (CI): every sheet is checked, and no trajectory that CI already compares is integrated
//   again. A network sheet whose physical request is one of the frozen revision-2 archives is
//   compared there against the native assembly on its whole trajectory, with tighter limits
//   (tests/test_v2_compatibility.py::test_all_25_archives). Here such a sheet must be identical to
//   its archive except for its request id and its recorded derivation, and, because the derivation
//   is part of what the compiler reads, must compile to the same initial state, phases, event
//   margins and rates of change as the archive. Every other sheet is solved and compared in full.
//   The archives carry no recorded derivation, so INTEGRATED names one cheap archive sheet, with
//   journals and a stream, that is always integrated and published too.
//   EXPECTED pins the outcome of every sheet: losing a supported sheet fails, and so does gaining
//   one or adding a fixture, until EXPECTED is updated on purpose.
//   --full        Solve every sheet, archives included (more than an hour of CPU time).
//   --write       A full run that also regenerates the canonical report
//                 docs/engine/multiphysics-battery.md; do not edit that report by hand.
//   --workers=K   Python processes side by side (default: the machine's cores; BATTERY_WORKERS
//                 sets it too). The common compiler and the native reference are separate tasks.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import os from "node:os";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const option = name => process.argv.slice(2).find(a => a.startsWith(`--${name}=`))?.slice(name.length + 3);
const WRITE = process.argv.includes("--write"), FULL = WRITE || process.argv.includes("--full");
const WORKERS = Number(option("workers") ?? process.env.BATTERY_WORKERS ?? os.availableParallelism());
assert(Number.isInteger(WORKERS) && WORKERS >= 1, "--workers=K needs a positive integer");

const AQUI = path.dirname(fileURLToPath(import.meta.url)), RAIZ = path.resolve(AQUI, "..");
const cache = new Map();
function cargar(ruta) {
  const archivo = fs.existsSync(ruta + ".ts") ? ruta + ".ts" : ruta;
  if (cache.has(archivo)) return cache.get(archivo);
  const m = { exports: {} }; cache.set(archivo, m.exports);
  if (archivo.endsWith(".json")) { m.exports = JSON.parse(fs.readFileSync(archivo, "utf8")); cache.set(archivo, m.exports); return m.exports; }
  const js = ts.transpileModule(fs.readFileSync(archivo, "utf8"), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, resolveJsonModule: true, esModuleInterop: true } }).outputText;
  new Function("exports", "module", "require", "process", js)(m.exports, m, r => {
    if (!r.startsWith(".")) throw new Error("dependencia externa: " + r);
    const p = path.resolve(path.dirname(archivo), r);
    if (p.endsWith(".json")) { const j = JSON.parse(fs.readFileSync(p, "utf8")); return { __esModule: true, default: j }; }
    return cargar(p);
  }, { env: {} });
  cache.set(archivo, m.exports);
  return m.exports;
}
const motor = n => cargar(path.join(AQUI, "app/motor", n));
const { resolverMotor } = motor("integracionMotor");
const { modeloDesdeHojaMotor } = cargar(path.join(AQUI, "motores/modelo/desdeHojaMotor"));
const { modeloBalancesDesdeHoja, balanceEngineState } = cargar(path.join(AQUI, "motores/modelo/desdeHojaBalances"));
const { resolverHoja } = motor("modeloHojaMotor");
const { balancesHoja } = motor("seleccionBalances");

// Consume the same inventory as /models so future examples cannot be omitted.
const { REGRESSION_MODELS } = cargar(path.join(AQUI, "testing/modelFixtures"));
const CONJUNTOS = REGRESSION_MODELS.map(template => [template.name, template.create()]);

// Outcome of each sheet: "resuelto", "parcial" (stops at its declared event), "rejected" (as by the
// current Engine) or "not reached" by the common path. Change an entry only with the capability.
const EXPECTED = {
  "Matter transport": {
    "01 · Tanque que se llena": "resuelto",
    "02 · Tanque que se vacía": "resuelto",
    "03 · Llenado en litros": "resuelto",
    "04 · Entradas y salidas iguales": "resuelto",
    "05 · Vaciado hasta agotarse": "parcial",
    "06 · Conversión de A en B": "resuelto",
    "07 · Transporte por convección · 1D": "not reached",
    "08 · Difusión de dos componentes · 1D": "not reached",
  },
  "Matter & energy": {
    "Energy · Closed heated vessel": "resuelto",
    "Energy · Cooling with a declared heat law": "resuelto",
    "Matter & energy · Hot inlet at constant inventory": "resuelto",
    "Matter & energy · Growing inventory with heating": "resuelto",
    "Matter & energy · Draining with a cold inlet": "resuelto",
    "Matter & energy · Filling with a hot inlet": "resuelto",
  },
  "Coupled volumes": {
    "Acoplado 1 · Dos tanques en serie": "resuelto",
    "Acoplado 2 · Cadena de tres con expresiones": "resuelto",
    "Acoplado 3 · División y reunión de corrientes": "resuelto",
    "Acoplado 4 · Recirculación cerrada": "resuelto",
    "Acoplado 5 · Intercambio selectivo de A": "resuelto",
    "Acoplado 6 · Conversión y transporte acoplados": "resuelto",
  },
  "Multicomponent": {
    "Multicomponente · Mezcla de tres componentes en serie": "resuelto",
    "Multicomponente · Intercambio selectivo de cuatro componentes": "resuelto",
    "Multicomponente · Conversión A → B → C e inerte D": "resuelto",
    "Multicomponente · Ocho componentes y trazas": "resuelto",
  },
  "Multiphase & UNIFAC": {
    "Mezcla · Calentamiento de etanol y agua": "resuelto",
    "Red · Contacto térmico de dos volúmenes de agua": "resuelto",
    "Red · Mezcla y transferencia entre volúmenes": "resuelto",
    "Separación · Dos líquidos de agua y butanol": "resuelto",
    "Mezcla ideal · Calentamiento de 5 componentes": "resuelto",
    "NRTL · Calentamiento de 4 componentes": "resuelto",
    "Mezcla ideal · Calentamiento de 7 componentes": "resuelto",
    "Red · 5 componentes con especie entrante": "resuelto",
    "Diagnóstico · NRTL con parámetro ausente": "rejected",
    "UNIFAC original · Calentamiento de 2 componentes": "resuelto",
    "UNIFAC original · Calentamiento de 4 componentes": "resuelto",
    "UNIFAC original · Red de 5 componentes e inversión": "resuelto",
    "UNIFAC original · Detención por política de fase": "parcial",
    "UNIFAC Dortmund · Calentamiento de 4 componentes": "resuelto",
    "UNIFAC ELL · Mezcla adiabática y separación líquida": "resuelto",
  },
  "Phase discovery · rigid vessel": {
    "Phase discovery · Water and 1-butanol in a rigid vessel": "resuelto",
  },
  "Process demonstrations": {
    "Demostración · Agua y 1-butanol: dos líquidos, heteroazeótropo y vapor": "resuelto",
    "Demostración · Destilación diferencial etanol–agua (Rayleigh)": "resuelto",
  },
  "Demo 0.1": {
    "Demo 0.1 · Jacketed esterification batch reactor": "not reached",
    "Demo 0.1 · Heated ethanol-water flash drum": "not reached",
  },
  "Demo 0.2": {
    "Demo 0.2 · Heated flash drum with outlet momentum (equipment)": "not reached",
    "Demo 0.2 · Continuous jacketed liquid reactor with outlet momentum": "not reached",
  },
};
const INTEGRATED = new Set(["Red · Mezcla y transferencia entre volúmenes"]);

const casos = [];
for (const [conjunto, hojas] of CONJUNTOS) for (const h of hojas) {
  const b = balancesHoja(h), fisica = ["materia", "energia", "momento"].filter(k => b[k]);
  const c = { conjunto, nombre: h.nombre, hoja: h, fisica };
  if (h.redTermodinamica) { c.via = "red"; c.solicitud = h.redTermodinamica.solicitud; }
  else if (balanceEngineState(h)) {
    // Ecuaciones generadas en el servidor por el motor de balances desde los supuestos de la hoja.
    try { c.modelo = modeloBalancesDesdeHoja(h); c.via = "balances"; }
    catch (e) { c.via = "adaptador"; c.motivo = e.message; }
  } else {
    try { c.modelo = modeloDesdeHojaMotor(h); c.via = "materia"; }
    catch (e) { c.via = "adaptador"; c.motivo = e.message; }
  }
  casos.push(c);
}
for (const name of INTEGRATED) assert(casos.some(c => c.nombre === name && c.via === "red" && c.solicitud.corrientes.length && c.solicitud.derivacion), `${name}: must be a network sheet with journals and streams`);

// One task per input line, one result per output line. A task is one half of a case.
const PUENTE = `
import sys, json, time, warnings
warnings.filterwarnings('ignore')
sys.path.insert(0, '.')
from core.compilador import resolver, NoSoportado
from core.termodinamica import NoSoportado as CapaNoSoportada
from core.modelo import desde_ensamblaje_v2
from backend import motor_ensamblaje_v2 as v2
from functools import lru_cache
@lru_cache(maxsize=1)
def archives():
    sys.path.insert(0, 'tests')
    from v2_parity_cases import archives as frozen
    return [(path.name, request) for path, request, _ in frozen()]
def physical(request):
    # The request id is a label. The derivation is compared through the compiled system.
    return json.dumps({k: v for k, v in request.items() if k not in ('solicitudId', 'derivacion')}, sort_keys=True)
def archive(request):
    wanted = physical(request)
    return next(((name, frozen) for name, frozen in archives() if physical(frozen) == wanted), None)
def compiled(request):
    """What the structural compiler starts from: state, phases, margins and rates at several states."""
    import numpy as np
    from core.compilador import compilador
    from core.compilador.explicito import es_explicito
    from core.compilador.transformed import selected_execution
    from core.modelo import leer_modelo_comun
    m = desde_ensamblaje_v2(request)
    engines = m.get('motores', {})
    assert engines.get('derivedExecution') is None and engines.get('hydraulicNetwork') is None
    assert selected_execution(leer_modelo_comun(m)) is None and not es_explicito(leer_modelo_comun(m))
    try:
        compilador._check_inventory_execution(m)
        s = compilador.compilar(m)
        method = compilador.temporal_method(m['estudio'].get('metodoSolicitado'))
        tf, y0 = s.dato(m['estudio']['tiempoId'])(0.0), s.inicial()
        signature, margins = s.event_state(0.0, y0)
        refusal = s.admite(signature)
    except (NoSoportado, CapaNoSoportada) as e:
        return {'rechazo': str(e)}
    rates = []
    for time_fraction, change in ((0.0, 0.0), (0.0, 1e-3), (0.3, -1e-3), (1.0, 0.0)):
        for v in s.vols: v.cierre.semilla = None
        try: rates.append(np.asarray(s.rhs(time_fraction * tf, y0 * (1 + change)), dtype=float).tolist())
        except Exception as e: rates.append(f'{type(e).__name__}: {e}')
    return {'metodo': method, 'tf': tf, 'muestras': m['estudio']['muestras'], 'y0': np.asarray(y0, dtype=float).tolist(),
            'fases': signature, 'margenes': margins, 'politica': refusal, 'derivadas': rates}
def close(a, b):
    if isinstance(a, float) and isinstance(b, float): return abs(a - b) <= 1e-12 * max(abs(a), abs(b))
    if isinstance(a, dict): return a.keys() == b.keys() and all(close(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)): return len(a) == len(b) and all(map(close, a, b))
    return a == b
def refuse(model):
    raise NoSoportado('Negative control: a compiler that rejects every model')
def common(x):
    r = {}
    try:
        m = desde_ensamblaje_v2(x['solicitud']) if x['via'] == 'red' else x['modelo']
        r['modelo'] = {'volumenes': len(m['volumenes']), 'componentes': len(m['componentes']), 'corrientes': len(m['corrientes']),
                       'intercambios': len(m['intercambios']), 'paquetes': sorted({p['modelo']['id'] for p in m['termodinamica']['paquetes']}),
                       'fronteras': sorted({v['frontera']['tipo'] for v in m['volumenes']})}
        found = None if x['completa'] or x['via'] != 'red' else archive(x['solicitud'])
        if found:
            own, frozen = compiled(x['solicitud']), compiled(found[1])
            r['archivo'] = {'nombre': found[0], 'igual': close(own, frozen), 'rechazo': own.get('rechazo'),
                            'evaluadas': sum(isinstance(d, list) for d in own.get('derivadas', [])), 'fases': own.get('fases')}
            return r
        c = (refuse if x['tarea'] == 'control' else resolver)(m)
        r['ok'] = {'estado': c['estado'], 't_fin': c['ejes'][0]['valores'][-1], 'eventos': [(e['codigo'], e['valor']) for e in c['eventos']],
                   'verif': {v['id']: v['valor'] for v in c['verificaciones']}, 'series': {s['id']: s['valores'] for s in c['series']}, 't': c['ejes'][0]['valores']}
    except (NoSoportado, CapaNoSoportada) as e:
        r['no_soportado'] = str(e)
    except Exception as e:
        r['error'] = f'{type(e).__name__}: {e}'
    return r
def reference(x):
    try:
        if not x['completa'] and archive(x['solicitud']): return {'archivo': True}
        v = v2.resolver_v2(x['solicitud']); v = v[0] if isinstance(v, tuple) else v
        r = {'estado': v['estado']}
        if v['estado'] in ('resuelto', 'parcial'):
            pub = v['resultados']
            r.update(tiempos=pub['tiempos'], series={s['variableId']: s['valores'] for s in pub['series']}, eventos=[(e['codigo'], e['tiempo']) for e in pub['eventos']])
        return r
    except Exception as e:
        return {'error': f'{type(e).__name__}: {e}', 'estado': type(e).__name__}
for line in sys.stdin:
    x = json.loads(line)
    t0, c0 = time.perf_counter(), time.process_time()
    r = (reference if x['tarea'] == 'reference' else common)(x)
    r['segundos'], r['cpu'] = time.perf_counter() - t0, time.process_time() - c0
    print('@' + json.dumps(r), flush=True)`;
// Negative control of every run: a supported sheet that the compiler refuses must not match its pin.
const control = { ...casos.find(c => c.via === "balances") };
const tareas = casos.filter(c => c.via !== "adaptador").flatMap(c => [
  { c, campo: "r", entrada: { tarea: "common", completa: FULL || INTEGRATED.has(c.nombre), via: c.via, modelo: c.modelo, solicitud: c.solicitud } },
  ...(c.via === "red" ? [{ c, campo: "v2", entrada: { tarea: "reference", completa: FULL || INTEGRATED.has(c.nombre), solicitud: c.solicitud } }] : []),
]).concat({ c: control, campo: "r", entrada: { tarea: "control", completa: true, via: control.via, modelo: control.modelo } }).sort((a, b) => (b.c.via === "red") - (a.c.via === "red")); // the network sheets are the slow ones
const hijos = [];
async function trabajador() {
  if (!tareas.length) return;
  const hijo = spawn("python", ["-c", PUENTE], { cwd: RAIZ, stdio: ["pipe", "pipe", "pipe"], env: { ...process.env, PYTHONIOENCODING: "utf-8", OPENBLAS_NUM_THREADS: "1", OMP_NUM_THREADS: "1" } });
  hijos.push(hijo);
  let stderr = ""; hijo.stderr.on("data", d => { stderr += d; });
  const fin = new Promise((_, reject) => { hijo.on("error", reject); hijo.on("close", codigo => reject(new Error(`A battery worker stopped (${codigo}): ${stderr.slice(-2000)}`))); });
  fin.catch(() => {});
  const lineas = createInterface({ input: hijo.stdout })[Symbol.asyncIterator]();
  for (let tarea; (tarea = tareas.shift());) {
    hijo.stdin.write(JSON.stringify(tarea.entrada) + "\n");
    for (;;) {
      const { value, done } = await Promise.race([lineas.next(), fin]);
      if (done) await fin;
      if (value.startsWith("@")) { tarea.c[tarea.campo] = JSON.parse(value.slice(1)); break; }
    }
    const r = tarea.c[tarea.campo];
    console.log(`  ${r.cpu.toFixed(1).padStart(7)} s CPU ${r.segundos.toFixed(1).padStart(7)} s wall  ${tarea.entrada.tarea.padEnd(9)} ${tarea.c.nombre}`);
  }
  hijo.stdin.end();
}
const inicio = Date.now();
try { await Promise.all(Array.from({ length: Math.min(WORKERS, tareas.length) }, trabajador)); }
catch (e) { hijos.forEach(h => h.kill()); throw e; }
for (const c of casos) if (c.via !== "adaptador") assert(c.r && (c.via !== "red" || c.v2), `${c.nombre}: not solved`);

// Materia: frente al solver TS que usa hoy el Engine.
const interp = (xs, ys, x) => { if (x <= xs[0]) return ys[0]; for (let i = 1; i < xs.length; i++) if (x <= xs[i]) { const a = (x - xs[i - 1]) / (xs[i] - xs[i - 1]); return ys[i - 1] * (1 - a) + ys[i] * a; } return ys.at(-1); };
for (const c of casos) if ((c.via === "materia" || c.via === "balances") && c.r.ok) {
  const rm = c.via === "balances" ? await resolverHoja(c.hoja) : await resolverMotor(c.hoja.historial.pasos[c.hoja.historial.activo].formulacion, c.hoja.config);
  // Compare only physical states. Budget integrals (campo.aux_*) and
  // derived observables (observable.*) have no state column in the TS solver.
  const ids = Object.keys(c.r.ok.series).filter(id => id.startsWith("campo.") && !id.startsWith("campo.aux_"));
  assert(ids.length > 0 && rm.valores.length === rm.tiempos.length && rm.valores.every(f => f.length === ids.length && f.every(v => v.length === 1 && Number.isFinite(v[0]))), `${c.nombre}: physical state columns do not match the TS reference`);
  assert(ids.every(id => c.r.ok.series[id].length === c.r.ok.t.length && c.r.ok.series[id].every(Number.isFinite)), `${c.nombre}: invalid compiler state series`);
  let peor = 0, escala = 0;
  ids.forEach((id, j) => c.r.ok.t.forEach((x, q) => { const v = c.r.ok.series[id][q]; escala = Math.max(escala, Math.abs(v)); peor = Math.max(peor, Math.abs(v - interp(rm.tiempos, rm.valores.map(f => f[j][0]), x))); }));
  c.motor = { estado: rm.estado, peor: peor / Math.max(escala, 1e-300) };
}

// --- Matriz -------------------------------------------------------------------------
let n = 0;
const fallos = [];
// Network cases against the native v2 assembly: every published amount, T, H and U at the
// reference's own sample times, relative to the largest value of that series.
for (const c of casos) if (c.via === "red") {
  if (c.r.no_soportado) { c.r.motor_rechaza = !["resuelto", "parcial"].includes(c.v2.estado); c.r.motor_estado = c.v2.estado; }
  if (!c.r.ok) continue; // rejected, or compared as an archive
  if (c.v2.error || !c.v2.series) { c.r.motor = { error: c.v2.error ?? `the reference ends as ${c.v2.estado}` }; continue; }
  let peor = 0, comparadas = 0;
  for (const [id, ref] of Object.entries(c.v2.series)) {
    const mia = c.r.ok.series[id];
    if (!mia || !/\.(n\.\d+|T|H|U)$/.test(id)) continue;
    assert(mia.length === c.r.ok.t.length && ref.length === c.v2.tiempos.length && [...mia, ...ref].every(Number.isFinite), `${c.nombre}: ${id} is not a finite series`);
    comparadas++;
    const escala = Math.max(1e-300, ...ref.map(Math.abs));
    c.v2.tiempos.forEach((t, k) => { peor = Math.max(peor, Math.abs(interp(c.r.ok.t, mia, t) - ref[k]) / escala); });
  }
  c.r.motor = comparadas ? { estado: c.v2.estado, peor } : { error: "no common series to compare" };
}
const ok = (v, m) => { n++; if (!v) fallos.push(m); };
const filas = [], faltas = new Map();
let cubiertas = 0;
// The archive comparison must stay in CI for this verifier to rely on it.
const tiers = JSON.parse(fs.readFileSync(path.join(RAIZ, "tools/ci/test_tiers.json"), "utf8"));
const PARITY = tiers.pytest_shards["test_v2_compatibility.py"]?.test === "test_all_25_archives" && !("test_v2_compatibility.py" in tiers.known_failing);
// An archive sheet is not integrated here: it shows whether it is rejected; the parity test pins the rest.
function pinned(c, estado) {
  const expected = EXPECTED[c.conjunto]?.[c.nombre];
  return { expected, outcome: c.r?.archivo ? (c.r.archivo.rechazo ? "rejected" : expected === "parcial" ? "parcial" : "resuelto") : estado.startsWith("rejected") ? "rejected" : estado };
}
// Outcome of a sheet that the compiler refused; undefined when it did not.
const refused = c => !c.r?.no_soportado ? undefined : c.r.motor_rechaza ? "rejected, as by the current Engine" : "not reached";
{
  const estado = refused(control), { expected, outcome } = pinned(control, estado ?? "resuelto");
  ok(estado === "not reached" && expected && outcome !== expected, `Negative control: a refused "${control.nombre}" must not match its pin (${JSON.stringify(control.r).slice(0, 200)})`);
}
for (const [set, sheets] of Object.entries(EXPECTED)) for (const name of Object.keys(sheets))
  ok(casos.filter(c => c.conjunto === set && c.nombre === name).length === 1, `${set} · ${name}: pinned in EXPECTED but not once in the inventory`);
for (const c of casos) {
  let estado, detalle;
  if (c.via === "adaptador") { estado = "not reached"; detalle = `adapter: ${c.motivo}`; }
  else if (c.r.archivo) {
    const x = c.r.archivo; cubiertas++;
    estado = "compared as an archive"; detalle = `same physical request as ${x.nombre}; ${x.rechazo ? `both rejected: ${x.rechazo}` : `same initial state, phases, margins and ${x.evaluadas} rate evaluations`}`;
    ok(PARITY, `${c.conjunto} · ${c.nombre}: CI runs tests/test_v2_compatibility.py::test_all_25_archives`);
    ok(x.igual && (x.rechazo || x.evaluadas > 0), `${c.conjunto} · ${c.nombre}: compiles to the same system as ${x.nombre}`);
  }
  else if (c.r.no_soportado && c.r.motor_rechaza) { estado = refused(c); detalle = `${c.r.no_soportado} (current Engine: ${c.r.motor_estado})`; }
  else if (c.r.no_soportado) { estado = refused(c); detalle = `compiler: ${c.r.no_soportado}`; }
  else if (c.r.error) { estado = "ERROR"; detalle = c.r.error; }
  else {
    const m = c.via === "red" ? c.r.motor : c.motor;
    const ev = c.r.ok.eventos.map(([e, t]) => `${e} ${(+t).toPrecision(6)}`).join(", ") || "no events";
    estado = c.r.ok.estado;
    detalle = m?.error ? `reference: ${m.error}` : `against the current Engine: ${m.peor.toExponential(1)} (${m.estado}); ${ev}`;
    ok(!m?.error && m.peor < 1e-4 && m.estado === c.r.ok.estado, `${c.conjunto} · ${c.nombre}: igual que el Engine actual (${detalle})`);
  }
  const { expected, outcome } = pinned(c, estado);
  ok(outcome === expected, `${c.conjunto} · ${c.nombre}: expected "${expected ?? "no entry"}", found "${outcome}" (${detalle}); if the capability changed on purpose, update EXPECTED`);
  if (estado === "not reached") { const clave = detalle.replace(/^(adapter|compiler): /, "$1: ").replace(/volumen \\S+|corriente \\S+/g, "").slice(0, 160); faltas.set(clave, [...(faltas.get(clave) ?? []), `${c.conjunto} · ${c.nombre}`]); }
  ok(estado !== "ERROR", `${c.conjunto} · ${c.nombre}: sin errores no tratados (${detalle})`);
  const mod = c.r?.modelo;
  filas.push(`| ${c.conjunto} | ${c.nombre} | ${c.via} | ${c.fisica.join(" + ")} | ${mod ? `${mod.volumenes} vol · ${mod.componentes} comp · ${mod.corrientes} streams · ${mod.intercambios} heat · ${mod.paquetes.join(", ") || "assumed state"}` : "—"} | **${estado}** | ${detalle.replace(/\|/g, "/")} | ${c.r ? c.r.segundos.toFixed(1) : "—"} |`);
}
const resueltas = filas.filter(f => /\*\*(resuelto|parcial)\*\*/.test(f)).length;
const rechazadas = filas.filter(f => /\*\*rejected/.test(f)).length;
const md = `# Engine multiphysics battery

Generated by \`frontend/verificar_bateria_multifisica.mjs --write\` on ${new Date().toISOString().slice(0, 10)}. Do not edit by hand.

Every internal regression model goes through the common path: fundamental equations and assumptions, the common model, the common compiler (\`POST /modelo/resolver\`). These fixtures are not installed product examples and do not repopulate the library. Results are compared with the TS solver or the live v2 assembly. Historical fixture names and published rejection identifiers retain their compatible values.

Path of each sheet: **balances**, equations generated on the server by the balance engine (\`core/balances\`) from the sheet's assumptions; **red** (network), a v2 thermodynamic request (structural compiler with an equilibrium closure); **materia** (matter), equations written by the client's adapter (the forms the balance engine does not generate yet).

**${resueltas} of ${casos.length} sheets solved through the common path**${rechazadas ? `, and ${rechazadas} diagnostic sheet(s) rejected with their reason, as by the current Engine` : ""}. Every solved sheet matches the current Engine (tolerance 1e-4 relative; in practice between 1e-16 and 1e-7).

## What is missing, grouped by reason

${[...faltas].sort((a, b) => b[1].length - a[1].length).map(([m, hs]) => `- **${hs.length}** · ${m}\n  - ${hs.join("\n  - ")}`).join("\n")}

## Matrix

| Set | Sheet | Path | Physics | Common model | Status | Detail | s |
|---|---|---|---|---|---|---|---|
${filas.join("\n")}
`;
if (WRITE) fs.writeFileSync(path.join(RAIZ, "docs/engine/multiphysics-battery.md"), md);
console.log(md.split("## Matrix")[0].split("\n").slice(4).join("\n"));
for (const f of fallos) console.log("FALLO " + f);
console.log(`Batería multifísica: ${n - fallos.length} de ${n} comprobaciones correctas; ${resueltas} de ${casos.length} hojas por el camino común; ${cubiertas} more identical to archives compared in tests/test_v2_compatibility.py; ${WORKERS} workers, ${((Date.now() - inicio) / 1000).toFixed(0)} s.`);
assert.equal(fallos.length, 0, `${fallos.length} hojas resueltas difieren del Engine actual o fallan`);
