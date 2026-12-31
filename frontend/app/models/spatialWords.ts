/** Words for the fields of a spatial result, by the family of the balance they come from. The Python core names no physics. */
import type {SideKind} from '../../motores/resultados/spatial';

export type SpatialWords={field:string;flux:string;flow:string;produced:string;kind:Record<SideKind,string>};
const WORDS:Record<string,SpatialWords>={
  energy:{field:'Temperature',flux:'Heat flux',flow:'Heat',produced:'Generated inside',kind:{value:'Given temperature',flux:'Given heat flux',closed:'Insulated',exchange:'Convection'}},
  matter:{field:'Mass concentration',flux:'Mass flux',flow:'Mass flow',produced:'Produced inside',kind:{value:'Given concentration',flux:'Given mass flux',closed:'Impermeable',exchange:'Mass transfer'}},
};
const OTHER:SpatialWords={field:'Field',flux:'Flux',flow:'Flow',produced:'Produced inside',kind:{value:'Given value',flux:'Given flux',closed:'Closed',exchange:'Exchange with the surroundings'}};
/** With several fields of one family, the identity of the field tells them apart. */
export const spatialWords=(field:{id:string;family:string},all:{family:string}[]):SpatialWords=>{
  const words=WORDS[field.family]??OTHER;
  return all.filter(row=>row.family===field.family).length>1||!WORDS[field.family]?{...words,field:`${words.field} ${field.id}`}:words;
};
