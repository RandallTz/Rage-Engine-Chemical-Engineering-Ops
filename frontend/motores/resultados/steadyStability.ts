/** The published linear-stability verdict of a steady result. Python computes it (core/compilador/steady_stability.py). */
import type {ConjuntoResultados} from './contrato';

const VERDICTS=['stable','unstable','undecided'] as const;
export type PublishedStability={verdict:typeof VERDICTS[number];message:string;largestGrowthRateSI?:number;instanceId?:string;quantity?:string};
type Obj=Record<string,unknown>;
const object=(value:unknown):Obj=>value&&typeof value==='object'?value as Obj:{};

/** A network publishes the verdict as fields. A single document publishes only its sentence, inside the scope of its
 * diagnostics, so the verdict is the opening words of that sentence. */
export function publishedStability(result:ConjuntoResultados):PublishedStability|undefined{
  const provenance=result.procedencia as unknown as Obj;
  const row=object(object(object(object(provenance.networkEvidence).numerical).solver).stability);
  if(row.version===1&&VERDICTS.includes(row.verdict as never)&&typeof row.message==='string'&&typeof row.largestGrowthRateSI==='number'&&typeof row.state==='string'){
    const [,instanceId,name]=/^([^:]*):(.*)$/.exec(row.state)??[];
    const stages=object(provenance.flowsheetCompilation).stages,network=result.indexedNetwork;
    const index=Array.isArray(stages)?(stages as Obj[]).find(stage=>stage.instanceId===instanceId)?.index:Number(instanceId);
    const own=network?.stages.find(stage=>stage.index===index)?.seriesIds;
    const series=result.series.find(item=>item.nombre===name&&own?.includes(item.id));
    const quantity=(network as unknown as {display?:{seriesId:string;label:string}[]})?.display?.find(item=>item.seriesId===series?.id)?.label;
    const message=quantity?row.message.replaceAll(row.state,`${quantity} in ${instanceId}`):row.message;
    return {verdict:row.verdict as PublishedStability['verdict'],message,largestGrowthRateSI:row.largestGrowthRateSI,instanceId,quantity};
  }
  const scope=object(provenance.steadyDiagnostics).scope;
  const sentence=typeof scope==='string'?/(?:This steady point is (unstable|linearly stable)\b|The linear stability of this steady point is not decided).*?(?= No physical certificate\.|$)/.exec(scope):null;
  return sentence?{verdict:sentence[1]==='unstable'?'unstable':sentence[1]?'stable':'undecided',message:sentence[0]}:undefined;
}
