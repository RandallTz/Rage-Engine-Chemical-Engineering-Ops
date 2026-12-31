/** A study: the same plant calculated again for several values of one of its data. Each point is a complete calculation of
 *  the Engine; nothing between two points is estimated. */
import { at, type Block, type Plant, type Quantity } from '../document/contract';
import { CONDITIONS, DUTY_OR_TEMPERATURE, QUANTITIES, type ConditionId, type QuantityId } from '../document/kinds';
import type { EngineFinding, PlantResult } from './contract';
import type { Measure } from './displayUnits';
import { numericRevision } from './revision';

/** A datum with a value, of a raw material or of an equipment that has its published unit. */
export type Variable = { id: string; place: string; label: string; quantity: QuantityId; value: Quantity };
const OF_MATERIAL = { amount: 'Amount', temperature: 'Temperature', pressure: 'Pressure' } as const;
export function variables(plant: Plant): Variable[] {
  return [
    ...plant.materials.flatMap((m) => (m.role !== 'raw_material' ? [] : (Object.keys(OF_MATERIAL) as (keyof typeof OF_MATERIAL)[]).flatMap((k) => (m[k] ? [{ id: `material:${m.id}:${k}`, place: m.name, label: OF_MATERIAL[k], quantity: k, value: m[k] }] : [])))),
    ...plant.blocks.flatMap((b) => (b.level !== 'equipment' || !b.template ? [] : (Object.keys(CONDITIONS) as ConditionId[]).flatMap((k) => { const value = at(b.conditions, k); return value ? [{ id: `block:${b.id}:${k}`, place: b.name, label: k === 'temperature' && DUTY_OR_TEMPERATURE.includes(b.kind) ? 'Outlet temperature' : CONDITIONS[k].label, quantity: CONDITIONS[k].quantity, value }] : []; }))),
  ];
}
/** The plant with another number for one datum, in the unit that it already has. */
export function withValue(plant: Plant, id: string, text: string): Plant {
  const [kind, owner, key] = id.split(':'), put = <T extends Record<string, unknown>>(o: T): T => ({ ...o, [key]: { ...(o[key] as Quantity), text } });
  return kind === 'material' ? { ...plant, materials: plant.materials.map((m) => (m.id === owner ? put(m) : m)) } : { ...plant, blocks: plant.blocks.map((b) => (b.id === owner ? { ...b, conditions: put(b.conditions) } : b)) };
}
/** Everything of the plant but that datum: a study is outdated when this changes. */
export const studyRevision = (plant: Plant, id: string) => numericRevision(withValue(plant, id, '0'));
export const LEAST = 2, MOST = 15;
/** Equally spaced values to ask for, both ends included. */
export const spaced = (from: number, to: number, count: number) => Array.from({ length: count }, (_, i) => String(Number((from + ((to - from) * i) / (count - 1)).toPrecision(10))));
export function rangeProblem(from: string, to: string, count: number, quantity: QuantityId): string | null {
  const a = Number(from), b = Number(to);
  if (!from.trim() || !to.trim() || !Number.isFinite(a) || !Number.isFinite(b)) return 'Write the first and the last value.';
  if (a === b) return 'The first and the last value are the same.';
  if (Math.min(a, b) < 0 && quantity !== 'temperature' && quantity !== 'power') return `${QUANTITIES[quantity].label} cannot be negative.`;
  return Number.isInteger(count) && count >= LEAST && count <= MOST ? null : `Choose ${LEAST} to ${MOST} points.`;
}

/** The equipment as it was calculated, from the revision of a result: the plant may have changed since. */
export type Calculated = Pick<Block, 'id' | 'kind' | 'conditions'>[];
export function calculatedBlocks(revision: string | null): Calculated { try { const rows = (JSON.parse(revision ?? '[]') as unknown[])[4]; return Array.isArray(rows) ? rows : []; } catch { return []; } }
/** Whether "this heat gives this temperature" can be said of an equipment: nothing is refused, and the run did not show otherwise. */
export const heatHolds = (e: { failed: boolean; outdated: boolean; findings: Pick<EngineFinding, 'severity'>[]; result: Pick<PlantResult, 'notices'> | null }, block: string) =>
  !e.failed && !e.findings.some((f) => f.severity === 'wrong') && (e.outdated || !e.result?.notices.some((n) => n.code === 'temperature_not_reached' && n.block === block));
/** How an equipment was calculated, saying when its heat was not given but found for a wanted temperature. */
export const calculatedAs = (calculated: Calculated, e: PlantResult['equipment'][number]) => { const b = calculated.find((x) => x.id === e.block); return b?.conditions.temperature && !b.conditions.duty && DUTY_OR_TEMPERATURE.includes(b.kind) ? `${e.calculatedAs}, heat found for its outlet temperature` : e.calculatedAs; };

/** What can be read of a result: `stream:<id>:<measure>`, `equipment:<id>:<measure>`, or a mass fraction `share:<stream>:<substance>`. */
export type Output = { id: string; place: string; label: string; measure: Measure };
export function outputs(plant: Plant, result: PlantResult): Output[] {
  const streamName = (id: string) => { const s = plant.streams.find((x) => x.id === id), end = s && [s.to, s.from].find((e) => 'material' in e); return `Stream ${s?.name ?? id}${end ? `, ${plant.materials.find((m) => m.id === (end as { material: string }).material)?.name}` : ''}`; };
  const drawn = (id: string) => plant.streams.findIndex((s) => s.id === id);
  return [
    ...[...result.streams].sort((a, b) => drawn(a.id) - drawn(b.id)).flatMap((s): Output[] => { const place = streamName(s.id); return [
      { id: `stream:${s.id}:massFlow`, place, label: 'Mass flow', measure: 'massFlow' }, { id: `stream:${s.id}:temperature`, place, label: 'Temperature', measure: 'temperature' }, { id: `stream:${s.id}:vapourFraction`, place, label: 'Vapour fraction', measure: 'fraction' },
      ...s.substances.map((x): Output => ({ id: `share:${s.id}:${x.substance}`, place, label: `Mass fraction of ${plant.substances.find((y) => y.id === x.substance)?.name ?? x.substance}`, measure: 'fraction' }))]; }),
    ...result.equipment.flatMap((e): Output[] => { const place = plant.blocks.find((b) => b.id === e.block)?.name ?? e.block; return [
      { id: `equipment:${e.block}:temperature`, place, label: 'Temperature', measure: 'temperature' }, { id: `equipment:${e.block}:heat`, place, label: 'Heat received', measure: 'heat' }, { id: `equipment:${e.block}:liquidVolume`, place, label: 'Liquid volume', measure: 'volume' }]; }),
  ];
}
/** The value in SI, or null when the Engine does not know it. */
export function readOutput(result: PlantResult, id: string): number | null {
  const [kind, owner, key] = id.split(':');
  if (kind === 'equipment') { const e = result.equipment.find((x) => x.block === owner); return e ? e[key as 'temperature' | 'heat' | 'liquidVolume'] ?? null : null; }
  const s = result.streams.find((x) => x.id === owner);
  return !s ? null : kind === 'share' ? s.substances.find((x) => x.substance === key)?.massFraction ?? null : s[key as 'massFlow' | 'temperature' | 'vapourFraction'] ?? null;
}

export type StudyPoint = { text: string; result: PlantResult | null; problem: string | null; finishedAt: number };
export type Study = { variable: Variable; revision: string; texts: string[]; points: StudyPoint[]; status: 'running' | 'done' | 'stopped'; problem: string | null };
/** Calculates the points in order. A point that the Engine refuses keeps its reason and the study goes on; without a service it stops. */
export async function runStudy(plant: Plant, variable: Variable, texts: string[], calculate: (plant: Plant, signal: AbortSignal) => Promise<PlantResult>, describe: (error: unknown, plant: Plant) => { message: string; code: string | null; findings: { severity: string; message: string }[] }, signal: AbortSignal, report: (study: Study) => void): Promise<void> {
  let study: Study = { variable, revision: studyRevision(plant, variable.id), texts, points: [], status: 'running', problem: null };
  report(study);
  for (const text of texts) {
    const changed = withValue(plant, variable.id, text); let point: StudyPoint;
    try { point = { text, result: await calculate(changed, signal), problem: null, finishedAt: Date.now() }; }
    catch (error) {
      if (signal.aborted) break;
      const said = describe(error, changed);
      if (said.code === 'offline' || said.code === 'service_outdated') { report({ ...study, status: 'stopped', problem: said.message }); return; }
      point = { text, result: null, problem: said.findings.find((f) => f.severity !== 'note')?.message ?? said.message, finishedAt: Date.now() };
    }
    if (signal.aborted) break;
    study = { ...study, points: [...study.points, point] }; report(study);
  }
  report({ ...study, status: signal.aborted ? 'stopped' : 'done' });
}
