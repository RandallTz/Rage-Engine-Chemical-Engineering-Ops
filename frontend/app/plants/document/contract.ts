/** Strict reader of the plant document, `rage.plant` v1 (docs/contracts/plant-document.md).
 *
 * The reader admits structure only: identities, levels, endpoints and finite numbers. An incomplete plant is a valid
 * document; `checks.ts` lists what is missing. Units are kept as written and interpreted only by the units service.
 */
import {
  CONDITIONS, EQUIPMENT, LEVELS, STATES, conditionsOf, equipmentPorts, kindsOf,
  type ConditionId, type Level, type MaterialState, type Port,
} from './kinds';

/** A number exactly as the user typed it, with its unit. */
export type Quantity = { text: string; unit: string };
export type Substance = { id: string; name: string; cas: string | null };
export type PropertyPackage = { id: string; version: string };
export type Composition = { basis: 'mass' | 'mole'; fractions: Record<string, Quantity> };
/** A raw material enters the plant; a product (wanted or not) leaves it. */
export type RawMaterial = {
  id: string; role: 'raw_material'; name: string; state: MaterialState | null; composition: Composition;
  temperature: Quantity | null; pressure: Quantity | null; amount: Quantity | null; pieceSize: Quantity | null;
};
export type Product = { id: string; role: 'product'; name: string };
export type Material = RawMaterial | Product;

export type Declaration =
  | { id: string; kind: 'yield'; product: string | null; reference: string | null; basis: 'mass' | 'mole'; value: Quantity | null; source: string }
  | { id: string; kind: 'recovery'; substance: string | null; stream: string | null; value: Quantity | null; source: string }
  | { id: string; kind: 'energy_use'; value: Quantity | null; source: string };
/** Assumed: the behaviour is declared data. Calculated: it comes from the equipment, never from this document; what was
 *  declared before is kept, without any use, in case the block is assumed again. */
export type Basis = { type: 'assumed'; declarations: Declaration[] } | { type: 'calculated'; declarations?: Declaration[] };
export type TemplateReference = { id: string; version: string; fingerprint: string };
export type Block = {
  id: string; level: Level; parent: string | null; kind: string; name: string; basis: Basis;
  conditions: Partial<Record<ConditionId, Quantity>>; template: TemplateReference | null;
};

/** `material` exists only at plant level; `boundary` names the stream of the level above that crosses into this level. */
export type Endpoint = { material: string } | { block: string } | { block: string; port: string } | { boundary: string };
/** `name` is null exactly when the stream continues a boundary stream: it is the same stream and has its name. */
export type Stream = { id: string; parent: string | null; name: string | null; from: Endpoint; to: Endpoint };
export type Plant = {
  format: 'rage.plant'; version: 1; id: string; name: string;
  substances: Substance[]; propertyPackage: PropertyPackage | null;
  materials: Material[]; blocks: Block[]; streams: Stream[];
  /** Presentation only. Keys: a block, a material, `stream@block` for a boundary stream drawn inside that block, or `block@*`
   *  and `material@*` for the drawing of all the equipment. */
  layout: Record<string, [number, number]>;
};

export class PlantError extends Error {
  constructor(public code: string, public path: string, public reason: string) { super(`${path}: ${reason}`); this.name = 'PlantError'; }
}
const fail = (code: string, path: string, reason: string): never => { throw new PlantError(code, path, reason); };
type Obj = Record<string, unknown>;
/** Reads an object keyed by identities. An identity can be "constructor", which every object inherits. */
export const at = <T>(rows: Readonly<Record<string, T>>, key: string): T | undefined => (Object.hasOwn(rows, key) ? rows[key] : undefined);
const isObject = (v: unknown): v is Obj => !!v && typeof v === 'object' && !Array.isArray(v);
/** Same identity and number grammar as rage.flowsheet, so an equipment id is a valid instance id. */
export const IDENTITY = /^[A-Za-z][A-Za-z0-9_-]{0,63}$/;
export const NUMBER = /^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/;
export const LIMITS = { name: 80, source: 400, unit: 40, blocks: 500, streams: 1500, materials: 60, substances: 60, declarations: 20 } as const;

function exact(value: unknown, path: string, fields: string[]): Obj {
  if (!isObject(value)) fail('plant_invalid', path, 'Expected an object.');
  const o = value as Obj, wrong = [...fields.filter((k) => !Object.hasOwn(o, k)), ...Object.keys(o).filter((k) => !fields.includes(k))];
  if (wrong.length) fail('plant_invalid', path, `Unknown or missing fields: ${wrong.join(', ')}.`);
  return o;
}
function list(value: unknown, path: string, max: number): unknown[] {
  if (!Array.isArray(value)) fail('plant_invalid', path, 'Expected a list.');
  if ((value as unknown[]).length > max) fail('plant_too_large', path, `At most ${max} entries are admitted.`);
  return value as unknown[];
}
function text(value: unknown, path: string, max: number, empty = false): string {
  if (typeof value !== 'string' || value.length > max || (!empty && !value.trim())) fail('plant_invalid_text', path, `Expected ${empty ? '' : 'non-empty '}text of at most ${max} characters.`);
  return value as string;
}
function identity(value: unknown, path: string, used: Set<string>): string {
  if (typeof value !== 'string' || !IDENTITY.test(value)) fail('plant_invalid_identity', path, 'Expected a letter followed by letters, digits, "_" or "-" (64 at most).');
  if (used.has(value as string)) fail('plant_duplicate_identity', path, `The identity ${value} is used twice.`);
  used.add(value as string);
  return value as string;
}
export function readQuantity(value: unknown, path: string): Quantity {
  const q = exact(value, path, ['text', 'unit']);
  if (typeof q.text !== 'string' || !NUMBER.test(q.text) || !Number.isFinite(Number(q.text))) fail('plant_invalid_number', `${path}.text`, 'Expected a finite number.');
  text(q.unit, `${path}.unit`, LIMITS.unit);
  return q as Quantity;
}
/** Amounts, pressures and sizes cannot be negative in any unit of the service, whose scales for them have no offset. */
const notNegative = (q: Quantity | null, path: string) => { if (q && Number(q.text) < 0) fail('plant_negative', `${path}.text`, 'Expected a value that is not negative.'); };
const optional = (value: unknown, path: string) => (value === null ? null : readQuantity(value, path));
const oneOf = (value: unknown, options: readonly string[], path: string) => { if (typeof value !== 'string' || !options.includes(value)) fail('plant_unknown_kind', path, `Expected one of: ${options.join(', ')}.`); };

function readDeclaration(value: unknown, path: string, used: Set<string>, substances: Set<string>, leaving: Set<string>) {
  if (!isObject(value)) fail('plant_invalid', path, 'Expected an object.');
  const kind = (value as Obj).kind;
  oneOf(kind, ['yield', 'recovery', 'energy_use'], `${path}.kind`);
  const d = exact(value, path, ['id', 'kind', ...(kind === 'yield' ? ['product', 'reference', 'basis'] : kind === 'recovery' ? ['substance', 'stream'] : []), 'value', 'source']);
  identity(d.id, `${path}.id`, used);
  for (const key of ['product', 'reference', 'substance']) if (Object.hasOwn(d, key) && d[key] !== null && !substances.has(d[key] as string)) fail('plant_unknown_substance', `${path}.${key}`, 'The substance is not in this plant.');
  if (kind === 'yield') oneOf(d.basis, ['mass', 'mole'], `${path}.basis`);
  if (kind === 'recovery' && d.stream !== null && !leaving.has(d.stream as string)) fail('plant_unknown_stream', `${path}.stream`, 'A recovery names a stream that leaves this block.');
  notNegative(optional(d.value, `${path}.value`), `${path}.value`);
  text(d.source, `${path}.source`, LIMITS.source, true);
}

const LEVEL_OF_PARENT: Record<string, Level> = { plant: 'stage', stage: 'operation', operation: 'equipment' };
export const levelInside = (parent: Block | null): Level | null => LEVEL_OF_PARENT[parent ? parent.level : 'plant'] ?? null;

/** Returns the same value, typed, or throws a located PlantError. */
export function readPlant(value: unknown): Plant {
  const r = exact(value, 'plant', ['format', 'version', 'id', 'name', 'substances', 'propertyPackage', 'materials', 'blocks', 'streams', 'layout']);
  if (r.format !== 'rage.plant' || r.version !== 1) fail('plant_version', 'plant.version', 'Expected a plant file, rage.plant version 1.');
  const used = new Set<string>();
  identity(r.id, 'plant.id', used);
  text(r.name, 'plant.name', LIMITS.name);

  const substances = new Set<string>(), registered = new Set<string>();
  list(r.substances, 'substances', LIMITS.substances).forEach((row, i) => {
    const path = `substances[${i}]`, s = exact(row, path, ['id', 'name', 'cas']);
    substances.add(identity(s.id, `${path}.id`, used)); text(s.name, `${path}.name`, LIMITS.name);
    if (s.cas !== null) {
      if (typeof s.cas !== 'string' || !/^[0-9]{2,7}-[0-9]{2}-[0-9]$/.test(s.cas)) fail('plant_invalid_cas', `${path}.cas`, 'Expected a CAS number, or null for a material without property data.');
      if (registered.has(s.cas as string)) fail('plant_duplicate_substance', `${path}.cas`, 'The same substance is listed twice.');
      registered.add(s.cas as string);
    }
  });
  if (r.propertyPackage !== null) { const p = exact(r.propertyPackage, 'propertyPackage', ['id', 'version']); text(p.id, 'propertyPackage.id', LIMITS.name); text(p.version, 'propertyPackage.version', LIMITS.name); }

  const materials = new Map<string, Material>();
  list(r.materials, 'materials', LIMITS.materials).forEach((row, i) => {
    const path = `materials[${i}]`;
    if (!isObject(row)) fail('plant_invalid', path, 'Expected an object.');
    const role = (row as Obj).role; oneOf(role, ['raw_material', 'product'], `${path}.role`);
    const m = exact(row, path, role === 'product' ? ['id', 'role', 'name'] : ['id', 'role', 'name', 'state', 'composition', 'temperature', 'pressure', 'amount', 'pieceSize']);
    identity(m.id, `${path}.id`, used); text(m.name, `${path}.name`, LIMITS.name);
    if (role === 'raw_material') {
      if (m.state !== null) oneOf(m.state, Object.keys(STATES), `${path}.state`);
      const c = exact(m.composition, `${path}.composition`, ['basis', 'fractions']); oneOf(c.basis, ['mass', 'mole'], `${path}.composition.basis`);
      if (!isObject(c.fractions)) fail('plant_invalid', `${path}.composition.fractions`, 'Expected an object keyed by substance.');
      for (const [key, q] of Object.entries(c.fractions as Obj)) {
        const where = `${path}.composition.fractions.${key}`;
        if (!substances.has(key)) fail('plant_unknown_substance', where, 'The substance is not in this plant.');
        notNegative(readQuantity(q, where), where);
      }
      optional(m.temperature, `${path}.temperature`);
      for (const key of ['pressure', 'amount', 'pieceSize'] as const) notNegative(optional(m[key], `${path}.${key}`), `${path}.${key}`);
      if (m.pieceSize !== null && m.state !== 'solid' && m.state !== 'mixed') fail('plant_piece_size', `${path}.pieceSize`, 'Only a solid or mixed raw material has a piece size.');
    }
    materials.set(m.id as string, m as unknown as Material);
  });

  const blocks = new Map<string, Block>(), rows = list(r.blocks, 'blocks', LIMITS.blocks);
  rows.forEach((row, i) => {
    const path = `blocks[${i}]`, b = exact(row, path, ['id', 'level', 'parent', 'kind', 'name', 'basis', 'conditions', 'template']);
    identity(b.id, `${path}.id`, used); oneOf(b.level, LEVELS, `${path}.level`); text(b.name, `${path}.name`, LIMITS.name);
    const parent = b.parent === null ? null : blocks.get(b.parent as string);
    if (parent === undefined) fail('plant_unknown_parent', `${path}.parent`, 'The parent block must exist and come before its contents.');
    if (levelInside(parent!) !== b.level) fail('plant_level', `${path}.level`, 'A plant contains stages, a stage contains operations and an operation contains equipment.');
    oneOf(b.kind, Object.keys(kindsOf(b.level as Level)), `${path}.kind`);
    if (!isObject(b.conditions)) fail('plant_invalid', `${path}.conditions`, 'Expected an object keyed by condition.');
    const admitted = conditionsOf(b.level as Level, b.kind as string) as readonly string[];
    for (const [key, q] of Object.entries(b.conditions as Obj)) {
      const where = `${path}.conditions.${key}`;
      if (!Object.hasOwn(CONDITIONS, key) || !admitted.includes(key)) fail('plant_unknown_condition', where, 'This kind of block does not have this condition.');
      const quantity = readQuantity(q, where);
      if (key !== 'temperature' && key !== 'duty' && key !== 'power') notNegative(quantity, where);
    }
    if (b.template !== null) {
      if (b.level !== 'equipment') fail('plant_template', `${path}.template`, 'Only equipment has a template.');
      const t = exact(b.template, `${path}.template`, ['id', 'version', 'fingerprint']);
      for (const key of ['id', 'version', 'fingerprint']) text(t[key], `${path}.template.${key}`, 200);
    }
    blocks.set(b.id as string, b as unknown as Block);
  });

  // Streams, from the plant inwards: a boundary stream must exist and be read before it is continued.
  const streams = new Map<string, Stream>(), bound = new Map<string, string>(), leaving = new Map<string, Set<string>>();
  const streamIds = new Set<string>();
  list(r.streams, 'streams', LIMITS.streams).forEach((row, i) => {
    const path = `streams[${i}]`, s = exact(row, path, ['id', 'parent', 'name', 'from', 'to']) as unknown as Stream;
    identity(s.id, `${path}.id`, used); streamIds.add(s.id);
    const parent = s.parent === null ? null : blocks.get(s.parent as string);
    if (parent === undefined) fail('plant_unknown_parent', `${path}.parent`, 'The stream belongs to a block that does not exist.');
    const inside = levelInside(parent!); if (!inside) fail('plant_level', `${path}.parent`, 'Equipment has no streams inside.');
    const take = (key: string, where: string) => { if (bound.has(key)) fail('plant_connection_reused', where, `Already used by the stream ${bound.get(key)}.`); bound.set(key, s.id); };
    const end = (side: 'from' | 'to'): { kind: Port['kind']; boundary: boolean; block?: string } => {
      const where = `${path}.${side}`, e = s[side] as unknown;
      if (!isObject(e)) fail('plant_invalid', where, 'Expected an endpoint.');
      const p = e as Obj;
      if (Object.hasOwn(p, 'material')) {
        exact(p, where, ['material']);
        const m = parent === null ? materials.get(p.material as string) : undefined;
        if (!m) fail('plant_unknown_material', where, 'Raw materials and products connect only to the stages of the plant.');
        if ((m!.role === 'raw_material') !== (side === 'from')) fail('plant_direction', where, 'A raw material enters the plant and a product leaves it.');
        take(`material:${p.material}`, where); return { kind: 'material', boundary: true };
      }
      if (Object.hasOwn(p, 'boundary')) {
        exact(p, where, ['boundary']);
        const outer = streams.get(p.boundary as string);
        const crossing = outer && (side === 'from' ? outer.to : outer.from);
        if (!parent || !crossing || outer!.parent !== parent.parent || !('block' in crossing) || crossing.block !== parent.id) fail('plant_unknown_boundary', where, `The stream does not ${side === 'from' ? 'enter' : 'leave'} this block, or it is listed later.`);
        take(`${side}:${p.boundary}`, where); return { kind: 'material', boundary: true };
      }
      const equipment = inside === 'equipment'; exact(p, where, equipment ? ['block', 'port'] : ['block']);
      const block = blocks.get(p.block as string);
      if (!block || block.parent !== s.parent) fail('plant_unknown_block', where, 'The stream joins blocks of its own level.');
      if (!equipment) return { kind: 'material', boundary: false, block: block!.id };
      const port = equipmentPorts(block!.kind).find((x) => x.id === p.port);
      if (!port) fail('plant_unknown_port', `${where}.port`, `${EQUIPMENT[block!.kind as keyof typeof EQUIPMENT].label} has no such connection point.`);
      if (port!.direction !== (side === 'from' ? 'out' : 'in')) fail('plant_direction', `${where}.port`, `Expected an ${side === 'from' ? 'outlet' : 'inlet'}.`);
      take(`port:${p.block}:${p.port}`, where); return { kind: port!.kind, boundary: false, block: block!.id };
    };
    const a = end('from'), b = end('to');
    if (a.boundary && b.boundary) fail('plant_no_block', path, 'A stream touches at least one block of its level.');
    if (a.block && a.block === b.block) fail('plant_self_connection', path, 'A stream joins two different blocks.');
    if (a.kind !== b.kind) fail('plant_port_kind', path, 'Material, heat and work connect only to their own kind.');
    const continues = 'boundary' in s.from || 'boundary' in s.to;
    if (continues ? s.name !== null : s.name === null) fail('plant_stream_name', `${path}.name`, 'A stream that continues a boundary stream has no name of its own; any other stream has one.');
    if (s.name !== null) text(s.name, `${path}.name`, LIMITS.name);
    if (a.block) leaving.set(a.block, (leaving.get(a.block) ?? new Set()).add(s.id));
    streams.set(s.id, s);
  });

  rows.forEach((row, i) => {
    const path = `blocks[${i}].basis`, b = row as Block;
    if (!isObject(b.basis)) fail('plant_invalid', path, 'Expected an object.');
    oneOf(b.basis.type, ['assumed', 'calculated'], `${path}.type`);
    const declares = b.basis.type === 'assumed' || Object.hasOwn(b.basis, 'declarations');
    exact(b.basis, path, declares ? ['type', 'declarations'] : ['type']);
    if (declares) list(b.basis.declarations, `${path}.declarations`, LIMITS.declarations).forEach((d, k) => readDeclaration(d, `${path}.declarations[${k}]`, used, substances, leaving.get(b.id) ?? new Set()));
  });

  if (!isObject(r.layout)) fail('plant_invalid', 'layout', 'Expected an object keyed by drawing element.');
  // Positions are only presentation: one that this version does not know, or that belongs to nothing, is left out and the plant opens.
  const unknown = new Set<string>();
  for (const [key, point] of Object.entries(r.layout as Obj)) {
    const [name, inside, ...more] = key.split('@');
    if (more.length || (inside === undefined || inside === '*' ? !blocks.has(name) && !materials.has(name) : !streamIds.has(name) || !blocks.has(inside))) { unknown.add(key); continue; }
    if (!Array.isArray(point) || point.length !== 2 || point.some((x) => typeof x !== 'number' || !Number.isFinite(x))) fail('plant_layout', `layout.${key}`, 'Expected a finite [x, y] position.');
  }
  return unknown.size ? { ...value as Plant, layout: Object.fromEntries(Object.entries((value as Plant).layout).filter(([key]) => !unknown.has(key))) } : value as Plant;
}
