// What is kept of a result, the units shown, the points of a study, the table for a spreadsheet and the mixture diagram.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { load } from '../../../modules/load-module.mjs';
let checks = 0; const eq = (a, b, t) => { assert.deepEqual(a, b, t); checks++; }, ok = (v, t) => { assert.ok(v, t); checks++; }, refused = (f, t) => { assert.throws(f, undefined, t); checks++; };
const memory = () => { const m = new Map(); return { get length() { return m.size; }, key: (i) => [...m.keys()][i] ?? null, getItem: (k) => m.get(k) ?? null, setItem(k, v) { if (this.full) { const e = new Error('full'); e.name = 'QuotaExceededError'; throw e; } m.set(k, v); }, removeItem: (k) => { m.delete(k); } }; };
globalThis.window = { localStorage: memory(), addEventListener() {}, removeEventListener() {} };
const { keepLast, keepVersion, forgetVersion, forgetKept, readKept, readKeptResults, MOST_VERSIONS } = load('app/plants/engine/keptResults'), { displayUnits, readFactors } = load('app/plants/engine/displayUnits');
const { variables, withValue, spaced, rangeProblem, outputs, readOutput, runStudy, studyRevision, MOST } = load('app/plants/engine/study'), { cell, resultCsv } = load('app/plants/engine/csv'), { mixtureRequest, readMixture } = load('app/plants/engine/mixture');
const { readPlant } = load('app/plants/document/contract'), { numericRevision } = load('app/plants/engine/revision'), { createCalculationRun, isOutdated } = load('app/plants/engine/calculationRun');

const q = (text, unit) => ({ text, unit }), block = (id, level, parent, kind, conditions = {}, template = null) => ({ id, level, parent, kind, name: id.toUpperCase(), basis: { type: 'calculated' }, conditions, template });
const plant = readPlant({ format: 'rage.plant', version: 1, id: 'p', name: 'Test', propertyPackage: null, substances: [{ id: 'sub1', name: '=Ethanol', cas: '64-17-5' }], layout: {},
  materials: [{ id: 'raw', role: 'raw_material', name: 'Feed', state: 'liquid', composition: { basis: 'mass', fractions: { sub1: q('1', '1') } }, temperature: q('25', 'degC'), pressure: null, amount: q('100', 'kg/h'), pieceSize: null }, { id: 'out', role: 'product', name: 'Product, "pure"' }],
  blocks: [block('stage', 'stage', null, 'preparation'), block('op', 'operation', 'stage', 'heating'), block('eq', 'equipment', 'op', 'heater', { duty: q('5', 'kW') }, { id: 't', version: '1', fingerprint: 'f' }), block('bare', 'equipment', 'op', 'heater', { duty: q('7', 'kW') })],
  streams: [{ id: 's1', parent: null, name: '1', from: { material: 'raw' }, to: { block: 'stage' } }, { id: 's2', parent: null, name: '2', from: { block: 'stage' }, to: { material: 'out' } }] });
const stream = (id, from, to, temperature) => ({ id, name: id, from, to, massFlow: 0.5, molarFlow: 10, temperature, pressure: 2e5, phase: 'liquid', vapourFraction: 0, specificEnthalpy: null, reason: null, substances: [{ substance: 'sub1', massFlow: 0.5, molarFlow: 10, massFraction: 1, moleFraction: 1 }] });
const balance = { entering: 0.5, leaving: 0.5, difference: 0, relative: 0 }, result = { format: 'rage.plant-result', version: 1, plant: 'p', mode: 'steady', sourceSignature: 'x', materials: { mass: [], mole: [] }, notices: [], limits: [],
  streams: [stream('s1', { block: null, material: 'raw' }, { block: 'eq', material: null }, 298.15), stream('s2', { block: 'eq', material: null }, { block: null, material: 'out' }, null)], equipment: [{ block: 'eq', unit: { id: 't', version: '1', fingerprint: 'f' }, calculatedAs: 'a tank', heat: 5000, work: null, temperature: 350, liquidVolume: 0.02 }],
  balance: { mass: balance, energy: { ...balance, heat: 5000, work: 0 }, substances: [] } };

// Kept results: beside the plant, over the copy that another window may have changed, and never written over a damaged one.
const revision = numericRevision(plant), kept = { result, revision, finishedAt: 5 };
eq(readKept('p').kept.versions, []); ok(readKept('p') === readKept('p'), 'the same object while nothing changes'); eq(keepLast('p', kept), null); eq(readKept('p').kept.last.revision, revision);
eq(keepVersion(plant, 'First', kept), null); const first = readKept('p').kept.versions[0]; eq([first.name, first.plant.id, first.result.equipment[0].heat], ['First', 'p', 5000]); eq(keepLast('p', { ...kept, finishedAt: 9 }), null); eq(readKept('p').kept.versions.length, 1, 'a new run keeps the versions');
for (let i = 1; i < MOST_VERSIONS; i++) eq(keepVersion(plant, `v${i}`, kept), null); ok(/At most/.test(keepVersion(plant, 'one more', kept))); eq(forgetVersion('p', first.id), null); eq(readKept('p').kept.versions.length, MOST_VERSIONS - 1);
window.localStorage.full = true; ok(/no room/.test(keepLast('p', kept))); window.localStorage.full = false; eq(readKept('p').kept.last.finishedAt, 9, 'the last copy stays');
window.localStorage.setItem('rage.plant-results.v1.p', '{"damaged"'); ok(readKept('p').kept === null && /cannot be read/.test(readKept('p').problem)); ok(/cannot be read/.test(keepLast('p', kept))); eq(window.localStorage.getItem('rage.plant-results.v1.p'), '{"damaged"'); forgetKept('p'); eq(readKept('p').kept.last, null);
const whole = { format: 'rage.plant-results', version: 1, plant: 'p', last: kept, versions: [] }; eq(readKeptResults(whole), whole);
for (const bad of [{ ...whole, plant: 'other' }, { ...whole, extra: 1 }, { ...whole, version: 2 }, { ...whole, last: { ...kept, finishedAt: null } }, { ...whole, versions: [{ ...kept, id: 'a', name: ' ', plant }] }, { ...whole, versions: [1, 1].map(() => ({ ...kept, id: 'a', name: 'n', plant })) }]) refused(() => readKeptResults(bad));
const run = createCalculationRun(); run.adopt(result, revision, 5); eq([run.current().status, run.current().finishedAt, isOutdated(run.current(), revision), isOutdated(run.current(), 'x')], ['done', 5, false, true]);

// Units: the factors come from the service. Without them everything is in SI and the unit says so.
const factors = readFactors({ resultados: [['degC', 1, 273.15], ['bar', 1e5, 0], ['kg/h', 1 / 3600, 0], ['kmol/h', 1 / 3.6, 0], ['kW', 1000, 0], ['L', 1e-3, 0]].map(([unidad, factor, desplazamiento]) => ({ unidad, valida: true, factor, desplazamiento })) });
const units = displayUnits('plant', factors, () => {}), si = displayUnits('si', new Map(), () => {}), none = displayUnits('plant', new Map(), () => {}), part = displayUnits('plant', new Map([['degC', { factor: 1, offset: 273.15 }]]), () => {});
const near = (a, b) => ok(Math.abs(a - b) < 1e-9 * Math.max(1, Math.abs(b)), `${a} and ${b}`); near(units.show('temperature', 373.15), 100); near(units.show('pressure', 101325), 1.01325); near(units.show('massFlow', 0.5), 1800); near(units.show('heat', 5000), 5); near(units.show('volume', 0.02), 20); near(units.show('fraction', 0.3), 0.3);
eq([units.unit('temperature'), units.unit('volume'), si.unit('volume'), units.unit('fraction')], ['°C', 'L', 'm³', '']); for (const u of [none, part]) eq([u.waiting, u.unit('temperature'), u.show('temperature', 300)], [true, 'K', 300]); eq(si.waiting, false);
eq(readFactors({ resultados: [{ unidad: 'x', valida: false }, { unidad: 'z', valida: true, factor: 0, desplazamiento: 0 }] }).size, 0); eq(readFactors(null).size, 0);

// Studies: only data with a value, of what the Engine calculates; every point is one calculation.
eq(variables(plant).map((v) => v.id), ['material:raw:amount', 'material:raw:temperature', 'block:eq:duty'], 'neither an empty datum nor an equipment without its unit');
const more = withValue(plant, 'block:eq:duty', '9'); eq(more.blocks[2].conditions.duty, q('9', 'kW')); eq(plant.blocks[2].conditions.duty.text, '5'); readPlant(more); eq(withValue(plant, 'material:raw:amount', '7').materials[0].amount, q('7', 'kg/h'));
eq(studyRevision(more, 'block:eq:duty'), studyRevision(plant, 'block:eq:duty'), 'the varied datum does not outdate it'); ok(studyRevision(withValue(plant, 'material:raw:amount', '7'), 'block:eq:duty') !== studyRevision(plant, 'block:eq:duty'));
eq(spaced(0.1, 0.4, 4), ['0.1', '0.2', '0.3', '0.4']); eq(spaced(20, -10, 3), ['20', '5', '-10']); eq(rangeProblem('1', '2', 5, 'pressure'), null); eq(rangeProblem('-1', '2', 5, 'power'), null);
for (const [a, b, n, quantity] of [['', '2', 5, 'power'], ['1', '1', 5, 'power'], ['x', '2', 5, 'power'], ['-1', '2', 5, 'pressure'], ['1', '2', 1, 'power'], ['1', '2', MOST + 1, 'power'], ['1', '2', 2.5, 'power'], ['1', 'Infinity', 5, 'power']]) ok(rangeProblem(a, b, n, quantity), `${a} ${b} ${n}`);
const list = outputs(plant, result); eq(new Set(list.map((o) => o.id)).size, list.length); ok(list.every((o) => readOutput(result, o.id) !== undefined)); eq([readOutput(result, 'stream:s2:temperature'), readOutput(result, 'equipment:eq:heat'), readOutput(result, 'share:s1:sub1'), readOutput(result, 'stream:gone:massFlow')], [null, 5000, 1, null]); ok(list.some((o) => o.place === 'Stream 2, Product, "pure"'));
const variable = variables(plant)[2], describe = (e) => ({ message: e.message, code: e.code ?? null, findings: e.findings ?? [] }), study = async (calculate, signal = new AbortController().signal, texts = ['1', '2', '3']) => { const seen = []; await runStudy(plant, variable, texts, calculate, describe, signal, (s) => seen.push(s)); return seen; };
let asked = []; let seen = await study(async (p) => { asked.push(p.blocks[2].conditions.duty.text); if (asked.length === 2) throw Object.assign(new Error('Not complete.'), { findings: [{ severity: 'note', message: 'n' }, { severity: 'wrong', message: 'Too hot.' }] }); return result; });
eq(asked, ['1', '2', '3']); eq([seen.at(-1).status, seen.at(-1).points.map((p) => p.problem)], ['done', [null, 'Too hot.', null]], 'a refused point keeps its reason and the study goes on'); eq(seen.map((s) => s.points.length), [0, 1, 2, 3, 3]);
seen = await study(async () => { throw Object.assign(new Error('Down.'), { code: 'offline' }); }); eq([seen.at(-1).status, seen.at(-1).problem, seen.at(-1).points.length], ['stopped', 'Down.', 0]);
const stop = new AbortController(); asked = []; seen = await study(async () => { asked.push(1); if (asked.length === 2) stop.abort(); return result; }, stop.signal); eq([seen.at(-1).status, seen.at(-1).points.length, asked.length], ['stopped', 1, 2], 'nothing is calculated after it stops');

// A spreadsheet gets every digit, no unknown value as zero, and no name that it would run as a formula.
eq([cell('=1+1'), cell('a,b'), cell('say "x"'), cell(null), cell(0), cell(-3.5)], ["'=1+1", '"a,b"', '"say ""x"""', '', '0', '-3.5']); const csv = resultCsv(plant, result, units).split('\r\n');
eq(csv[2], "Stream,From,To,Mass flow (kg/h),Molar flow (kmol/h),Temperature (°C),Pressure (bar),Phase,Vapour fraction,\"=Ethanol, mass fraction\",\"=Ethanol, mole fraction\"".replaceAll('"=', "\"'=")); eq(csv[4].split(',').length, csv[2].split(',').length - 1, 'the comma of the product is inside its quotes'); ok(csv[4].startsWith('2,EQ,"Product, ""pure""",1800,36,,2,liquid,0,1,1'));

// The diagram of the Engine: pieces that it did not join stay apart, and Spanish notices get English words.
const sample = (name) => JSON.parse(fs.readFileSync(`../docs/ejemplos/motor-diagramas/motor-diagramas-${name}-respuesta.json`, 'utf8')), ethanol = readMixture(sample('txy-etanol-agua-nrtl'), 'Txy');
eq([ethanol.complete, ethanol.azeotropes.length, ethanol.rows.includes(null), ethanol.twoLiquids], [true, 1, false, null]); eq([ethanol.rows[0].x, ethanol.rows.at(-1).x], [0, 1]); ok(ethanol.rows.every((r) => r.y >= 0 && r.y <= 1 && r.level > 300 && r.level < 400));
const butanol = readMixture(sample('txy-agua-butanol-competencia-ll'), 'Txy'); ok(butanol.rows.includes(null), 'a hole is not joined'); eq(butanol.notes, ['Part of the diagram is outside the range of the property method and is not drawn.', 'In part of the range two liquids form before the mixture boils.']); ok(readMixture(sample('pxy-benceno-tolueno-ideal'), 'Pxy').rows.every((r) => r.level > 100 && r.level < 5e5));
assert.throws(() => readMixture(sample('rechazo-par-sin-parametros'), 'Txy'), /no data for this pair/); assert.throws(() => readMixture(sample('rechazo-presion-fuera-de-dominio'), 'Txy'), /outside the range/); checks += 2;
eq(mixtureRequest({ model: { id: 'm', version: '1' }, axis: '1', other: '2', cut: 'Pxy', value: 60, unit: 'degC' }).corte, { tipo: 'Pxy', T: { valor: 60, unidad: 'degC' } });
console.log(`plant results: ${checks} checks of kept results, units, studies, table and mixture diagrams`);
