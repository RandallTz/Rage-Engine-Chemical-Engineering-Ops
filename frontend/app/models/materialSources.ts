import type {FormulacionMateria} from '../motor/recorridoMateria';

/** No generation and no consumption is no reaction. Every editor and every copy records it with this one rule,
 * so each reader of the formulation accepts the same premise whichever order the two terms were removed in. */
export function withReactionFlag(changes:Partial<FormulacionMateria>):Partial<FormulacionMateria>{
  return changes.campo?{...changes,campo:{...changes.campo,sinReaccion:changes.campo.sinReaccion||!!(changes.campo.sinGeneracion&&changes.campo.sinConsumo)}}:changes;
}
