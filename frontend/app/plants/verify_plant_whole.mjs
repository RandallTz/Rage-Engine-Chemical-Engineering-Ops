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
  refused(() => readPlant({ ...p, layout: { ...p.layout, 'ghost@*': [0, 0] } }), 'plant_layout'); eq(D.stageAreas(p, g.nodes).map((z) => z.name), ['Preparation', 'Reaction', 'Separation']); }
// The finished plants of the list: valid, joined from end to end, with nothing missing in the document and nothing that only the Engine gives.
for (const t of load('app/plants/templates').TEMPLATES) {
  const made = same(t.build('copy')), other = t.build('other'), drawn = equipmentFlowsheet(made); eq([made.id, made.name], ['copy', t.name]); eq({ ...other, id: 'copy' }, made, 'always the same plant');
  eq(drawn.unresolved, [], t.name); ok(drawn.recycles.length === 1 && drawn.connections.length + drawn.exposures.length === W.wholeStreams(made).length, `${t.name}: every stream has its two ends`); ok(made.blocks.every((b) => b.template === null));
  eq(plantChecks(made, none).filter((f) => f.severity !== 'note' && f.severity !== 'pending').map((f) => f.message), [], t.name);
}
console.log(`plant as equipment: ${checks} checks passed`);
