// The plant drawn as all its equipment: units, streams and moves written into stages and operations, with one document.
import assert from 'node:assert/strict';
import { load } from '../../modules/load-module.mjs';
const E = load('app/plants/document/edit'), W = load('app/plants/document/whole'), D = load('app/plants/plantDiagram'), K = load('app/plants/document/kinds'), { readPlant, PlantError } = load('app/plants/document/contract'), { equipmentFlowsheet } = load('app/plants/document/flowsheet'), { plantChecks } = load('app/plants/document/checks'), { materialSteps } = load('app/plants/document/materials');
let checks = 0; const eq = (a, b, t) => { assert.deepEqual(a, b, t); checks++; }, ok = (v, t) => { assert.ok(v, t); checks++; }, refused = (f, code) => { let e; try { f(); } catch (x) { e = x; } ok(e instanceof PlantError, `${code}: ${e}`); eq(e.code, code, e.message); };
const same = (p) => { eq(readPlant(JSON.parse(JSON.stringify(p))), p, 'the reader admits it'); return p; };
const unit = (p, kind, near = null) => { const made = W.addUnit(p, kind, near, D.nextPosition); same(made.plant); return [made.plant, made.id]; }, to = (block, port = 'inlet') => ({ block, port }), from = (block, port = 'outlet') => ({ block, port });
const names = (p) => p.blocks.filter((b) => b.level !== 'equipment').map((b) => b.name), above = (p, id) => E.pathTo(p, id).slice(0, -1).map((b) => b.kind), join = (p, a, b) => same(W.connectWhole(p, a, b).plant), line = (p) => W.wholeStreams(p).map((s) => [s.name, s.from, s.to, s.open.from || s.open.to]);
const none = { units: new Map(), packages: null };

// Every unit has a place of its own kind, so it can be the first thing drawn.
for (const kind of Object.keys(K.EQUIPMENT)) { const [p, id] = unit(E.emptyPlant('p', 'P'), kind), { operation, purpose } = W.homeOf(kind); eq(above(p, id), [purpose, operation], kind); ok(K.OPERATIONS[operation].equipment.includes(kind), kind); eq(p.blocks.length, 3); ok(p.blocks.every((b) => b.basis.type === 'calculated')); }

// Equipment first: the stages are made on the way, and the Engine sees one plant from end to end.
let p = E.emptyPlant('p', 'Plant'), h, r, d, x; const raw = 'raw1', top = 'product1';
p = E.addMaterial(p, 'raw_material', [0, 0]).plant; [p, h] = unit(p, 'heater'); p = W.followWhole(p, null, h); eq(line(p), [['1', { material: raw }, to(h), false]], 'the first unit takes the only raw material');
[p, r] = unit(p, 'stirred_reactor', h); p = same(W.followWhole(p, h, r)); [p, d] = unit(p, 'flash_drum', r); p = same(W.followWhole(p, r, d)); p = E.addMaterial(p, 'product', [0, 0]).plant;
eq(W.followWhole(p, d, top), p, 'a drum has two outlets: the person chooses'); p = join(p, from(d, 'vapour'), { material: top });
eq(names(p), ['Preparation', 'Heating', 'Reaction', 'Chemical reaction', 'Separation', 'Flash separation']); eq(p.streams.filter((s) => s.parent === null).length, 4, 'the stages are joined too');
const net = equipmentFlowsheet(p); eq(net.instances.length, 3); eq(net.connections.map((c) => [c.from.instance, c.to.instance]), [[h, r], [r, d]]); eq(net.unresolved, []); eq(net.exposures.length, 2);
eq(plantChecks(p, none).filter((f) => f.phase === 'plant').map((f) => f.message), ['Not connected: liquid.'], 'one missing thing is said once');
[p, x] = unit(p, 'cooler', r); eq(above(p, x), ['reaction', 'cooling'], 'an auxiliary unit stays with the one beside it'); const [again] = unit(p, 'heater', h); eq(names(again).length, names(p).length, 'the same operation takes a second one');
eq(materialSteps(p, W.WHOLE).map((q) => q.title), ['Raw material', 'H-101', 'C-101', 'R-101', 'Product'], 'in the order of the flow; what the drum gives is the product');

// Moving a unit keeps its streams, their names and identities.
const before = W.wholeStreams(p), moved = W.moveUnit(p, r, { newStage: 'finishing' }, D.nextPosition); same(moved.plant); eq(above(moved.plant, r), ['finishing', 'chemical_reaction']); eq([...W.wholeStreams(moved.plant)].sort((a, b) => a.id.localeCompare(b.id)), [...before].sort((a, b) => a.id.localeCompare(b.id)), 'the same plant in another stage');
eq(moved.emptied, ['Chemical reaction'], 'the operation that it leaves empty goes, the stage has a cooler'); const both = W.moveUnit(p, r, { operation: E.pathTo(p, h)[1].id }, D.nextPosition).plant; eq(line(both).map((s) => s[0]).sort(), line(p).map((s) => s[0]).sort()); eq(both.streams.find((s) => s.name === '2').parent, E.pathTo(p, h)[1].id, 'inside one operation it is one stream');
eq(equipmentFlowsheet(both).connections.length, 2); eq(W.moveUnit(p, r, { operation: E.pathTo(p, r)[1].id }, D.nextPosition).plant, p);

// Deleting: the unit, its streams and what was made only for it. What the person named or declared stays.
let cut = W.removeWhole(p, [d]); same(cut.plant); eq(cut.emptied, ['Flash separation', 'Separation']); eq(W.wholeStreams(cut.plant).length, 2); const called = E.updateBlock(p, E.pathTo(p, d)[0].id, { name: 'Purify' }); cut = W.removeWhole(called, [d]); eq(cut.emptied, ['Flash separation']); ok(names(cut.plant).includes('Purify'));

// Stages first: what is empty stands as it is, a stream that waits is completed and not repeated, and it can be sent elsewhere.
let s = E.emptyPlant('s', 'S'), a, b, hot, rx, other; s = E.addMaterial(s, 'raw_material', [0, 0]).plant; ({ plant: s, id: a } = E.addBlock(s, null, 'preparation', [220, 120])); s = E.follow(s, null, raw, a); ({ plant: s, id: b } = E.addBlock(s, null, 'reaction', [480, 120])); s = E.follow(s, null, a, b);
const kinds = (q) => { const g = D.plantDiagram(q, W.WHOLE, []); g.nodes.forEach((n) => ok(n.position.every(Number.isFinite), n.id)); const ends = new Set(g.nodes.flatMap((n) => n.ports.map((t) => `${n.id}:${t.id}`))); g.edges.forEach((e) => ok(ends.has(`${e.from.node}:${e.from.port}`) && ends.has(`${e.to.node}:${e.to.port}`), e.id)); return g.nodes.map((n) => n.id); };
eq(kinds(s), [raw, a, b]); [s, hot] = unit(s, 'heater', a); eq(E.pathTo(s, hot)[0].id, a, 'it goes into the stage selected'); eq(names(s).length, 3); eq(kinds(s).sort(), [raw, '@s1', '@s2.from', b, hot].sort(), 'streams of the stage wait for the heater'); eq(line(s).map((l) => l[3]), [true, true]);
let done = D.joinWhole(s, { node: raw, port: 'out' }, { node: hot, port: 'inlet' }).plant; eq(done.streams.filter((q) => q.parent === null).length, 2, 'no second stream'); eq(line(done)[0], ['1', { material: raw }, to(hot), false]);
eq(D.joinWhole(s, { node: '@s1', port: 'out' }, { node: hot, port: 'inlet' }).plant, done, 'the waiting end can be dragged'); done = same(D.joinWhole(done, { node: hot, port: 'outlet' }, { node: '@s2.from', port: 'in' }).plant); eq(line(done)[1], ['2', from(hot), { block: b }, false]); refused(() => D.joinWhole(s, { node: '@s1', port: 'out' }, { node: '@s2.from', port: 'in' }), 'plant_no_block');
[done, rx] = unit(done, 'stirred_reactor', b); done = join(done, from(hot), to(rx)); eq(done.streams.filter((q) => q.parent === null).length, 2); eq(equipmentFlowsheet(done).unresolved, []);
[done, other] = unit(done, 'flash_drum', rx); const sent = same(W.sendWhole(done, 's2', 'to', to(other, 'feed'))); eq(line(sent).find((l) => l[0] === '2').slice(1, 3), [from(hot), to(other, 'feed')], 'sent to another stage, with the same name');

// What the document does not admit is refused with its reason.
refused(() => W.connectWhole(done, from(hot), to(hot)), 'plant_self_connection'); refused(() => W.connectWhole(done, { material: raw }, to(other, 'feed')), 'plant_connection_reused'); refused(() => W.connectWhole(done, from(hot), to(other, 'feed')), 'plant_connection_reused');
{ let t, m, q = E.emptyPlant('q', 'Q'); [q, t] = unit(q, 'turbine'); [q, m] = unit(q, 'mill', t); refused(() => W.connectWhole(q, { block: t, port: 'work' }, { block: m, port: 'work' }), 'plant_port_kind'); const one = W.moveUnit(q, m, { operation: E.pathTo(q, t)[1].id }, D.nextPosition).plant, shaft = join(one, { block: t, port: 'work' }, { block: m, port: 'work' }); eq(W.wholeStreams(shaft).length, 1); refused(() => W.moveUnit(shaft, m, { newStage: 'finishing' }, D.nextPosition), 'plant_port_kind'); }

// Declared data are never touched by a unit that comes, and a recovery follows its stream when a unit moves.
{ const declared = E.updateBlock(s, b, { basis: { type: 'assumed', declarations: [{ id: 'd1', kind: 'energy_use', value: null, source: 'Book' }] } }), [q, id] = unit(declared, 'batch_reactor', b); ok(E.pathTo(q, id)[0].id !== b); eq(E.findBlock(q, b), E.findBlock(declared, b));
  const inner = p.streams.find((q2) => q2.parent === E.pathTo(p, r)[1].id && 'block' in q2.from && q2.from.block === r).id, kept = E.updateBlock(p, r, { basis: { type: 'assumed', declarations: [{ id: 'd1', kind: 'recovery', substance: null, stream: inner, value: null, source: '' }] } }), after = W.moveUnit(kept, r, { newStage: 'finishing' }, D.nextPosition).plant, now = E.findBlock(after, r).basis.declarations[0].stream;
  ok(now && now !== null); eq(E.rootStream(after, after.streams.find((q2) => q2.id === now)).id, E.rootStream(kept, kept.streams.find((q2) => q2.id === inner)).id); }

// Positions: kept apart from those of the levels, and nothing drawn over another thing.
{ const g = D.plantDiagram(p, W.WHOLE, []), still = E.move(p, D.placesOf(g.nodes)); same(still); eq(D.plantDiagram(still, W.WHOLE, []).nodes.map((n) => n.position), g.nodes.map((n) => n.position)); eq(D.plantDiagram(still, null, []).nodes.map((n) => n.position), D.plantDiagram(p, null, []).nodes.map((n) => n.position), 'the stages do not move');
  let q = still; for (const kind of ['pump', 'valve', 'mixer', 'splitter', 'tank', 'cooler']) [q] = unit(q, kind, r); const { nodes } = D.plantDiagram(q, W.WHOLE, []); for (const m of nodes) for (const n of nodes) if (m.id < n.id) ok(m.position[0] >= n.position[0] + n.width || n.position[0] >= m.position[0] + m.width || m.position[1] >= n.position[1] + n.height || n.position[1] >= m.position[1] + m.height, `${m.label} over ${n.label}`);
  // A position that this version does not know is left out: the plant is never refused for it. A known one must still be a position.
  const [some] = Object.keys(p.layout), odd = { ...p, layout: { ...p.layout, ghost: [0, 0], 'ghost@*': [0, 0], [`${some}@later`]: [1, 2], [`${some}@*@x`]: 'a later form', [`${p.streams[0].id}@ghost`]: null } }; eq(readPlant(odd), p); ok(Object.hasOwn(odd.layout, 'ghost'), 'the given document is not changed'); refused(() => readPlant({ ...p, layout: { ...p.layout, [some]: [0, null] } }), 'plant_layout');
  eq(D.stageAreas(p, g.nodes).map((z) => z.name), ['Preparation', 'Reaction', 'Separation']); }
// The finished plants of the list: valid, joined from end to end, with nothing missing in the document and nothing that only the Engine gives.
for (const t of load('app/plants/templates').TEMPLATES) {
  const made = same(t.build('copy')), other = t.build('other'), drawn = equipmentFlowsheet(made); eq([made.id, made.name], ['copy', t.name]); eq({ ...other, id: 'copy' }, made, 'always the same plant');
  eq(drawn.unresolved, [], t.name); ok(drawn.recycles.length === 1 && drawn.connections.length + drawn.exposures.length === W.wholeStreams(made).length, `${t.name}: every stream has its two ends`); ok(made.blocks.every((b) => b.template === null));
  eq(plantChecks(made, none).filter((f) => f.severity !== 'note' && f.severity !== 'pending').map((f) => f.message), [], t.name);
}

// Moving a unit to every place that the data offer: its streams keep their identities, names and ends, and nothing else changes.
const { joinable } = W, spotsOf = (q) => W.wholeStreams(q).map((s) => [s.id, s.name, s.from, s.to]).sort((a, b) => (a[0] < b[0] ? -1 : 1)), data = (q) => [q.substances, q.materials, q.blocks.filter((b) => b.level === 'equipment').map(({ parent: _, ...b }) => b).sort((a, b) => (a.id < b.id ? -1 : 1))];
const homes = (q, u) => { const stage = E.pathTo(q, u.id)[0]; return [...q.blocks.filter((b) => b.level === 'stage').map((s) => ({ stage: s.id })), ...Object.keys(K.PURPOSES).map((newStage) => ({ newStage })), ...q.blocks.filter((b) => b.level === 'operation').map((o) => ({ operation: o.id })), ...Object.keys(K.OPERATIONS).filter((o) => K.OPERATIONS[o].equipment.includes(u.kind) || o === W.homeOf(u.kind).operation).map((newOperation) => ({ stage: stage.id, newOperation }))]; };
/** Heat and work cannot leave their operation, so only a unit joined by them can be refused. */
const energised = (q, u) => W.wholeStreams(q).some((s) => [s.from, s.to].some((e) => e.block === u.id && K.equipmentPorts(u.kind).find((x) => x.id === e.port)?.kind !== 'material'));
let moves = 0, joins = 0, refusals = 0;
function everyMove(q, name) { for (const u of q.blocks.filter((b) => b.level === 'equipment')) for (const home of homes(q, u)) {
  let made; try { made = W.moveUnit(q, u.id, home, D.nextPosition).plant; } catch (e) { ok(e instanceof PlantError && e.code === 'plant_port_kind' && energised(q, u), `${name}: ${u.name} to ${JSON.stringify(home)}: ${e.message}`); refusals += 1; continue; }
  moves += 1; same(made); assert.deepEqual(spotsOf(made), spotsOf(q), `${name}: ${u.name} to ${JSON.stringify(home)}`); assert.deepEqual(data(made), data(q)); } }
/** Everything offered can be joined, and what is held back could not be. */
function everyJoin(q, name) { for (const side of ['from', 'to']) for (const o of W.wholeSpots(q, side)) { if (o.stream) continue; const { places, apart } = joinable(q, o.spot, side), all = W.wholeSpots(q, side === 'from' ? 'to' : 'from').filter((x) => !x.stream && x.kind === o.kind && 'block' in x.spot && 'block' in o.spot && x.spot.block !== o.spot.block);
  const go = (x) => W.connectWhole(q, ...(side === 'from' ? [o.spot, x.spot] : [x.spot, o.spot])); for (const x of places) { try { go(x); } catch (e) { assert.fail(`${name}: ${o.label} offers ${x.label}: ${e.message}`); } joins += 1; }
  if (o.kind !== 'material') { const held = all.filter((x) => !places.some((y) => W.sameSpot(y.spot, x.spot))); eq(held.length, apart, name); for (const x of held) refused(() => go(x), 'plant_port_kind'); } } }
for (const t of load('app/plants/templates').TEMPLATES) { everyMove(t.build('t'), t.name); everyJoin(t.build('t'), t.name); }
// Plants drawn at random, always the same ones.
let seed = 20261230; const chance = () => { seed = (seed + 0x6d2b79f5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }, one = (rows) => rows[Math.floor(chance() * rows.length)];
for (let n = 0; n < 12; n++) {
  let q = E.addMaterial(E.addMaterial(E.emptyPlant('r', 'R'), 'raw_material', [0, 0]).plant, 'product', [0, 0]).plant;
  for (let i = 0; i < 5; i++) { const units = q.blocks.filter((b) => b.level === 'equipment'); q = W.addUnit(q, one(Object.keys(K.EQUIPMENT)), units.length && chance() < 0.6 ? one(units).id : null, D.nextPosition).plant; }
  if (n % 3 === 0) { const turbine = W.addUnit(q, 'turbine', null, D.nextPosition), pump = W.addUnit(turbine.plant, 'pump', turbine.id, D.nextPosition); q = W.connectWhole(pump.plant, { block: turbine.id, port: 'work' }, { block: pump.id, port: 'work' }).plant; q = W.addUnit(W.moveUnit(q, one(q.blocks.filter((b) => b.level === 'equipment' && ![turbine.id, pump.id].includes(b.id))).id, { newStage: 'finishing' }, D.nextPosition).plant, 'compressor', null, D.nextPosition).plant; }
  everyJoin(q, `plant ${n}, units only`);
  for (let i = 0; i < 9; i++) { const from = one(W.wholeSpots(q, 'from').filter((o) => !o.stream)); const to = from && joinable(q, from.spot, 'from').places; if (to?.length) q = W.connectWhole(q, from.spot, one(to).spot).plant; }
  everyMove(q, `plant ${n}`); everyJoin(q, `plant ${n}`);
}
ok(moves > 400 && joins > 100 && refusals > 0, `${moves} moves, ${joins} joins, ${refusals} refusals`);
console.log(`plant as equipment: ${moves} moves and ${joins} joins, ${checks} checks passed`);
