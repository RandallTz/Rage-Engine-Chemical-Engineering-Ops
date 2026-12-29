/** Strict reader for `procedencia.domainMargins` v1 (docs/contracts/results-format.md).
 * Mirrors core/resultados/domain_margins.py: the client only validates, Python publishes every value. */
import type {ConjuntoResultados} from './contrato';

type Owner = {stage?:number;instanceId?:string};
export type DomainMargin = Owner&{equationId:string;condition:string;quantity:string;side:'lower'|'upper'|'excluded';strict:boolean;unit:string;boundSI?:number;margin:number;time?:number;dependsOn:'run'|'data'};
export type DomainMargins = {version:1;rows:DomainMargin[];notEnforced:(Owner&{equationId:string;condition:string;reason:'inactive'|'eliminated_coordinate'})[];scope:string};
const ROW=['equationId','condition','quantity','side','strict','unit','margin','dependsOn'],OWNER=['stage','instanceId'];
const object=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);
const keys=(o:object,required:string[],optional:string[]=[])=>required.every(k=>Object.hasOwn(o,k))&&Object.keys(o).every(k=>required.includes(k)||optional.includes(k));
const finite=(v:unknown)=>typeof v==='number'&&Number.isFinite(v);

export function readDomainMargins(result:ConjuntoResultados,fail:(path:string,reason:string)=>never):DomainMargins{
  const reject=(message:string):never=>fail('procedencia.domainMargins',message);
  const value:unknown=result.procedencia.domainMargins;
  if(!object(value)||!keys(value,['version','rows','notEnforced','scope'])||value.version!==1)return reject('Expected domain margins version 1 with exactly its fields.');
  if(!Array.isArray(value.rows)||!Array.isArray(value.notEnforced)||typeof value.scope!=='string')return reject('Domain margins need their rows, the premises not enforced and a scope.');
  const axis=result.ejes.find(row=>row.rol==='tiempo')?.valores,network=result.indexedNetwork;
  const text=(row:Record<string,unknown>,fields:string[])=>{if(fields.some(k=>typeof row[k]!=='string'||!row[k]))reject('A recorded limit names its equation, condition, quantity and unit.');};
  const owner=(row:Record<string,unknown>)=>{
    const staged=Object.hasOwn(row,'stage');
    if(staged!==!!network||Object.hasOwn(row,'instanceId')&&!staged)reject('A limit names its stage exactly in a connected network.');
    if(staged&&(!Number.isInteger(row.stage)||(row.stage as number)<1||(row.stage as number)>network!.count))reject('A limit names an existing stage.');
    if(Object.hasOwn(row,'instanceId'))text(row,['instanceId']);
  };
  for(const row of value.rows){
    if(!object(row)||!keys(row,ROW,[...OWNER,'boundSI','time']))return reject('A domain margin has unknown or missing fields.');
    text(row,['equationId','condition','quantity','unit']);
    if(!['lower','upper','excluded'].includes(row.side as string)||typeof row.strict!=='boolean'||!['run','data'].includes(row.dependsOn as string))reject('A domain margin names its side, and whether it depends on the run.');
    if(['margin','boundSI','time'].some(k=>Object.hasOwn(row,k)&&!finite(row[k]))||(row.margin as number)<0)reject('A domain margin is a finite nonnegative distance.');
    if(Object.hasOwn(row,'time')!==!!axis||axis&&!((row.time as number)>=(axis[0] as number)&&(row.time as number)<=(axis[axis.length-1] as number)))reject('A dynamic margin is read within the published times; a steady one has no time.');
    owner(row);
  }
  for(const row of value.notEnforced){
    if(!object(row)||!keys(row,['equationId','condition','reason'],OWNER)||!['inactive','eliminated_coordinate'].includes(row.reason as string))return reject('A premise that is not enforced names its equation, condition and reason.');
    text(row,['equationId','condition']);owner(row);
  }
  const stop=result.procedencia.stop;
  if(stop?.side&&!(value.rows as DomainMargin[]).some(row=>row.equationId===stop.equationId&&row.side===stop.side&&row.stage===stop.stage))reject('The limit that stopped the run is missing from its margins.');
  return value as unknown as DomainMargins;
}
