/** The dimensions that the person writes for the drawing of a unit in 3D, in this browser. They are beside the plant document,
 *  never inside it: `rage.plant-drawings` v1. They change no calculation, and nothing of the calculation changes them. */
import { createDocumentStore } from '../../modules/document-store';
import { IDENTITY } from './document/contract';
import type { EquipmentId } from './document/kinds';

/** The shape of `process-equipment-3d` that draws each kind of unit. A kind that is not here has no drawing in 3D yet. */
const TANK = 'stirred-tank', SHELL = 'shell-and-tube-exchanger';
const SHAPES: Partial<Record<EquipmentId, string>> = {
  stirred_reactor: TANK, batch_reactor: TANK, cooker: TANK, heater: TANK, distillation_column: 'distillation-column', heat_exchanger: SHELL, condenser: SHELL, flash_drum: 'flash-drum', valve: 'pipe',
};
export const shapeOf = (kind: string): string | null => (Object.hasOwn(SHAPES, kind) ? SHAPES[kind as EquipmentId]! : null);

/** Only what the person wrote, in metres or as a whole number. What is missing is an example of the shape. */
export type Written = Record<string, number>;
type Drawing = { shape: string; dimensions: Written };
export type PlantDrawings = { format: 'rage.plant-drawings'; version: 1; plant: string; units: Record<string, Drawing> };
type Obj = Record<string, unknown>;
const refuse = (): never => { throw new Error('It has another form.'); };
const exact = (value: unknown, keys: string[]): Obj => { const o = value as Obj; if (!o || typeof o !== 'object' || Array.isArray(o) || Object.keys(o).sort().join() !== [...keys].sort().join()) refuse(); return o; };
const rows = (value: unknown): [string, unknown][] => (value && typeof value === 'object' && !Array.isArray(value) ? Object.entries(value) : refuse());
export function readDrawings(value: unknown): PlantDrawings {
  const o = exact(value, ['format', 'version', 'plant', 'units']);
  if (o.format !== 'rage.plant-drawings' || o.version !== 1 || typeof o.plant !== 'string') refuse();
  for (const [id, row] of rows(o.units)) {
    const d = exact(row, ['shape', 'dimensions']); if (!IDENTITY.test(id) || typeof d.shape !== 'string') refuse();
    for (const [, v] of rows(d.dimensions)) if (typeof v !== 'number' || !Number.isFinite(v)) refuse();
  }
  return value as PlantDrawings;
}
const store = createDocumentStore<PlantDrawings>({ storage: () => window.localStorage, prefix: 'rage.plant-drawings.v1.', noun: 'drawing', read: readDrawings, id: (d) => d.plant, name: (d) => d.plant });
const load = (plant: string): PlantDrawings => (store.raw(plant) === null ? { format: 'rage.plant-drawings', version: 1, plant, units: {} } : store.load(plant).document);

/** What was written for a unit, and why it could not be read, if so. Dimensions of another shape do not count. */
export function readWritten(plant: string, unit: string, shape: string): { written: Written; problem: string | null } {
  try { const { units } = load(plant), own = Object.hasOwn(units, unit) ? units[unit] : null; return { written: own?.shape === shape ? own.dimensions : {}, problem: null }; }
  catch { return { written: {}, problem: 'The dimensions kept in this browser cannot be read, so these are examples. The plant itself is not affected.' }; }
}
/** Keeps the dimensions that changed for a unit, over what the browser holds now: another window may have written the others.
 *  Null takes away all of them. Returns null, or why it was not kept. */
export function keepWritten(plant: string, unit: string, shape: string, changed: Written | null): string | null {
  try {
    const now = load(plant), units = { ...now.units }, own = Object.hasOwn(units, unit) && units[unit].shape === shape ? units[unit].dimensions : {};
    if (changed) units[unit] = { shape, dimensions: { ...own, ...changed } }; else delete units[unit];
    store.save({ ...now, units }, null, true); return null;
  } catch { return 'This browser could not keep the dimensions. They are lost when the drawing is closed.'; }
}
/** The identities of units that were in each plant during this visit. */
const met = new Map<string, Set<string>>();
export function meetUnits(plant: string, units: Iterable<string>) { const all = met.get(plant) ?? new Set<string>(); for (const u of units) all.add(u); met.set(plant, all); }
/** The identities that a new unit does not take: those of deleted units, which Undo can bring back with their dimensions. */
export function takenUnits(plant: string): string[] {
  let written: string[] = []; try { written = Object.keys(load(plant).units); } catch { /* It cannot be read: the drawing says so. */ }
  return [...written, ...(met.get(plant) ?? [])];
}
export const forgetDrawings = (plant: string) => { met.delete(plant); try { store.remove(plant); } catch { /* The browser does not let the page write: there was nothing. */ } };
