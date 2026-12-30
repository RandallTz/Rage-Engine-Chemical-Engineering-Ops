/** Requests of a plant to the Engine. The solution uses the flowsheet client of the Engine as it is; nothing is calculated here. */
import { applyFlowsheet, prepareFlowsheet, solveFlowsheet } from '../../models/flowsheetLifecycle';
import type { HojaMotor } from '../../motor/hojasMotor';
import { ModelDiagnosticError, responseError } from '../../../motores/modelo/assessment';
import type { Plant } from '../document/contract';
import { readPlantCalculation, readPlantResult, type PlantCalculation, type PlantResult } from './contract';

/** `checking`: what is missing; `preparing`: the units are assembled; `solving`: the equations are solved; `reading`: the result is put in the terms of the plant. */
export type RunPhase = 'checking' | 'preparing' | 'solving' | 'reading';
export class PlantNotReady extends Error {
  constructor(public calculation: PlantCalculation) { super('The plant is not complete: see what is missing.'); this.name = 'PlantNotReady'; }
}
async function post(path: string, body: unknown, signal: AbortSignal): Promise<unknown> {
  const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8004'}/plants/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), cache: 'no-store', signal });
  const value = await response.json();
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
  const result = await solveFlowsheet(prepared, signal);
  report('reading');
  return readPlantResult(await post('result', { plant, result }, signal), plant.id);
}

export type EngineError = { message: string; block: string | null; code: string | null; findings: PlantCalculation['findings'] };
/** An error in words for the person, on the equipment that the Engine names, when it names one. */
export function describeError(error: unknown, plant: Plant): EngineError {
  if (error instanceof PlantNotReady) return { message: error.message, block: null, code: 'plant_not_ready', findings: error.calculation.findings };
  if (error instanceof ModelDiagnosticError) {
    const row = (error.diagnostics[0] ?? {}) as Record<string, unknown>, premise = (row.premise ?? {}) as Record<string, unknown>;
    const block = plant.blocks.find((b) => b.id === (row.instanceId ?? premise.instanceId)) ?? plant.blocks.find((b) => b.level === 'equipment' && error.message.includes(`Instance ${b.id}:`));
    return { message: block ? error.message.replaceAll(`Instance ${block.id}`, block.name) : error.message, block: block?.id ?? null, code: error.code ?? (typeof row.code === 'string' ? row.code : null), findings: [] };
  }
  const offline = error instanceof TypeError || (error instanceof DOMException && error.name === 'TimeoutError');
  return { message: offline ? 'The Engine does not answer. Check that its service is running and try again.' : error instanceof Error ? error.message : 'The calculation failed.', block: null, code: offline ? 'offline' : null, findings: [] };
}
