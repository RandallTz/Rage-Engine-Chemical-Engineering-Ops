/** The last result of a plant and the versions that the person keeps to compare, in this browser. They are beside the plant
 *  document, never inside it: `rage.plant-results` v1. A result belongs to the numbers of the plant in `revision`. */
import { createDocumentStore } from '../../../modules/document-store';
import { readPlant, type Plant } from '../document/contract';
import { readPlantResult, type PlantResult } from './contract';

export type Kept = { result: PlantResult; revision: string; finishedAt: number };
export type Version = Kept & { id: string; name: string; plant: Plant };
export type KeptResults = { format: 'rage.plant-results'; version: 1; plant: string; last: Kept | null; versions: Version[] };
export const MOST_VERSIONS = 12;

type Obj = Record<string, unknown>;
const refuse = (reason: string): never => { throw new Error(reason); };
const exact = (value: unknown, keys: string[]): Obj => { const o = value as Obj; if (!o || typeof o !== 'object' || Array.isArray(o) || Object.keys(o).sort().join() !== [...keys].sort().join()) refuse('It has another form.'); return o; };
const readOne = (value: unknown, plant: string, more: string[] = []) => {
  const o = exact(value, ['result', 'revision', 'finishedAt', ...more]);
  if (typeof o.revision !== 'string' || !Number.isFinite(o.finishedAt)) refuse('It has another form.');
  readPlantResult(o.result, plant); return o;
};
export function readKeptResults(value: unknown): KeptResults {
  const o = exact(value, ['format', 'version', 'plant', 'last', 'versions']);
  if (o.format !== 'rage.plant-results' || o.version !== 1 || typeof o.plant !== 'string' || !Array.isArray(o.versions) || o.versions.length > MOST_VERSIONS) refuse('It has another form.');
  const id = o.plant as string, used = new Set<unknown>();
  if (o.last !== null) readOne(o.last, id);
  for (const row of o.versions as unknown[]) {
    const v = readOne(row, id, ['id', 'name', 'plant']);
    if (typeof v.id !== 'string' || typeof v.name !== 'string' || !v.name.trim() || used.has(v.id) || readPlant(v.plant).id !== id) refuse('It has another form.');
    used.add(v.id);
  }
  return value as KeptResults;
}
export const keptStore = createDocumentStore<KeptResults>({ storage: () => window.localStorage, prefix: 'rage.plant-results.v1.', noun: 'result', read: readKeptResults, id: (k) => k.plant, name: (k) => k.plant, limit: 2_000_000 });

const empty = (plant: string): KeptResults => ({ format: 'rage.plant-results', version: 1, plant, last: null, versions: [] });
type Reading = { kept: KeptResults | null; problem: string | null };
let read: { plant: string; raw: string | null; reading: Reading } | null = null;
/** What is kept of a plant. The same object while the browser holds the same text, so a screen can subscribe to it. */
export function readKept(plant: string): Reading {
  let raw: string | null;
  try { raw = keptStore.raw(plant); } catch { return UNAVAILABLE; }
  if (read?.plant === plant && read.raw === raw) return read.reading;
  let reading: Reading;
  try { reading = { kept: raw === null ? empty(plant) : keptStore.load(plant).document, problem: null }; }
  catch { reading = { kept: null, problem: 'The results kept in this browser cannot be read. The plant itself is not affected.' }; }
  read = { plant, raw, reading };
  return reading;
}
const UNAVAILABLE: Reading = { kept: null, problem: 'This browser does not allow the page to keep results.' };
/** Changes what is kept, over the copy that the browser holds now, which another window may have changed. Null, or why it was not kept. */
function change(plant: string, by: (kept: KeptResults) => KeptResults): string | null {
  const { kept, problem } = readKept(plant);
  if (!kept) return problem;
  try { keptStore.save(by(kept), null, true); return null; }
  catch { return 'The browser has no room to keep this result. It is lost when this page is closed. Delete versions or plants that you do not need.'; }
}
export const keepLast = (plant: string, last: Kept) => change(plant, (k) => ({ ...k, last }));
export const keepVersion = (plant: Plant, name: string, kept: Kept): string | null => {
  const held = readKept(plant.id).kept;
  if (held && held.versions.length >= MOST_VERSIONS) return `At most ${MOST_VERSIONS} versions are kept. Delete one first.`;
  return change(plant.id, (k) => ({ ...k, versions: [...k.versions, { ...kept, id: crypto.randomUUID(), name, plant }] }));
};
export const forgetVersion = (plant: string, id: string) => change(plant, (k) => ({ ...k, versions: k.versions.filter((v) => v.id !== id) }));
export const forgetKept = (plant: string) => { try { keptStore.remove(plant); } catch { /* The browser does not let the page write: there was nothing. */ } };
