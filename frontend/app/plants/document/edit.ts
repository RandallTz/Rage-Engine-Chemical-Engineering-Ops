/** Pure edits of a plant document. Every edit returns a new document that the strict reader admits. */
import { EQUIPMENT, equipmentPorts, kindsOf, type Level } from './kinds';
import { levelInside, readPlant, type Basis, type Block, type Declaration, type Endpoint, type Material, type Plant, type PropertyPackage, type Stream, type Substance } from './contract';

export type Point = [number, number];
export function emptyPlant(id: string, name: string): Plant {
  return readPlant({ format: 'rage.plant', version: 1, id, name: name.trim(), substances: [], propertyPackage: null, materials: [], blocks: [], streams: [], layout: {} });
}
export function identities(plant: Plant): Set<string> {
  const ids = new Set([plant.id]);
  for (const rows of [plant.substances, plant.materials, plant.blocks, plant.streams]) for (const row of rows) ids.add(row.id);
  for (const block of plant.blocks) for (const d of block.basis.declarations ?? []) ids.add(d.id);
  return ids;
}
/** `reserved`: identities that are out of the plant now and come back, for example those of streams that are drawn again. */
export function freeIdentity(plant: Plant, prefix: string, reserved: Iterable<string> = []): string {
  const used = identities(plant); for (const id of reserved) used.add(id); let n = 1;
  while (used.has(prefix + n)) n++;
  return prefix + n;
}
/** Changes the declarations of a block, used or only kept. */
const withDeclarations = (b: Block, change: (d: Declaration) => Declaration): Block => (b.basis.declarations ? { ...b, basis: { ...b.basis, declarations: b.basis.declarations.map(change) } } : b);
const finish = (plant: Plant) => readPlant(plant);
export const findBlock = (plant: Plant, id: string | null) => (id === null ? null : plant.blocks.find((b) => b.id === id) ?? null);
export const childrenOf = (plant: Plant, id: string | null) => plant.blocks.filter((b) => b.parent === id);
export const streamsIn = (plant: Plant, id: string | null) => plant.streams.filter((s) => s.parent === id);
/** Streams of the level above that enter or leave this block. */
export function boundaryStreams(plant: Plant, id: string): { entering: Stream[]; leaving: Stream[] } {
  const touches = (e: Endpoint) => 'block' in e && e.block === id;
  return { entering: plant.streams.filter((s) => touches(s.to)), leaving: plant.streams.filter((s) => touches(s.from)) };
}
/** The stream of which this one is the continuation inside a block, or itself. */
export function rootStream(plant: Plant, stream: Stream): Stream {
  const outer = 'boundary' in stream.from ? stream.from.boundary : 'boundary' in stream.to ? stream.to.boundary : null;
  const next = outer && plant.streams.find((s) => s.id === outer);
  return next ? rootStream(plant, next) : stream;
}
export const streamName = (plant: Plant, stream: Stream) => rootStream(plant, stream).name ?? stream.id;
/** From the plant (excluded) to the block (included). */
export function pathTo(plant: Plant, id: string | null): Block[] {
  const block = findBlock(plant, id);
  return block ? [...pathTo(plant, block.parent), block] : [];
}

function freeName(names: string[], base: string): string {
  if (!names.includes(base)) return base;
  let n = 2; while (names.includes(`${base} ${n}`)) n++;
  return `${base} ${n}`;
}
export function addBlock(plant: Plant, parent: string | null, kind: string, position: Point, reserved: Iterable<string> = []): { plant: Plant; id: string } {
  const level = levelInside(findBlock(plant, parent)) as Level, id = freeIdentity(plant, { stage: 'stage', operation: 'op', equipment: 'eq' }[level], reserved);
  const names = plant.blocks.filter((b) => b.level === level).map((b) => b.name);
  let name = freeName(names, kindsOf(level)[kind]?.label ?? kind);
  if (level === 'equipment') { const tag = EQUIPMENT[kind as keyof typeof EQUIPMENT].tag; let n = 101; while (names.includes(`${tag}-${n}`)) n++; name = `${tag}-${n}`; }
  const block: Block = { id, level, parent, kind, name, basis: level === 'equipment' ? { type: 'calculated' } : { type: 'assumed', declarations: [] }, conditions: {}, template: null };
  // A block that receives contents and has no declared data is meant to be calculated by those contents.
  const blocks = plant.blocks.map((b) => (b.id === parent && b.basis.type === 'assumed' && !b.basis.declarations.length ? { ...b, basis: { type: 'calculated' } as Basis } : b));
  return { plant: finish({ ...plant, blocks: [...blocks, block], layout: { ...plant.layout, [id]: position } }), id };
}
export function addMaterial(plant: Plant, role: Material['role'], position: Point): { plant: Plant; id: string } {
  const id = freeIdentity(plant, role === 'product' ? 'product' : 'raw');
  const name = freeName(plant.materials.map((m) => m.name), role === 'product' ? 'Product' : 'Raw material');
  const material: Material = role === 'product' ? { id, role, name } : { id, role, name, state: null, composition: { basis: 'mass', fractions: {} }, temperature: null, pressure: null, amount: null, pieceSize: null };
  return { plant: finish({ ...plant, materials: [...plant.materials, material], layout: { ...plant.layout, [id]: position } }), id };
}
export function connect(plant: Plant, parent: string | null, from: Endpoint, to: Endpoint, reserved: Iterable<string> = []): { plant: Plant; id: string } {
  const id = freeIdentity(plant, 's', reserved), continues = 'boundary' in from || 'boundary' in to;
  const names = new Set(plant.streams.map((s) => s.name)); let n = 1; while (names.has(String(n))) n++;
  return { plant: finish({ ...plant, streams: [...plant.streams, { id, parent, name: continues ? null : String(n), from, to }] }), id };
}
/** Joins a new element to the one it follows when there is only one way to do it; otherwise returns the same plant.
 *  `previous` is a material, a block or a stream that enters this level. Without it, the first block of a level takes the only stream or raw material that enters. */
export function follow(plant: Plant, parent: string | null, previous: string | null, added: string): Plant {
  const owner = (e: Endpoint) => ('material' in e ? e.material : 'boundary' in e ? e.boundary : e.block);
  const carriesMaterial = (e: Endpoint) => !('port' in e) || equipmentPorts(findBlock(plant, e.block)!.kind).find((p) => p.id === e.port)!.kind === 'material';
  const material = (side: 'from' | 'to') => endpoints(plant, parent, side).filter((o) => carriesMaterial(o.endpoint));
  const first = childrenOf(plant, parent).length === 1, from = material('from').filter(({ endpoint: e }) => (previous ? owner(e) === previous : first && !('block' in e))), to = material('to').filter((o) => owner(o.endpoint) === added);
  // Used ends count too: with one of two outlets free, the person still chooses.
  if (from.length !== 1 || to.length !== 1 || from[0].stream || to[0].stream || previous === added) return plant;
  const starts = [from[0].endpoint], ends = [to[0].endpoint];
  if (!('block' in starts[0]) && !('block' in ends[0])) return plant; // A raw material never goes straight to a product.
  // A stage or an operation that already sends its material on is branched only by the person.
  if ('block' in starts[0] && !('port' in starts[0]) && boundaryStreams(plant, starts[0].block).leaving.length) return plant;
  return connect(plant, parent, starts[0], ends[0]).plant;
}
/** Removes blocks with their contents, materials and streams, and every stream that depended on them. */
export function remove(plant: Plant, ids: Iterable<string>): Plant {
  const gone = new Set(ids);
  for (const b of plant.blocks) if (b.parent !== null && gone.has(b.parent)) gone.add(b.id); // parents come first
  const lost = (e: Endpoint) => ('material' in e ? gone.has(e.material) : 'boundary' in e ? gone.has(e.boundary) : gone.has(e.block));
  for (const s of plant.streams) if ((s.parent !== null && gone.has(s.parent)) || lost(s.from) || lost(s.to)) gone.add(s.id); // outer streams come first
  const kept = <T extends { id: string }>(rows: T[]) => rows.filter((row) => !gone.has(row.id));
  const blocks = kept(plant.blocks).map((b) => withDeclarations(b, (d) => (d.kind === 'recovery' && d.stream && gone.has(d.stream) ? { ...d, stream: null } : d)));
  return finish({ ...plant, materials: kept(plant.materials), blocks, streams: kept(plant.streams), layout: Object.fromEntries(Object.entries(plant.layout).filter(([key]) => !key.split('@').some((id) => gone.has(id)))) });
}
export const updateBlock = (plant: Plant, id: string, change: Partial<Pick<Block, 'name' | 'basis' | 'conditions'>>) => finish({ ...plant, blocks: plant.blocks.map((b) => (b.id === id ? { ...b, ...change } : b)) });
/** Assumed or calculated. The declarations and their sources stay in the block either way. */
export function setBehaviour(plant: Plant, id: string, type: Basis['type']): Plant {
  const declarations = findBlock(plant, id)!.basis.declarations ?? [];
  return updateBlock(plant, id, { basis: type === 'assumed' ? { type, declarations } : declarations.length ? { type, declarations } : { type } });
}
export const updateMaterial = (plant: Plant, id: string, change: Record<string, unknown>) => finish({ ...plant, materials: plant.materials.map((m) => (m.id === id ? { ...m, ...change } as Material : m)) });
export function renameStream(plant: Plant, id: string, name: string): Plant {
  const root = rootStream(plant, plant.streams.find((s) => s.id === id)!);
  return finish({ ...plant, streams: plant.streams.map((s) => (s.id === root.id ? { ...s, name } : s)) });
}
export const renamePlant = (plant: Plant, name: string) => finish({ ...plant, name });
export const move = (plant: Plant, positions: Record<string, Point>) => finish({ ...plant, layout: { ...plant.layout, ...positions } });
export const setPackage = (plant: Plant, propertyPackage: PropertyPackage | null) => finish({ ...plant, propertyPackage });
export function addSubstance(plant: Plant, name: string, cas: string | null): Plant {
  const row: Substance = { id: freeIdentity(plant, 'sub'), name, cas };
  return finish({ ...plant, substances: [...plant.substances, row] });
}
export function removeSubstance(plant: Plant, id: string): Plant {
  return finish({
    ...plant, substances: plant.substances.filter((s) => s.id !== id),
    materials: plant.materials.map((m) => (m.role === 'product' ? m : { ...m, composition: { ...m.composition, fractions: Object.fromEntries(Object.entries(m.composition.fractions).filter(([key]) => key !== id)) } })),
    blocks: plant.blocks.map((b) => withDeclarations(b, (d) => (
      d.kind === 'yield' ? { ...d, product: d.product === id ? null : d.product, reference: d.reference === id ? null : d.reference } : d.kind === 'recovery' && d.substance === id ? { ...d, substance: null } : d))),
  });
}
/** The ports that an equipment offers: all but the closed ones that nothing uses. */
export const offeredPorts = (plant: Plant, block: Block) => equipmentPorts(block.kind).filter((p) => !p.closed || plant.streams.some((s) => [s.from, s.to].some((e) => 'port' in e && e.block === block.id && e.port === p.id)));
/** Every place where a stream can start (`from`) or end (`to`) in a level, whether it is free or not. */
export function endpoints(plant: Plant, parent: string | null, side: 'from' | 'to'): { endpoint: Endpoint; label: string; stream: Stream | null }[] {
  const same = (a: Endpoint, b: Endpoint) => JSON.stringify(a) === JSON.stringify(b);
  const used = (e: Endpoint) => plant.streams.find((s) => s.parent === parent && same(s[side], e)) ?? null;
  const rows: { endpoint: Endpoint; label: string; stream: Stream | null }[] = [];
  if (parent === null) for (const m of plant.materials) if ((m.role === 'raw_material') === (side === 'from')) rows.push({ endpoint: { material: m.id }, label: m.name, stream: used({ material: m.id }) });
  if (parent !== null) for (const s of boundaryStreams(plant, parent)[side === 'from' ? 'entering' : 'leaving']) rows.push({ endpoint: { boundary: s.id }, label: `Stream ${streamName(plant, s)}`, stream: used({ boundary: s.id }) });
  for (const b of childrenOf(plant, parent)) {
    if (b.level !== 'equipment') rows.push({ endpoint: { block: b.id }, label: b.name, stream: null });
    else for (const p of offeredPorts(plant, b)) if (p.direction === (side === 'from' ? 'out' : 'in')) rows.push({ endpoint: { block: b.id, port: p.id }, label: `${b.name} · ${p.label}`, stream: used({ block: b.id, port: p.id }) });
  }
  return rows;
}
