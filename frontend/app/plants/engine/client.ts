/** Requests of a plant to the Engine. The solution uses the flowsheet client of the Engine as it is; nothing is calculated here. */
import { applyFlowsheet, prepareFlowsheet, solveFlowsheet } from '../../models/flowsheetLifecycle';
import type { HojaMotor } from '../../motor/hojasMotor';
import { ModelDiagnosticError, responseError } from '../../../motores/modelo/assessment';
import type { Plant } from '../document/contract';
import { equipmentFlowsheet } from '../document/flowsheet';
import { readPlantCalculation, readPlantResult, type PlantCalculation, type PlantResult } from './contract';

/** `checking`: what is missing; `preparing`: the units are assembled; `solving`: the equations are solved; `reading`: the result is put in the terms of the plant. */
export type RunPhase = 'checking' | 'preparing' | 'solving' | 'reading';
export class PlantNotReady extends Error {
  constructor(public calculation: PlantCalculation) { super('The plant is not complete: see what is missing.'); this.name = 'PlantNotReady'; }
}
async function post(path: string, body: unknown, signal: AbortSignal): Promise<unknown> {
  const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8004'}/plants/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), cache: 'no-store', signal });
  if (response.status === 404) throw new ModelDiagnosticError('The calculation service is older than this screen and cannot calculate plants. Update or restart it, then try again.', 404, { code: 'service_outdated' });
  const value = await response.json().catch((error) => { throw error instanceof SyntaxError ? new Error('The calculation service gave an answer that this screen cannot read. The two may have different versions.') : error; });
  if (!response.ok) throw responseError(value, response.status, 'The Engine rejected this plant.');
  return value;
}
export const requestCalculation = async (plant: Plant, signal: AbortSignal): Promise<PlantCalculation> => readPlantCalculation(await post('calculation', { plant }, signal), plant.id);

/** Steady calculation of the plant. It throws PlantNotReady when something is missing, and a located error when the Engine refuses. */
export async function calculatePlant(plant: Plant, signal: AbortSignal, report: (phase: RunPhase) => void): Promise<PlantResult> {
  report('checking');
  const calculation = await requestCalculation(plant, signal);
  if (!calculation.ready || !calculation.model) throw new PlantNotReady(calculation);
  // The flowsheet client reads three fields of a saved model; a plant is never stored as one.
  const model = { id: calculation.model.id, nombre: calculation.model.nombre, commonModel: calculation.model } as unknown as HojaMotor;
  report('preparing');
  const prepared = applyFlowsheet(model, await prepareFlowsheet(model, 'steady', signal));
  report('solving');
  const result = await solveFlowsheet(prepared, signal, calculation.start ?? undefined);
  report('reading');
  return readPlantResult(await post('result', { plant, result }, signal), plant.id);
}

/** The place of an Engine path in the drawing: `flowsheet.connections.v`, `flowsheet.connections[0].to`, `flowsheet.instances[1].data`.
 *  A connection and a boundary of the flowsheet have the id of the outermost stream; an instance has that of its equipment. */
export function placeOf(path: unknown, plant: Plant): { block: string | null; stream: string | null } {
  const found = typeof path === 'string' ? /^flowsheet\.(instances|connections|exposures)(?:\[(\d+)\]|\.(.+))/.exec(path) : null, none = { block: null, stream: null };
  if (!found) return none;
  const [, list, index, rest] = found, drawn = index === undefined ? null : equipmentFlowsheet(plant);
  const named = (rows: { id: string }[]) => (rest === undefined ? null : rows.filter((r) => rest === r.id || rest.startsWith(`${r.id}.`)).sort((a, b) => b.id.length - a.id.length)[0]?.id ?? null);
  if (list === 'instances') return { ...none, block: drawn ? drawn.instances[Number(index)]?.id ?? null : named(plant.blocks) };
  // The Engine adds the heat of each unit to the boundaries, so only a connection can be found by its position.
  return { ...none, stream: drawn ? (list === 'connections' ? drawn.connections[Number(index)]?.id ?? null : null) : named(plant.streams) };
}
/** An answer only for the plant that it names; the answer about another plant is never shown. */
export const answerFor = <T extends { plant: string }>(answer: T | null | undefined, plant: Plant): T | null => (answer?.plant === plant.id ? answer : null);

export type EngineError = { message: string; block: string | null; stream: string | null; code: string | null; findings: PlantCalculation['findings'] };
/** An error in words for the person, on the equipment that the Engine names, when it names one. */
export function describeError(error: unknown, plant: Plant): EngineError {
  if (error instanceof PlantNotReady) return { message: error.message, block: null, stream: null, code: 'plant_not_ready', findings: error.calculation.findings };
  if (error instanceof ModelDiagnosticError) {
    const row = (error.diagnostics[0] ?? {}) as Record<string, unknown>, premise = (row.premise ?? {}) as Record<string, unknown>;
    // The units inside a column are named by its position among the columns of the plant.
    const instance = String(row.instanceId ?? premise.instanceId ?? /Instance (column-\d+-[\w-]+)/.exec(error.message)?.[1] ?? ''), inner = /^column-(\d+)-/.exec(instance);
    const block = plant.blocks.find((b) => b.id === instance) ?? (inner ? plant.blocks.filter((b) => b.level === 'equipment' && b.kind === 'distillation_column')[Number(inner[1]) - 1] : undefined) ?? plant.blocks.find((b) => b.level === 'equipment' && error.message.includes(`Instance ${b.id}:`));
    const places = [row.path, error.path].map((path) => placeOf(path, plant)), at = block?.id ?? places.find((x) => x.block)?.block ?? null;
    return { message: block ? error.message.replaceAll(`Instance ${inner ? instance : block.id}`, block.name) : error.message, block: at, stream: at ? null : places.find((x) => x.stream)?.stream ?? null, code: error.code ?? (typeof row.code === 'string' ? row.code : null), findings: [] };
  }
  const offline = error instanceof TypeError || (error instanceof DOMException && error.name === 'TimeoutError');
  return { message: offline ? 'The calculation service does not answer. Check that it is running and try again.' : error instanceof Error ? error.message : 'The calculation failed.', block: null, stream: null, code: offline ? 'offline' : null, findings: [] };
}
