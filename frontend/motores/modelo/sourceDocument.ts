import type { Documento } from '../../app/adimensionalizacion/contrato';
import type { ModeloComun } from './contrato';

/** POST /modelo/source-document: the balance equations Python derives from the recorded assumptions, with named parameters. */
export type SourceDocument = {
  format: 'rage.source-document'; version: 1; modelId: string; mathematical: Documento['modelo'];
  values: Record<string, { valor: string; unidad: string }>; descriptions: Record<string, string>;
  states: { componentId: number; fieldId: string }[];
  /** Conditions that stop a run, applied by the server when it executes a scaled selection. */
  constraints: unknown[];
};
export type SourceTransport = (model: ModeloComun, signal?: AbortSignal) => Promise<unknown>;

const http: SourceTransport = async (modelo, signal) => {
  const limit = AbortSignal.timeout(60000);
  let response: Response;
  try {
    response = await fetch(`${process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8004'}/modelo/source-document`, { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ modelo }), cache: 'no-store', signal: signal ? AbortSignal.any([signal, limit]) : limit });
  } catch (error) { throw new Error(`The Engine service is not available (${(error as Error).message}).`); }
  const body = await response.json().catch(() => null);
  if (response.ok) return body;
  const detail = body?.detail;
  throw new Error(typeof detail?.message === 'string' ? detail.message : `The source equations could not be derived (HTTP ${response.status}).`);
};

export function readSourceDocument(value: unknown, modelId: string): SourceDocument {
  const document = value as SourceDocument | null;
  if (!document || document.format !== 'rage.source-document' || document.version !== 1) throw new Error('Expected rage.source-document version 1.');
  if (document.modelId !== modelId || document.mathematical?.id !== `model-equations-${modelId}`) throw new Error('The source equations belong to another model.');
  const fields = Array.isArray(document.mathematical.simbolos) ? document.mathematical.simbolos.filter(symbol => symbol.rol === 'campo').map(symbol => symbol.id) : [];
  if (!fields.length || !Array.isArray(document.states) || document.states.length !== fields.length || document.states.some(state => !fields.includes(state.fieldId))
    || document.mathematical.ecuaciones?.length !== fields.length) throw new Error('The source equations do not cover every retained state.');
  return document;
}

export async function requestSourceDocument(model: ModeloComun, signal?: AbortSignal, transport: SourceTransport = http): Promise<SourceDocument> {
  return readSourceDocument(await transport(model, signal), model.id);
}
