import {leerModeloComun} from '../../motores/modelo/lector';
import type { HojaMotor } from '../motor/hojasMotor';
import { normalizarHoja } from '../motor/hojasMotor';
import { auditModelDerivation } from './modelDerivationAudit';
import { modelRequest } from './modelRequest';

/** Read, check and store one file. A cancelled or abandoned import never stores a model. */
export async function openModelFile(file: Pick<File, 'size' | 'text'>, signal: AbortSignal, store: (model: HojaMotor) => HojaMotor): Promise<HojaMotor> {
  if (file.size > 5_000_000) throw new Error('The model file exceeds 5 MB.');
  let document: unknown;
  try { document = JSON.parse(await file.text()); } catch { throw new Error('This file is not valid JSON, or it is incomplete. Choose a file saved with Export model.'); }
  signal.throwIfAborted();
  const model = await importModelFile(document, signal);
  signal.throwIfAborted();
  return store(model);
}

/** Import data through the common path, never an example-specific authoring mode. */
export async function importModelFile(value: unknown, signal?: AbortSignal): Promise<HojaMotor> {
  const document = value as { format?: string; version?: number; model?: HojaMotor };
  if (document?.format === 'rage.model-file' && [document.version, document.model?.version].some(version => typeof version === 'number' && version > 1)) throw new Error('This file was saved by a newer version of the program, and this version cannot read it. Update this program, then import the file again.');
  if (!document || document.format !== 'rage.model-file' || document.version !== 1 || !document.model) throw new Error('This is not a Rage model file. Choose a file saved with Export model.');
  const candidate = document.model;
  if (candidate.version !== 1 || typeof candidate.id !== 'string' || typeof candidate.nombre !== 'string' || !candidate.nombre.trim() || !Array.isArray(candidate.historial?.pasos) || !candidate.historial.pasos.length || !Number.isInteger(candidate.historial.activo) || !candidate.historial.pasos[candidate.historial.activo] || !candidate.config || !Array.isArray(candidate.graficas)) throw new Error('Invalid model document.');
  const model = normalizarHoja(structuredClone(candidate));
  if(model.commonModel)leerModeloComun(model.commonModel);
  if (!model.commonModel && auditModelDerivation(model).status === 'needs_review') throw new Error('The imported model needs recorded deductions. Review its operation journals before importing.');
  const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8004'}/modelo/formulation-summary`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(modelRequest(model)), cache: 'no-store', signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(300000)]) : AbortSignal.timeout(300000) });
  const summary = await response.json();
  if (!response.ok || summary?.format !== 'rage.formulation-summary' || summary.version !== 1) throw new Error(summary?.detail?.message ?? 'The Engine rejected the imported formulation.');
  // A copy cannot inherit cached execution, a removal marker or a selected map tied to another ID.
  return { ...model, id: crypto.randomUUID(), actualizada: new Date().toISOString(), removedAt: undefined, archivada: false, transformation: undefined, derivedSelection:undefined, indexedSelection:undefined, flowsheetSelection:undefined, flowsheetStale:false, chartReference:undefined, resultado: undefined, resultadoRef: undefined };
}
