/** Persist choices, not trusted scientific output. Python regenerates the equations. */
import type { HojaMotor } from '../motor/hojasMotor';
import type { ConfigAdimensionalizacion } from '../../motores/modelo/contrato';
import type { Documento } from '../adimensionalizacion/contrato';
import type { FormulacionNucleo, RespuestaNucleo } from '../adimensionalizacion/contratoNucleo';
import { importarHojaMotor } from '../adimensionalizacion/desdeMotor';
import { transformationSourceSignature } from '../motor/modeloHojaMotor';
import { balanceEngineState, modeloBalancesDesdeHoja } from '../../motores/modelo/desdeHojaBalances';
import { requestSourceDocument, type SourceTransport } from '../../motores/modelo/sourceDocument';
import { leerModeloComun } from '../../motores/modelo/lector';

export type TransformationSelection = {
  version: 1; sourceSignature: string; label: string;
  config: ConfigAdimensionalizacion & { execution: NonNullable<ConfigAdimensionalizacion['execution']> };
};

/** The document Transform analyses. Python derives the equations from the recorded assumptions; a failure is
 * reported, never replaced by browser equations. 1D fields still use the browser writer (spatial work is deferred). */
export async function transformationDocument(model: HojaMotor, signal?: AbortSignal, transport?: SourceTransport): Promise<Documento> {
  const identity = { id: `model-transform-${model.id}`, nombre: model.nombre };
  if (!balanceEngineState(model)) {
    const { documento } = importarHojaMotor(model);
    return { ...documento, ...identity, modelo: { ...documento.modelo, id: `model-equations-${model.id}` } };
  }
  const { mathematical } = await requestSourceDocument(modeloBalancesDesdeHoja(model), signal, transport);
  const variables = mathematical.simbolos.filter(symbol => symbol.rol !== 'parametro' && symbol.rol !== 'constante');
  return { formato: 'adimensionalizacion', version: 2, ...identity, modelo: mathematical, activaId: 'forma-1',
    formas: [{ id: 'forma-1', nombre: 'Forma 1', padreId: null, modeloRevision: mathematical.revision, presentacion: 'factorizada', objetivos: [], transformaciones: [],
      escalas: variables.map(symbol => ({ simboloId: symbol.id, transformar: true, nuevoNombre: `${symbol.id}_ad`, dimension: symbol.dimension, valor: { tipo: 'libre' as const } })) }] };
}

export function selectFormulation(model: HojaMotor, response: RespuestaNucleo, formulation: FormulacionNucleo,
  label: string, freeScales: NonNullable<ConfigAdimensionalizacion['execution']>['freeScales']): TransformationSelection {
  if (!response.formaBase || !formulation.objetivosAplicados || formulation.equivalencia.estado !== 'demostrada') throw new Error('This formulation has no executable selection record. Calculate it again.');
  return { version: 1, sourceSignature: transformationSourceSignature(model), label,
    config: { version: 2, formas: [structuredClone(response.formaBase)], activaId: response.formaBase.id,
      execution: { version: 1, objectives: [...formulation.objetivosAplicados], freeScales } } };
}

export function selectedTransformedModel(model: HojaMotor) {
  const selection = model.transformation;
  if (!selection || selection.version !== 1 || selection.sourceSignature !== transformationSourceSignature(model)) throw new Error('The selected transformation is outdated. Recalculate it in Transform or explicitly use the physical formulation.');
  if (model.redTermodinamica || model.ensamblaje) throw new Error('Scaling execution for coupled volumes is not connected yet.');
  if (!balanceEngineState(model)) throw new Error('Scaled spatial execution is not connected to the finite-volume solver yet. Use the physical formulation with the mesh in Transform.');
  const common = modeloBalancesDesdeHoja(model);
  // The Solve reader names its states with the browser document, which has no mean-density closure yet.
  if (common.volumenes[0].densidadDatoId) throw new Error('Scaled execution with a mean-density closure is not connected to Solve yet. Use the physical formulation.');
  return leerModeloComun({ ...common, motores: { ...common.motores, adimensionalizacion: selection.config } });
}
