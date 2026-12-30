/** Boiling and condensation of two substances with the property package of the plant. The Engine traces and certifies every
 *  point (docs/engine/equilibrium-diagrams.md); here they are only put in lines, with English words. */
import type { PuntoCoexistencia, RespuestaDiagrama, SolicitudDiagrama } from '../../motor/contratoDiagramasEquilibrio';
import type { PropertyPackage } from '../document/contract';

export type Cut = 'Txy' | 'Pxy';
export type MixtureQuestion = { model: PropertyPackage; axis: string; other: string; cut: Cut; value: number; unit: string };
export const questionKey = (q: MixtureQuestion) => JSON.stringify([q.model.id, q.model.version, q.axis, q.other, q.cut, q.value, q.unit]);
export function mixtureRequest(q: MixtureQuestion): SolicitudDiagrama {
  const component = (id: number, cas: string) => ({ id, nombre: cas, simbolo: `c${id}`, identidadQuimica: { cas } }), fixed = { valor: q.value, unidad: q.unit };
  return { revision: 1, solicitudId: `plant-${q.cut}`, componentes: [component(1, q.axis), component(2, q.other)] as SolicitudDiagrama['componentes'], modelo: { id: q.model.id, version: q.model.version } as SolicitudDiagrama['modelo'], componenteEjeId: 1,
    corte: (q.cut === 'Txy' ? { tipo: 'Txy', P: fixed } : { tipo: 'Pxy', T: fixed }) as SolicitudDiagrama['corte'], intervaloComposicion: [0, 1], resolucion: 'exploratoria' };
}
type XY = [number, number];
/** `level` is the temperature (Txy) or the pressure (Pxy) in SI. Null separates pieces that the Engine did not join. */
export type MixtureRow = { x: number; y: number; level: number };
export type Mixture = {
  rows: (MixtureRow | null)[]; twoLiquids: { a: (XY | null)[]; b: (XY | null)[] } | null;
  azeotropes: { x: number; level: number }[]; three: { a: number; b: number; y: number; level: number }[];
  /** What the Engine did not cover, in words. */
  notes: string[]; complete: boolean;
};
const PROBLEMS: Record<string, string> = {
  MOTOR_DIAG_UNIDAD: 'This unit does not fit. Choose another one.', MOTOR_DIAG_PAQUETE_NO_DISPONIBLE: 'This property method cannot draw this diagram.', MOTOR_DIAG_PARAMETRO_AUSENTE: 'The property method has no data for this pair of substances.',
  MOTOR_DIAG_COMPONENTES_NO_SOPORTADO: 'The property method does not cover this pair of substances.', MOTOR_DIAG_COMPONENTE_NO_SOPORTADO: 'The property method does not cover one of these substances.',
  MOTOR_DIAG_FUERA_DE_DOMINIO: 'This condition is outside the range of the property method for these substances.', MOTOR_DIAG_NO_CONVERGENTE: 'The Engine did not find some of the points.', MOTOR_DIAG_PRESUPUESTO: 'The Engine stopped before it finished the diagram.',
  MOTOR_DIAG_REGION_CRITICA: 'Part of the diagram is too close to a critical point.', MOTOR_DIAG_FASE_COMPETIDORA: 'In part of the range two liquids form before the mixture boils.', MOTOR_DIAG_DATO_INVALIDO: 'The Engine does not admit this condition.',
};
const inWords = (code: string, drawn: boolean) => (drawn && code === 'MOTOR_DIAG_FUERA_DE_DOMINIO' ? 'Part of the diagram is outside the range of the property method and is not drawn.' : Object.hasOwn(PROBLEMS, code) ? PROBLEMS[code] : `The Engine answered with the notice ${code}.`);
export function readMixture(answer: RespuestaDiagrama, cut: Cut): Mixture {
  const drawn = answer.puntos.length > 0 || !!answer.liquidoLiquido?.puntos.length, notes = [...new Set(answer.diagnosticos.map((d) => inWords(d.codigo, drawn)))], level = (p: { T: number; P: number }) => (cut === 'Txy' ? p.T : p.P);
  if (!drawn) throw new Error(notes.join(' ') || 'The Engine found no equilibrium at this condition.');
  const byId = new Map<string, PuntoCoexistencia>(answer.puntos.map((p) => [p.id, p])), inVapour = (p: PuntoCoexistencia) => p.fases.find((f) => f.tipo === 'vapor')!.composicionMolar['1'];
  const rows = answer.ramas.flatMap((r) => r.segmentos).flatMap((s): (MixtureRow | null)[] => [null, ...s.puntoIds.map((id) => { const p = byId.get(id)!; return { x: p.xEje, y: inVapour(p), level: level(p) }; })]).slice(1);
  const ll = answer.liquidoLiquido, points = new Map(ll?.puntos.map((p) => [p.id, p]));
  const side = (i: 0 | 1) => (ll?.ramas ?? []).flatMap((r): (XY | null)[] => [null, ...r.puntoIds.map((id): XY => { const p = points.get(id)!; return [p.xEje[i], level(p)]; })]).slice(1);
  return { rows, twoLiquids: ll?.ramas.length ? { a: side(0), b: side(1) } : null, notes, complete: answer.estado === 'completo',
    azeotropes: answer.puntosEspeciales.filter((e) => e.tipo === 'azeotropo').map((e) => ({ x: e.xEje, level: level(e) })),
    three: (ll?.puntosEspeciales ?? []).flatMap((e) => (e.tipo === 'tres_fases' ? [{ a: e.xEje[0], b: e.xEje[1], y: e.composiciones.vapor['1'], level: level(e) }] : [])) };
}
