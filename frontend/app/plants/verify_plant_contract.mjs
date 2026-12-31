// The plant document: strict reader, edits, cascades, inherited boundaries, checks and the map to rage.flowsheet.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { load } from '../../modules/load-module.mjs';
const { readPlant, PlantError } = load('app/plants/document/contract');
const E = load('app/plants/document/edit'), K = load('app/plants/document/kinds'), { plantChecks, unitsOf } = load('app/plants/document/checks'), { equipmentFlowsheet } = load('app/plants/document/flowsheet');
const { PROCESS_SYMBOLS } = load('modules/process-symbols');
let checks = 0; const ok = (value, text) => { assert.ok(value, text); checks++; }, eq = (a, b, text) => { assert.deepEqual(a, b, text); checks++; };
const rejected = (f, code, text = code) => { let e; try { f(); } catch (x) { e = x; } assert.ok(e instanceof PlantError, `${text}: expected a PlantError, got ${e}`); assert.equal(e.code, code, `${text}: ${e.message}`); assert.ok(e.path && e.reason); checks++; };

// Vocabularies: every reference exists and every port touches its symbol.
for (const [id, o] of Object.entries(K.OPERATIONS)) { ok(o.equipment.length && o.equipment.every((x) => K.EQUIPMENT[x]), id); ok(o.purposes.every((x) => K.PURPOSES[x]), id); }
for (const [id, e] of Object.entries(K.EQUIPMENT)) {
  ok(PROCESS_SYMBOLS[e.symbol], id); ok(e.ports.every((p) => PROCESS_SYMBOLS[e.symbol].anchors[p.anchor]), `${id}: a port has no anchor`);
  eq(new Set(e.ports.map((p) => p.anchor)).size, e.ports.length, `${id}: two ports share an anchor`); eq(new Set(e.ports.map((p) => p.id)).size, e.ports.length, id);
  ok(e.ports.some((p) => p.kind === 'material' && p.direction === 'in') && e.ports.some((p) => p.kind === 'material' && p.direction === 'out'), id);
}
for (const id of Object.keys(K.PURPOSES)) ok(PROCESS_SYMBOLS[id], id);
for (const o of [...Object.values(K.OPERATIONS), ...Object.values(K.EQUIPMENT)]) ok(o.conditions.every((c) => K.CONDITIONS[c] && K.QUANTITIES[K.CONDITIONS[c].quantity]), o.label);

// A plant built with the same edits as the screen: raw -> S1 [ O1 {tank -> pump}, O2 {reactor} ] -> S2 -> product, with a recycle.
let p = E.emptyPlant('plant-1', ' Test '); eq(p.name, 'Test'); const id = {};
const block = (name, parent, kind) => { const r = E.addBlock(p, parent, kind, [0, 0]); p = r.plant; id[name] = r.id; };
const material = (name, role) => { const r = E.addMaterial(p, role, [0, 0]); p = r.plant; id[name] = r.id; };
const join = (name, parent, from, to) => { const r = E.connect(p, parent, from, to); p = r.plant; id[name] = r.id; };
p = E.addSubstance(p, 'Water', '7732-18-5'); p = E.addSubstance(p, 'Starch', null); const [water, starch] = p.substances.map((s) => s.id);
material('raw', 'raw_material'); material('out', 'product'); block('S1', null, 'reaction'); block('S2', null, 'separation');
eq(E.findBlock(p, id.S1).basis, { type: 'assumed', declarations: [] });
join('a', null, { material: id.raw }, { block: id.S1 }); join('b', null, { block: id.S1 }, { block: id.S2 }); join('c', null, { block: id.S2 }, { material: id.out }); join('back', null, { block: id.S2 }, { block: id.S1 });
block('O1', id.S1, 'storage'); block('O2', id.S1, 'chemical_reaction'); eq(E.findBlock(p, id.S1).basis, { type: 'calculated' }, 'contents make an undeclared stage calculated');
join('a1', id.S1, { boundary: id.a }, { block: id.O1 }); join('m', id.S1, { block: id.O1 }, { block: id.O2 }); join('b1', id.S1, { block: id.O2 }, { boundary: id.b }); join('back1', id.S1, { boundary: id.back }, { block: id.O2 });
block('T', id.O1, 'tank'); block('P', id.O1, 'pump'); block('KT', id.O1, 'turbine'); block('M', id.O2, 'mixer'); block('R', id.O2, 'stirred_reactor');
eq([E.findBlock(p, id.P).name, E.findBlock(p, id.R).name], ['P-101', 'R-101']); eq(E.findBlock(p, id.T).basis, { type: 'calculated' });
join('a2', id.O1, { boundary: id.a1 }, { block: id.T, port: 'inlet' }); join('tp', id.O1, { block: id.T, port: 'outlet' }, { block: id.P, port: 'inlet' }); join('m1', id.O1, { block: id.P, port: 'outlet' }, { boundary: id.m }); join('shaft', id.O1, { block: id.KT, port: 'work' }, { block: id.P, port: 'work' });
join('m2', id.O2, { boundary: id.m }, { block: id.M, port: 'inlet1' }); join('back2', id.O2, { boundary: id.back1 }, { block: id.M, port: 'inlet2' }); join('mr', id.O2, { block: id.M, port: 'outlet' }, { block: id.R, port: 'inlet' }); join('b2', id.O2, { block: id.R, port: 'outlet' }, { boundary: id.b1 });
block('D', id.S2, 'flash'); block('F', id.D, 'flash_drum');
join('b3', id.S2, { boundary: id.b }, { block: id.D }); join('c1', id.S2, { block: id.D }, { boundary: id.c }); join('back3', id.S2, { block: id.D }, { boundary: id.back });
join('b4', id.D, { boundary: id.b3 }, { block: id.F, port: 'feed' }); join('c2', id.D, { block: id.F, port: 'vapour' }, { boundary: id.c1 }); join('back4', id.D, { block: id.F, port: 'liquid' }, { boundary: id.back3 });
const built = p; eq(readPlant(JSON.parse(JSON.stringify(built))), built, 'round trip');
const row = (plant, sid) => plant.streams.find((s) => s.id === sid);
eq(E.streamName(p, row(p, id.b4)), row(p, id.b).name, 'a continued stream keeps its name'); eq(row(E.renameStream(p, id.b4, 'Mash'), id.b).name, 'Mash');
eq(E.pathTo(p, id.R).map((b) => b.id), [id.S1, id.O2, id.R]);

// Equipment level -> rage.flowsheet instances, connections, exposures and recycles.
const flow = equipmentFlowsheet(p), end = (instance, port) => ({ instance, port });
eq(flow.unresolved, []); eq(flow.instances.map((x) => x.id).sort(), [id.T, id.P, id.KT, id.M, id.R, id.F].sort());
eq(flow.connections.find((c) => c.id === id.m), { id: id.m, from: end(id.P, 'outlet'), to: end(id.M, 'inlet1'), kind: 'material' }, 'one connection across operations');
eq(flow.connections.find((c) => c.id === id.b), { id: id.b, from: end(id.R, 'outlet'), to: end(id.F, 'feed'), kind: 'material' }, 'one connection across stages');
eq(flow.connections.find((c) => c.id === id.shaft).kind, 'work'); eq(flow.exposures.map((x) => [x.instance, x.port, x.material]), [[id.T, 'inlet', id.raw], [id.F, 'vapour', id.out]]);
eq(flow.recycles.length, 1); eq(flow.connections.length, 6);
{ // Without the declared recycles the rest has no cycle, which is what the Engine's reader demands.
  const left = flow.connections.filter((c) => c.kind === 'material' && !flow.recycles.includes(c.id)); let nodes = flow.instances.map((x) => x.id), size;
  do { size = nodes.length; nodes = nodes.filter((n) => left.some((c) => c.to.instance === n && nodes.includes(c.from.instance))); } while (nodes.length < size); eq(nodes, []);
}
const engine = fs.readFileSync('motores/modelo/flowsheet.ts', 'utf8'); ok(engine.includes(`const MAX_INSTANCES=${load('app/plants/document/flowsheet').FLOWSHEET_INSTANCES};`)); ok(engine.includes('const IDENTITY=/^[A-Za-z][A-Za-z0-9_-]{0,63}$/;'), 'same identity grammar');
eq(equipmentFlowsheet(E.remove(p, [id.b1])).unresolved, [id.b], 'a stream cut inside a stage is unresolved');

// Rules of connection, each with its reason.
const bad = (parent, from, to, code) => rejected(() => E.connect(built, parent, from, to), code, JSON.stringify([from, to]));
bad(null, { material: id.raw }, { block: id.S2 }, 'plant_connection_reused'); bad(null, { material: id.out }, { block: id.S2 }, 'plant_direction'); bad(null, { block: id.S1 }, { material: id.raw }, 'plant_direction');
bad(null, { block: id.S1 }, { block: id.S1 }, 'plant_self_connection'); bad(null, { block: id.S1 }, { block: id.O2 }, 'plant_unknown_block'); bad(id.S1, { boundary: id.a }, { block: id.O2 }, 'plant_connection_reused');
bad(id.S1, { boundary: id.c }, { block: id.O2 }, 'plant_unknown_boundary'); bad(id.S1, { boundary: id.b }, { block: id.O2 }, 'plant_unknown_boundary'); bad(id.S1, { material: id.raw }, { block: id.O2 }, 'plant_unknown_material');
bad(id.O1, { block: id.P, port: 'inlet' }, { block: id.KT, port: 'inlet' }, 'plant_direction'); bad(id.O1, { block: id.KT, port: 'outlet' }, { block: id.P, port: 'inlet' }, 'plant_connection_reused'); bad(id.O1, { block: id.KT, port: 'nozzle' }, { block: id.T, port: 'inlet' }, 'plant_unknown_port');
bad(id.O2, { block: id.R, port: 'outlet' }, { block: id.M, port: 'inlet3' }, 'plant_connection_reused'); bad(id.R, { block: id.R }, { block: id.M }, 'plant_level');
{ const free = E.remove(built, [id.shaft, id.tp]); rejected(() => E.connect(free, id.O1, { block: id.KT, port: 'work' }, { block: id.P, port: 'inlet' }), 'plant_port_kind'); }
{ const free = E.remove(built, [id.a1, id.b1]); rejected(() => E.connect(free, id.S1, { boundary: id.a }, { boundary: id.b }), 'plant_no_block'); }

// Deleting cascades through the levels and leaves a valid document.
let q = E.remove(built, [id.b]); ok(!q.streams.some((s) => [id.b, id.b1, id.b2, id.b3, id.b4].includes(s.id)), 'the inner parts of a stream go with it'); eq(q.streams.length, built.streams.length - 5);
q = E.remove(built, [id.S1]); eq(q.blocks.map((b) => b.id).sort(), [id.S2, id.D, id.F].sort()); eq(q.streams.map((s) => s.id).sort(), [id.c, id.c1, id.c2].sort());
q = E.remove(E.move(built, { [`${id.a}@${id.S1}`]: [5, 6] }), [id.raw]); ok(!Object.keys(q.layout).some((k) => k.includes(id.raw) || k.includes('@')));
eq(E.remove(built, []), built);
const declared = E.updateBlock(built, id.S2, { basis: { type: 'assumed', declarations: [{ id: 'd1', kind: 'recovery', substance: water, stream: id.c, value: { text: '0.9', unit: '1' }, source: 'Test' }, { id: 'd2', kind: 'yield', product: water, reference: starch, basis: 'mass', value: null, source: '' }] } });
eq(E.findBlock(E.remove(declared, [id.c]), id.S2).basis.declarations[0].stream, null); eq(E.findBlock(E.removeSubstance(declared, starch), id.S2).basis.declarations[1].reference, null);
rejected(() => E.updateBlock(declared, id.S2, { basis: { type: 'assumed', declarations: [{ id: 'd1', kind: 'recovery', substance: water, stream: id.a, value: null, source: '' }] } }), 'plant_unknown_stream');

// Raw material: state, condition and piece size.
const full = E.updateMaterial(built, id.raw, { state: 'solid', temperature: { text: '-5', unit: 'degC' }, pressure: { text: '1', unit: 'bar' }, amount: { text: '100', unit: 'kg/h' }, pieceSize: { text: '30', unit: 'mm' }, composition: { basis: 'mass', fractions: { [water]: { text: '0.8', unit: '1' }, [starch]: { text: '0.2', unit: '1' } } } });
rejected(() => E.updateMaterial(full, id.raw, { state: 'liquid' }), 'plant_piece_size'); rejected(() => E.updateMaterial(full, id.raw, { pressure: { text: '-1', unit: 'bar' } }), 'plant_negative');
for (const text of ['', 'ten', '1,5', 'NaN', 'Infinity', '1e999', ' 1']) rejected(() => E.updateMaterial(full, id.raw, { amount: { text, unit: 'kg/h' } }), 'plant_invalid_number', text);
rejected(() => E.updateMaterial(full, id.raw, { amount: { text: '1', unit: '' } }), 'plant_invalid_text', 'a number without unit'); eq(Object.keys(E.removeSubstance(full, starch).materials[0].composition.fractions), [water]);
eq(unitsOf(full), ['1', 'bar', 'degC', 'kg/h', 'mm']);

// Strictness of the file.
const file = (change, code, text) => { const x = structuredClone(declared); change(x); rejected(() => readPlant(x), code, text); };
file((x) => { x.version = 2; }, 'plant_version'); file((x) => { x.format = 'rage.flowsheet'; }, 'plant_version'); file((x) => { x.extra = 1; }, 'plant_invalid'); file((x) => { delete x.streams; }, 'plant_invalid'); file((x) => { x.name = ' '; }, 'plant_invalid_text');
file((x) => { x.blocks[0].colour = 'red'; }, 'plant_invalid'); file((x) => { x.blocks.reverse(); }, 'plant_unknown_parent'); file((x) => { x.blocks[1].id = x.blocks[0].id; }, 'plant_duplicate_identity'); file((x) => { x.blocks[0].kind = 'pump'; }, 'plant_unknown_kind'); file((x) => { x.blocks[2].parent = null; }, 'plant_level');
file((x) => { x.blocks.find((b) => b.id === id.P).conditions.area = { text: '1', unit: 'm2' }; }, 'plant_unknown_condition'); file((x) => { x.blocks[0].template = { id: 'a', version: '1', fingerprint: 'f' }; }, 'plant_template');
file((x) => { x.streams.reverse(); }, 'plant_unknown_boundary'); file((x) => { row(x, id.a1).name = 'own'; }, 'plant_stream_name'); file((x) => { row(x, id.a).name = null; }, 'plant_stream_name'); file((x) => { row(x, id.tp).from = { block: id.T }; }, 'plant_invalid'); file((x) => { row(x, id.a).from = { material: id.raw, block: id.S2 }; }, 'plant_invalid');
file((x) => { x.layout.ghost = [0, 0]; }, 'plant_layout'); file((x) => { x.layout[id.S1] = [0, null]; }, 'plant_layout'); file((x) => { x.substances[0].cas = 'water'; }, 'plant_invalid_cas'); file((x) => { x.substances[1].cas = x.substances[0].cas; }, 'plant_duplicate_substance'); file((x) => { x.blocks[0].basis = { type: 'calculated', notes: [] }; }, 'plant_invalid'); file((x) => { x.blocks[0].basis = { type: 'calculated', declarations: [{ id: 'd1' }] }; }, 'plant_unknown_kind');
for (const value of [null, [], 'x', 1, {}]) rejected(() => readPlant(value), 'plant_invalid');
file((x) => { x.blocks = Array.from({ length: 501 }, () => x.blocks[0]); }, 'plant_too_large');

// What is missing.
const none = { units: new Map(), packages: null }, says = (plant, evidence = none) => plantChecks(plant, evidence).map((f) => `${f.severity}|${f.subject}|${f.message}`), has = (rows, part) => ok(rows.some((r) => r.includes(part)), `${part}\n${rows.join('\n')}`), hasNot = (rows, part) => ok(!rows.some((r) => r.includes(part)), `${part}\n${rows.join('\n')}`);
const blank = says(E.emptyPlant('p', 'P')); for (const part of ['Choose the substances', 'Choose how the properties', 'Add the raw material', 'Add the product', 'Add the first stage or the first equipment']) has(blank, part); eq(blank.length, 5);
has(says(built), 'Say whether it is solid'); has(says(built), 'temperature, pressure and amount'); has(says(built), 'Give its composition'); hasNot(says(full), 'Raw material|');
has(says(E.updateMaterial(full, id.raw, { composition: { basis: 'mass', fractions: { [water]: { text: '0.8', unit: '1' } } } })), 'adds up to 0.8, not 1'); has(says(E.updateMaterial(full, id.raw, { pieceSize: null })), 'piece size');
eq(says(built).filter((x) => x.startsWith('unavailable|')).length, 0, 'only the Engine says which equipment it can calculate'); has(says(built), 'KT-101|Not connected: inlet, outlet.'); hasNot(says(built), 'P-101|Not connected');
has(says(E.remove(built, [id.a1])), `Stream ${row(built, id.a).name} enters it but goes to no operation`); has(says(E.remove(built, [id.b2])), `Stream ${row(built, id.b).name} leaves it but comes from no equipment`);
has(says(declared), 'Complete the declared yield'); has(says(declared), 'Write the source of the declared yield'); hasNot(says(declared), 'declared recovery');
has(says(E.addBlock(built, null, 'finishing', [0, 0]).plant), 'It is assumed: declare'); has(says(full, { ...none, units: new Map([['bar', { valid: true, magnitudes: ['masa'] }]]) }), 'wrong|Raw material|"bar" is not a unit for its pressure'); has(says(full, { ...none, units: new Map([['mm', { valid: false, magnitudes: [] }]]) }), '"mm" is not a unit');
const withPackage = E.setPackage(built, { id: 'x', version: '1' }); has(says(withPackage, { ...none, packages: [{ id: 'x', version: '1', admitted: [] }] }), 'wrong|Water|The chosen property package does not admit'); has(says(withPackage, { ...none, packages: [] }), 'does not publish x version 1'); hasNot(says(withPackage), 'wrong|');
for (const f of plantChecks(declared, none)) if (f.select) ok(p.blocks.some((b) => b.id === f.select) || p.materials.some((m) => m.id === f.select) || p.streams.some((s) => s.id === f.select));
eq(JSON.stringify(built), JSON.stringify(p), 'edits never change their input');

// Assumed -> calculated -> assumed keeps every declaration with its source, and a kept one never dangles.
{ const kept = E.setBehaviour(declared, id.S2, 'calculated'), rows = E.findBlock(declared, id.S2).basis.declarations;
  eq(E.findBlock(kept, id.S2).basis, { type: 'calculated', declarations: rows }); eq(readPlant(JSON.parse(JSON.stringify(kept))), kept, 'kept declarations survive saving'); eq(E.setBehaviour(kept, id.S2, 'assumed'), declared); hasNot(says(kept), 'the declared');
  eq(E.findBlock(E.remove(kept, [id.c]), id.S2).basis.declarations[0].stream, null); eq(E.findBlock(E.removeSubstance(kept, starch), id.S2).basis.declarations[1].reference, null); ok(!['d1', 'd2'].includes(E.freeIdentity(kept, 'd')));
  eq(E.findBlock(E.setBehaviour(E.addBlock(built, null, 'finishing', [0, 0]).plant, id.S1, 'calculated'), id.S1).basis, { type: 'calculated' }, 'nothing declared, nothing kept'); }

// Identities that every JavaScript object inherits are ordinary identities.
{ const { plantDiagram, nextPosition, nextMaterialPosition } = load('app/plants/plantDiagram'), names = ['constructor', 'toString', 'valueOf', 'hasOwnProperty'];
  const odd = E.emptyPlant('isPrototypeOf', 'Odd'); odd.substances = [{ id: names[0], name: 'Water', cas: null }]; odd.materials = [{ ...built.materials[0], id: names[1], composition: { basis: 'mass', fractions: {} } }];
  odd.blocks = [{ id: names[2], level: 'stage', parent: null, kind: 'reaction', name: 'S', basis: { type: 'assumed', declarations: [] }, conditions: {}, template: null }]; odd.streams = [{ id: names[3], parent: null, name: '1', from: { material: names[1] }, to: { block: names[2] } }];
  const plant = readPlant(odd), numbers = (xy) => ok(Array.isArray(xy) && xy.length === 2 && xy.every(Number.isFinite), JSON.stringify(xy));
  for (const level of [null, names[2]]) { const { nodes } = plantDiagram(plant, level, plantChecks(plant, none)); ok(nodes.length); nodes.forEach((n) => numbers(n.position)); }
  numbers(nextPosition(plant, null)); numbers(nextMaterialPosition(plant, 'raw_material')); numbers(nextMaterialPosition(plant, 'product'));
  const { at } = load('app/plants/document/contract'); for (const n of names) eq(at({}, n), undefined); eq(at({ constructor: 1 }, 'constructor'), 1); }

// Fractions whose units cannot be added as typed: the list says that the sum was not checked.
{ const mix = (a, b) => says(E.updateMaterial(full, id.raw, { composition: { basis: 'mass', fractions: { [water]: a, [starch]: b } } }));
  const mixed = mix({ text: '0.9', unit: '1' }, { text: '90', unit: 'percent' }); has(mixed, 'unchecked|Raw material|The sum of its fractions was not checked, because they are written in "1" and "percent"'); hasNot(mixed, 'adds up');
  has(mix({ text: '1', unit: 'g/kg' }, { text: '2', unit: 'g/kg' }), 'unchecked|'); hasNot(says(full), 'unchecked|'); }
// A new element follows the selected one when there is one way to do it; the order and the columns follow the streams.
{ const { flowRanks, blocksInOrder } = load('app/plants/document/flow'), { materialSteps } = load('app/plants/document/materials'), { tidy } = load('app/plants/plantDiagram');
  let p = E.addSubstance(E.addSubstance(E.emptyPlant('flow', 'Flow'), 'Water', '7732-18-5'), 'Starch', null); const put = (level, previous, make) => { const made = make(p); p = E.follow(made.plant, level, previous, made.id); return made.id; }, stage = (kind, previous) => put(null, previous, (x) => E.addBlock(x, null, kind, [0, 0]));
  const raw = put(null, null, (x) => E.addMaterial(x, 'raw_material', [0, 0])), a = stage('preparation', raw), b = stage('reaction', a), out = put(null, b, (x) => E.addMaterial(x, 'product', [0, 0])), side = stage('separation', a), alone = stage('finishing', null);
  eq(p.streams.map((s) => [Object.values(s.from)[0], Object.values(s.to)[0]]), [[raw, a], [a, b], [b, out]], 'a chain, no branch made alone, nothing joined without a selection'); eq(blocksInOrder(p, null).map((x) => x.id), [a, side, alone, b]);
  const first = put(a, null, (x) => E.addBlock(x, a, 'washing', [0, 0])); eq(p.streams.at(-1).from, { boundary: 's1' }, 'the first operation takes the only stream that enters'); eq(p.streams.at(-1).to, { block: first });
  const pump = put(first, null, (x) => E.addBlock(x, first, 'pump', [0, 0])); eq(p.streams.at(-1).to, { block: pump, port: 'inlet' }); const count = p.streams.length; const exchanger = put(first, pump, (x) => E.addBlock(x, first, 'heat_exchanger', [0, 0])); eq(p.streams.length, count, 'two possible inlets: the person chooses'); ok(exchanger);
  eq([...flowRanks(['x', 'y', 'z'], [['x', 'y'], ['y', 'z'], ['z', 'y'], ['x', 'z']])], [['x', 0], ['y', 1], ['z', 2]], 'a loop does not block the order'); eq([...flowRanks(['constructor'], [])], [['constructor', 0]]);
  const at2 = tidy(p, null); ok(at2[raw][0] < at2[a][0] && at2[a][0] < at2[b][0] && at2[b][0] < at2[out][0]); eq(E.move(p, at2).layout[a], at2[a]); E.move(p, tidy(p, a)); E.move(p, tidy(p, first));
  // The places of the table. Their values come from Python (engine/verify_plant_engine.mjs).
  eq(materialSteps(p, null).map((s) => [s.id, s.kind]), [[raw, 'enters'], [a, 'after'], [side, 'after'], [alone, 'after'], [out, 'leaves']], 'a block whose only stream goes to a product is shown as that product');
  eq(materialSteps(p, a).map((s) => [s.title, s.material, s.stream]), [['Raw material', raw, 's1'], ['Washing', null, null]], 'the same material inside the stage'); }
// One list for the document and the Engine: nothing twice, limits are not mistakes, and stale answers name nothing that is gone.
{ const { allFindings } = load('app/plants/findings'), raw = E.addMaterial(E.emptyPlant('f', 'F'), 'raw_material', [0, 0]), p = raw.plant, own = plantChecks(p, none);
  const f = (code, severity, message, at = {}) => ({ severity, code, subject: 'X', block: null, material: raw.id, stream: null, field: code, message, ...at }), added = (...rows) => allFindings(p, own, rows).slice(own.length).map((x) => [x.severity, x.phase, x.select, x.message]);
  eq(added(f('state', 'missing', 'Say whether'), f('temperature', 'missing', 'Give its temperature.'), f('composition', 'missing', 'Give its composition.'), f('not_connected', 'missing', 'Connect it to the plant.', { field: 'connections' })), [], 'said once');
  eq(added(f('state', 'wrong', 'It is a solid.'), f('boiling', 'wrong', 'It boils.')), [['unavailable', 'materials', raw.id, 'It is a solid.'], ['wrong', 'materials', raw.id, 'It boils.']]);
  eq(added(f('unit_values', 'note', 'Values'), f('condition', 'missing', 'Give its heat duty.', { material: null, block: 'gone' })), [], 'notes and removed elements'); eq(added(f('substances', 'missing', 'Choose', { material: null, subject: 'Substances' }), f('raw_material', 'missing', 'Add', { material: null, subject: 'Raw material' })).length, 1); }
// The refusals of the Engine about vapour, size and temperature range keep their own words, at their own element.
{ const { allFindings } = load('app/plants/findings'), raw = E.addMaterial(E.emptyPlant('v', 'V'), 'raw_material', [0, 0]), added = E.addBlock(raw.plant, null, 'separation', [0, 0]), p = E.connect(added.plant, null, { material: raw.id }, { block: added.id }).plant, own = plantChecks(p, none), stream = p.streams[0].id, block = added.id;
  const f = (code, severity, message, at) => ({ severity, code, subject: 'X', block: null, material: null, stream: null, field: null, message, ...at });
  eq(allFindings(p, own, [f('vapour_connection', 'unavailable', 'It carries vapour.', { stream }), f('too_many_units', 'unavailable', 'It has 65 pieces.', { field: 'blocks' }), f('outside_package_range', 'wrong', 'It leaves the range.', { block, field: 'conditions.duty' })])
    .slice(own.length).map((x) => [x.severity, x.phase, x.select, x.message]), [['unavailable', 'plant', stream, 'It carries vapour.'], ['unavailable', 'plant', null, 'It has 65 pieces.'], ['wrong', 'plant', block, 'It leaves the range.']]); }
// Repairs of the review of the redesign: a product after a raw material, one of two outlets, sums, and colours.
{ const { compositionProblem } = load('app/plants/document/checks'), { toneOf } = load('app/plants/matter');
  const raw = E.addMaterial(E.emptyPlant('r', 'R'), 'raw_material', [0, 0]), both = E.addMaterial(raw.plant, 'product', [300, 0]); eq(E.follow(both.plant, null, raw.id, both.id).streams, [], 'both are added and nothing is joined'); eq(E.follow(both.plant, null, raw.id, both.id).materials.length, 2);
  const stage = E.addBlock(E.emptyPlant('t', 'T'), null, 'separation', [0, 0]), op = E.addBlock(stage.plant, stage.id, 'mixing', [0, 0]), split = E.addBlock(op.plant, op.id, 'splitter', [0, 0]), outs = E.endpoints(split.plant, op.id, 'from').filter((o) => o.endpoint.block === split.id).map((o) => o.endpoint); ok(outs.length > 1, 'the splitter has several outlets');
  let p = split.plant; for (const from of outs.slice(1)) { const valve = E.addBlock(p, op.id, 'valve', [0, 0]); p = E.connect(valve.plant, op.id, from, { block: valve.id, port: 'inlet' }).plant; }
  const next = E.addBlock(p, op.id, 'pump', [0, 0]), count = next.plant.streams.length; eq(E.follow(next.plant, op.id, split.id, next.id).streams.length, count, 'the last free outlet of several is not taken by itself');
  const q = (text, unit = '1') => ({ text, unit }), of = (...rows) => compositionProblem({ fractions: Object.fromEntries(rows.map((x, i) => [`sub${i + 1}`, x])) }); eq(of(q('0.9'), q('0.1')), null); eq(of(q('90', 'percent'), q('10', 'percent')), null); eq(of(q('0.9'), q('0.6')).short, 'Adds up to 1.5, not 1'); eq(of(q('0.79')).severity, 'wrong'); eq(of(q('0.9'), q('60', 'percent')).severity, 'unchecked'); eq(of().severity, 'missing');
  const subs = Array.from({ length: 20 }, (_, i) => ({ id: `sub${i + 1}`, name: `S${i + 1}`, cas: null })), looks = subs.map((s) => JSON.stringify(toneOf(subs, s.id))); eq(new Set(looks.slice(0, 16)).size, 16, 'sixteen different looks'); ok(looks.slice(16).every((x) => !looks.slice(0, 16).includes(x)), 'the seventeenth never looks like the first'); eq(toneOf(subs.slice(4), 'sub9'), toneOf(subs, 'sub9'), 'removing another substance keeps the colour'); }
// The Engine judges a composition; the sum made by the document is only for the time before its answer.
{ const { allFindings } = load('app/plants/findings'), raw = E.addMaterial(E.emptyPlant('g', 'G'), 'raw_material', [0, 0]), local = (message, severity) => ({ id: 'l', severity, phase: 'materials', level: null, select: raw.id, subject: 'Raw material', message });
  const wrong = { severity: 'wrong', code: 'composition', subject: 'Raw material', block: null, material: raw.id, stream: null, field: 'composition', message: 'Its fractions do not add up.' };
  const unchecked = local('The sum of its composition is not checked, because it mixes units.', 'unchecked'), sum = local('Its composition adds up to 110%, not 100%.', 'wrong'), says = (own, answered) => allFindings(raw.plant, own, [wrong], answered).map((x) => x.message);
  eq(says([unchecked], true), [wrong.message], 'the refusal of the Engine is shown'); eq(says([sum], true), [wrong.message]); eq(says([], true), [wrong.message], 'a negative fraction that adds to one'); eq(says([sum], false), [sum.message], 'the local sum before the answer');
  eq(allFindings(raw.plant, [], [{ ...wrong, code: 'not_connected', message: 'Connect it.' }], true).length, 1, 'a refusal is never without a reason'); }
// Mixer, splitter, and heat duty or outlet temperature.
{ const { plantChecks } = load('app/plants/document/checks'), stage = E.addBlock(E.emptyPlant('t', 'T'), null, 'separation', [0, 0]), op = E.addBlock(stage.plant, stage.id, 'mixing', [0, 0]), m = E.addBlock(op.plant, op.id, 'mixer', [0, 0]), x = E.addBlock(m.plant, op.id, 'splitter', [0, 0]);
  const asks = (p) => plantChecks(p, { units: new Map(), packages: null }).find((f) => f.select === m.id && f.message.startsWith('Not connected'))?.message ?? '', ports = (p, id) => E.offeredPorts(p, E.findBlock(p, id)).map((r) => r.id), join = (p, from, to) => { const r = E.connect(p, op.id, { block: x.id, port: from }, { block: m.id, port: to }); assert.ok(r.plant, JSON.stringify(r)); return r.plant; };
  ok(asks(x.plant).includes('two inlets')); eq(ports(x.plant, x.id), ['inlet', 'outlet1', 'outlet2'], 'the closed outlet is not offered'); ok(!E.endpoints(x.plant, op.id, 'from').some((r) => r.endpoint.port === 'outlet3'));
  const one = join(x.plant, 'outlet1', 'inlet3'), two = join(one, 'outlet2', 'inlet2'); ok(asks(one).includes('a second inlet')); ok(!asks(two).includes('inlet'), 'any two inlets are enough');
  const old = join(x.plant, 'outlet3', 'inlet1'); ok(ports(old, x.id).includes('outlet3'), 'a kept plant shows the outlet that it uses'); eq(readPlant(structuredClone(old)), old);
  const set = E.updateBlock(two, x.id, { conditions: { split_fraction: { text: '0.5', unit: '1' } } }); eq(readPlant(structuredClone(set)), set); }
console.log(`plant contract: ${checks} checks passed`);
