/** The plant seen as all of its equipment at once. The document stays one: stages contain operations and these contain
 *  equipment. Here a unit is added, joined or moved directly, and the levels that it crosses are written for the person. */
import { equipmentPorts, kindsOf, OPERATIONS, type OperationId, type PortKind, type PurposeId } from './kinds';
import { PlantError, readPlant, type Block, type Endpoint, type Plant, type Stream } from './contract';
import { addBlock, childrenOf, connect, findBlock, offeredPorts, pathTo, remove, rootStream, type Point } from './edit';

/** The level of the drawing that shows all the equipment. It is no identity of a plant. */
export const WHOLE = '*';
/** Where a stream starts or ends, whatever its level: a material, a port of a unit, or a stage or operation. */
export type Spot = { material: string } | { block: string; port?: string };
/** A stream from end to end. `open`: that side stops at a stage or operation whose equipment does not take it yet. */
export type WholeStream = { id: string; name: string; from: Spot; to: Spot; open: { from: boolean; to: boolean } };
export type Side = 'from' | 'to';
type Place = (plant: Plant, parent: string | null) => Point;
const fail = (code: string, reason: string): never => { throw new PlantError(code, 'streams', reason); };
const opposite = (side: Side): Side => (side === 'from' ? 'to' : 'from');
export const sameSpot = (a: Spot, b: Spot) => ('material' in a ? 'material' in b && a.material === b.material : 'block' in b && a.block === b.block && a.port === b.port);

/** A stage or operation with nothing inside. It is drawn as it is among the equipment, so that nothing of the plant is hidden. */
export const isEmptyBlock = (plant: Plant, b: Block) => b.level !== 'equipment' && !plant.blocks.some((x) => x.parent === b.id);
/** What stands in the drawing of the whole plant: units, and what is still empty. */
export const wholeBlocks = (plant: Plant) => plant.blocks.filter((b) => b.level === 'equipment' || isEmptyBlock(plant, b));

/** The part of a stream inside the block where it ends at this side. */
const inside = (plant: Plant, s: Stream, side: Side) => { const e = s[side]; return 'block' in e ? plant.streams.find((x) => { const o = x[opposite(side)]; return x.parent === e.block && 'boundary' in o && o.boundary === s.id; }) : undefined; };
function spotOf(plant: Plant, s: Stream, side: Side): Spot {
  const next = inside(plant, s, side); if (next) return spotOf(plant, next, side);
  const e = s[side]; return 'material' in e ? { material: e.material } : 'port' in e ? { block: e.block, port: e.port } : { block: (e as { block: string }).block };
}
export function wholeStreams(plant: Plant): WholeStream[] {
  const waits = (s: Spot) => { const b = 'block' in s ? findBlock(plant, s.block) : null; return !!b && b.level !== 'equipment' && !isEmptyBlock(plant, b); };
  return plant.streams.filter((s) => s.name !== null).map((s) => { const from = spotOf(plant, s, 'from'), to = spotOf(plant, s, 'to'); return { id: s.id, name: s.name!, from, to, open: { from: waits(from), to: waits(to) } }; });
}
const wayTo = (plant: Plant, s: Spot) => ('block' in s ? pathTo(plant, s.block).map((b) => b.id) : []);
const endAt = (s: Spot, block: string): Endpoint => ('block' in s && s.block === block ? (s.port === undefined ? { block } : { block, port: s.port }) : { block });

/** How many levels are missing for the stream to reach this place, or null when it goes elsewhere. */
function missing(plant: Plant, s: Stream, side: Side, target: Spot): number | null {
  const e = s[side];
  if ('material' in target || 'material' in e) return 'material' in target && 'material' in e && target.material === e.material ? 0 : null;
  if (!('block' in e)) return null;
  if (e.block === target.block) return ('port' in e ? e.port : undefined) === target.port ? 0 : null;
  const way = wayTo(plant, target), at = way.indexOf(e.block); if (at < 0) return null;
  const next = inside(plant, s, side); return next ? missing(plant, next, side, target) : way.length - 1 - at;
}
/** Continues a stream inwards, level by level, to a place that `missing` admits. */
function reach(plant: Plant, id: string, side: Side, target: Spot, reserved: Iterable<string> = []): Plant {
  const s = plant.streams.find((x) => x.id === id)!, e = s[side]; if (!('block' in e) || 'material' in target || e.block === target.block) return plant;
  const next = inside(plant, s, side); if (next) return reach(plant, next.id, side, target, reserved);
  const way = wayTo(plant, target), end = endAt(target, way[way.indexOf(e.block) + 1]), made = side === 'to' ? connect(plant, e.block, { boundary: id }, end, reserved) : connect(plant, e.block, end, { boundary: id }, reserved);
  return reach(made.plant, made.id, side, target, reserved);
}
/** Joins two places of the plant, whatever their stages. A stream that already goes that way and waits for its equipment is
 *  completed instead of drawing another beside it. `keep`: the stream to write again, with its identity and name.
 *  `reserved`: identities that no new part of a stream may take, because their streams are still to be written again. */
export function connectWhole(plant: Plant, from: Spot, to: Spot, keep?: { id: string; name: string }, reserved: Iterable<string> = []): { plant: Plant; id: string } {
  const a = wayTo(plant, from), b = wayTo(plant, to);
  if (!a.length && !b.length) fail('plant_no_block', 'A stream touches at least one block of its level.');
  let shared = 0; while (shared < a.length && a[shared] === b[shared]) shared++;
  if (a.length && b.length && (shared === a.length || shared === b.length)) fail('plant_self_connection', 'A stream joins two different blocks.');
  const parent = shared ? a[shared - 1] : null, port = 'block' in from && from.port !== undefined ? equipmentPorts(findBlock(plant, from.block)!.kind).find((p) => p.id === from.port) : undefined;
  if (port && port.kind !== 'material' && findBlock(plant, parent)?.level !== 'operation') fail('plant_port_kind', 'Heat and work join only units of the same operation.');
  if (!keep) for (const s of plant.streams) if (s.parent === parent && s.name !== null) {
    const m = missing(plant, s, 'from', from), n = missing(plant, s, 'to', to); if (m !== null && n !== null && m + n > 0) return { plant: reach(reach(plant, s.id, 'from', from), s.id, 'to', to), id: s.id };
  }
  const ends = ([[from, a], [to, b]] as const).map(([s, way]): Endpoint => ('material' in s ? s : endAt(s, way[shared])));
  let made = connect(plant, parent, ends[0], ends[1], reserved);
  if (keep) { const { id } = made; made = { id: keep.id, plant: readPlant({ ...made.plant, streams: made.plant.streams.map((s) => (s.id === id ? { ...s, ...keep } : s)) }) }; }
  return { plant: reach(reach(made.plant, made.id, 'from', from, reserved), made.id, 'to', to, reserved), id: made.id };
}
/** Takes one side of a stream to a place: inwards when it waits there, otherwise by drawing it again with the same name. */
export function sendWhole(plant: Plant, id: string, side: Side, target: Spot): Plant {
  const s = plant.streams.find((x) => x.id === id)!; if (missing(plant, s, side, target) !== null) return reach(plant, id, side, target);
  const other = spotOf(plant, s, opposite(side)), free = remove(plant, [id]);
  return withRecoveries(plant, connectWhole(free, ...(side === 'to' ? [other, target] : [target, other]) as [Spot, Spot], { id, name: s.name! }).plant);
}
/** A recovery names the part of a stream that leaves its block. That part is written again with another identity when a unit moves. */
function withRecoveries(before: Plant, after: Plant): Plant {
  const roots = new Map(before.blocks.flatMap((b) => (b.basis.declarations ?? []).flatMap((d) => { const s = d.kind === 'recovery' && d.stream ? before.streams.find((x) => x.id === d.stream) : null; return s ? [[d.id, rootStream(before, s).id] as const] : []; })));
  if (!roots.size) return after;
  return readPlant({ ...after, blocks: after.blocks.map((b) => (!b.basis.declarations?.some((d) => d.kind === 'recovery' && !d.stream && roots.has(d.id)) ? b : { ...b, basis: { ...b.basis, declarations: b.basis.declarations.map((d) => {
    const s = d.kind === 'recovery' && !d.stream ? after.streams.find((x) => 'block' in x.from && x.from.block === b.id && rootStream(after, x).id === roots.get(d.id)) : null; return s ? { ...d, stream: s.id } : d; }) } })) });
}

/** The operation where a unit usually belongs, and with it its stage. */
export function homeOf(kind: string): { operation: OperationId; purpose: PurposeId } {
  const rows = Object.entries(OPERATIONS) as [OperationId, (typeof OPERATIONS)[OperationId]][];
  const [operation, o] = rows.find(([, x]) => x.equipment[0] === kind) ?? rows.find(([, x]) => (x.equipment as readonly string[]).includes(kind))!; return { operation, purpose: o.purposes[0] };
}
/** What the person declared about a block is never changed by putting a unit in it. */
const open = (b: Block) => b.basis.type === 'calculated' || !b.basis.declarations.length;
const holds = (op: Block, kind: string) => (OPERATIONS[op.kind as OperationId].equipment as readonly string[]).includes(kind);
function operationIn(plant: Plant, stage: string, kind: string, place: Place): { plant: Plant; id: string } {
  const { operation } = homeOf(kind), kept = childrenOf(plant, stage).filter(open).findLast((o) => o.kind === operation);
  return kept ? { plant, id: kept.id } : addBlock(plant, stage, operation, place(plant, stage));
}
/** Adds a unit without asking for its stage: it goes with the unit beside it when that suits, or to the stage of its kind,
 *  which is made if there is none. `near`: the block selected or the closest one. */
export function addUnit(plant: Plant, kind: string, near: string | null, place: Place, reserved: Iterable<string> = []): { plant: Plant; id: string } {
  const [stage, op, unit] = pathTo(plant, near); let next = plant, parent: string;
  if (op && open(op) && open(stage) && (!unit || holds(op, kind))) parent = op.id;
  else {
    const { operation, purpose } = homeOf(kind), purposes = OPERATIONS[operation].purposes as readonly string[], own = operation !== 'splitting' && (purpose === 'reaction' || purpose === 'separation');
    let home = stage && open(stage) && (!op || !own || purposes.includes(stage.kind)) ? stage.id : childrenOf(plant, null).filter(open).findLast((s) => s.kind === purpose)?.id;
    if (!home) ({ plant: next, id: home } = addBlock(next, null, purpose, place(next, null)));
    ({ plant: next, id: parent } = operationIn(next, home, kind, place));
  }
  return addBlock(next, parent, kind, place(next, parent), reserved);
}
/** A stage or operation that nobody gave a name, a datum or a stream, and that is empty now. */
function bare(plant: Plant, id: string) {
  const b = findBlock(plant, id)!, label = kindsOf(b.level)[b.kind].label;
  return isEmptyBlock(plant, b) && open(b) && !b.basis.declarations?.length && !Object.keys(b.conditions).length && (b.name === label || (b.name.startsWith(`${label} `) && /^\d+$/.test(b.name.slice(label.length + 1)))) && !plant.streams.some((s) => [s.from, s.to].some((e) => 'block' in e && e.block === id));
}
/** Removes the containers of a unit that are left with nothing. `emptied` names them, from the inside out. */
function tidyUp(plant: Plant, containers: Iterable<string>): { plant: Plant; emptied: string[] } {
  let next = plant; const emptied: string[] = [];
  for (const id of containers) if (findBlock(next, id) && bare(next, id)) { emptied.push(findBlock(next, id)!.name); next = remove(next, [id]); }
  return { plant: next, emptied };
}
export const saidEmptied = (names: readonly string[]) => `Removed too, because nothing was left inside: ${names.join(', ')}.`;
/** Deletes elements of the whole drawing. A stream goes from end to end, and with a unit go its streams. */
export function removeWhole(plant: Plant, ids: readonly string[]): { plant: Plant; emptied: string[] } {
  const gone = new Set(ids), streams = wholeStreams(plant).filter((s) => [s.from, s.to].some((e) => 'block' in e && gone.has(e.block))).map((s) => s.id);
  const around = ids.map((id) => pathTo(plant, id).map((b) => b.id).filter((x) => x !== id).reverse());
  return tidyUp(remove(plant, [...ids, ...streams]), new Set([...around.map((w) => w[0]), ...around.map((w) => w[1])].filter((id) => id !== undefined)));
}
/** Where a unit can be put: an operation or a stage that exists, or a new one of this kind. */
export type Home = { operation: string } | { stage: string; newOperation?: OperationId } | { newStage: PurposeId };
/** Moves a unit to another operation or stage. Its streams keep their ends, names and identities. */
export function moveUnit(plant: Plant, unit: string, home: Home, place: Place): { plant: Plant; emptied: string[] } {
  const block = findBlock(plant, unit)!, old = [block.parent!, findBlock(plant, block.parent)!.parent!]; let next = plant, parent: string;
  if ('operation' in home) parent = home.operation;
  else {
    let stage: string; if ('newStage' in home) ({ plant: next, id: stage } = addBlock(next, null, home.newStage, place(next, null))); else stage = home.stage;
    ({ plant: next, id: parent } = 'stage' in home && home.newOperation ? addBlock(next, stage, home.newOperation, place(next, stage)) : operationIn(next, stage, block.kind, place));
  }
  if (parent === block.parent) return { plant, emptied: [] };
  const own = wholeStreams(plant).filter((s) => [s.from, s.to].some((e) => 'block' in e && e.block === unit)); next = remove(next, own.map((s) => s.id));
  // A block that receives contents and has no declared data is calculated by them, and a parent comes before its contents.
  const moved = { ...findBlock(next, unit)!, parent }, rest = next.blocks.filter((b) => b.id !== unit).map((b): Block => (b.id === parent && b.basis.type === 'assumed' && !b.basis.declarations.length ? { ...b, basis: { type: 'calculated' } } : b));
  next = readPlant({ ...next, blocks: [...rest, moved], layout: { ...next.layout, [unit]: place(next, parent) } });
  const reserved = own.map((s) => s.id); for (const s of own) next = connectWhole(next, s.from, s.to, { id: s.id, name: s.name }, reserved).plant;
  return tidyUp(withRecoveries(plant, next), old);
}
/** Every place where a stream can start or end, with the stream that uses it. */
export type OpenSpot = { spot: Spot; label: string; kind: PortKind; stream: WholeStream | null };
export function wholeSpots(plant: Plant, side: Side): OpenSpot[] {
  const streams = wholeStreams(plant), used = (spot: Spot) => streams.find((s) => sameSpot(s[side], spot)) ?? null;
  return [
    ...plant.materials.filter((m) => (m.role === 'raw_material') === (side === 'from')).map((m) => ({ spot: { material: m.id }, label: m.name, kind: 'material' as const, stream: used({ material: m.id }) })),
    ...wholeBlocks(plant).flatMap((b): OpenSpot[] => (b.level !== 'equipment' ? [{ spot: { block: b.id }, label: b.name, kind: 'material' as const, stream: null }]
      : offeredPorts(plant, b).filter((p) => p.direction === (side === 'from' ? 'out' : 'in')).map((p) => ({ spot: { block: b.id, port: p.id }, label: `${b.name} · ${p.label}`, kind: p.kind, stream: used({ block: b.id, port: p.id }) }))))];
}
/** What the free place `spot` can be joined to at the other end. `apart`: how many other places carry the same heat or work, but
 *  belong to another operation, where it cannot go. */
export function joinable(plant: Plant, spot: Spot, side: Side): { places: OpenSpot[]; apart: number } {
  const kind = 'block' in spot && spot.port !== undefined ? equipmentPorts(findBlock(plant, spot.block)!.kind).find((p) => p.id === spot.port)!.kind : 'material', operation = (s: Spot) => ('block' in s ? findBlock(plant, s.block)!.parent : null);
  const free = wholeSpots(plant, opposite(side)).filter((o) => !o.stream && o.kind === kind && !('block' in o.spot && 'block' in spot && o.spot.block === spot.block) && !('material' in o.spot && 'material' in spot));
  const places = kind === 'material' ? free : free.filter((o) => operation(o.spot) === operation(spot)); return { places, apart: free.length - places.length };
}
/** Joins a new element to the one it follows when there is only one way to do it, as `follow` does inside a level. */
export function followWhole(plant: Plant, previous: string | null, added: string): Plant {
  const owner = (s: Spot) => ('material' in s ? s.material : s.block), units = wholeBlocks(plant).length, material = (side: Side) => wholeSpots(plant, side).filter((o) => o.kind === 'material');
  const from = material('from').filter((o) => (previous ? owner(o.spot) === previous : units === 1 && 'material' in o.spot)), to = material('to').filter((o) => owner(o.spot) === added);
  if (from.length !== 1 || to.length !== 1 || from[0].stream || to[0].stream || previous === added || ('material' in from[0].spot && 'material' in to[0].spot)) return plant;
  if (wholeStreams(plant).some((s) => sameSpot(s.from, from[0].spot))) return plant; // An empty stage that already sends its material on.
  return connectWhole(plant, from[0].spot, to[0].spot).plant;
}
