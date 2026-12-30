/** Strict reader for `procedencia.notices` v1 (docs/contracts/results-format.md).
 * Mirrors core/resultados/notices.py: the client only validates, Python publishes every value. */
import type {ConjuntoResultados} from './contrato';

type Common={side:'lower'|'upper';value:number;limit:number;unit:string;message:string;time?:number;firstTime?:number};
export type BoilingNotice=Common&{code:'liquid_above_bubble_point';stage?:number;instanceId?:string;volumeId:string;quantity:'bubble_pressure';temperature:number;bubbleTemperature?:number};
export type RangeNotice=Common&{code:'connection_outside_published_range';stage:number;instanceId:string;port:string;connectionId:string;quantity:'flow'|'temperature'|'pressure'|'power'|'fraction';componentId?:string};
export type ResultNotice=BoilingNotice|RangeNotice;
export type ResultNotices={version:1;rows:ResultNotice[]};
const COMMON=['code','quantity','side','value','limit','unit','message'],OWNER=['stage','instanceId'];
const FIELDS:Record<string,{required:string[];optional:string[];quantities:string[]}>={
  liquid_above_bubble_point:{required:['volumeId','temperature'],optional:['bubbleTemperature'],quantities:['bubble_pressure']},
  connection_outside_published_range:{required:['port','connectionId','stage','instanceId'],optional:['componentId'],quantities:['flow','temperature','pressure','power','fraction']}};
const object=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);

export function readNotices(result:ConjuntoResultados,fail:(path:string,reason:string)=>never):ResultNotices{
  const reject=(message:string):never=>fail('procedencia.notices',message);
  const value:unknown=result.procedencia.notices;
  if(!object(value)||Object.keys(value).sort().join()!=='rows,version'||value.version!==1)return reject('Expected notices version 1 with exactly its fields.');
  if(!Array.isArray(value.rows)||!value.rows.length)return reject('Notices are present only with at least one row.');
  const axis=result.ejes.find(row=>row.rol==='tiempo')?.valores,network=result.indexedNetwork;
  for(const row of value.rows as unknown[]){
    if(!object(row)||typeof row.code!=='string'||!Object.hasOwn(FIELDS,row.code))return reject('Unknown notice.');
    const {required,optional,quantities}=FIELDS[row.code],needed=[...COMMON,...required,...(axis?['time','firstTime']:[])];
    if(needed.some(k=>!Object.hasOwn(row,k))||Object.keys(row).some(k=>![...needed,...optional,...OWNER].includes(k)))return reject('A notice has unknown or missing fields.');
    if(['unit','message','volumeId','port','connectionId','instanceId','componentId'].some(k=>Object.hasOwn(row,k)&&(typeof row[k]!=='string'||!row[k])))reject('A notice names its unit, place and message.');
    if(['value','limit','temperature','bubbleTemperature','time','firstTime'].some(k=>Object.hasOwn(row,k)&&!Number.isFinite(row[k])))reject('The values of a notice are finite numbers.');
    if(!quantities.includes(row.quantity as string)||Object.hasOwn(row,'componentId')!==(row.quantity==='fraction'))reject('Unknown quantity of a notice.');
    const [v,limit]=[row.value as number,row.limit as number];
    if(!(row.side==='upper'?v>limit:row.side==='lower'&&v<limit))reject('The value of a notice is outside its limit.');
    const staged=Object.hasOwn(row,'stage');
    if(staged!==!!network||Object.hasOwn(row,'instanceId')&&!staged)reject('A notice names its stage exactly in a connected network.');
    if(staged&&(!Number.isInteger(row.stage)||(row.stage as number)<1||(row.stage as number)>network!.count))reject('A notice names an existing stage.');
    if(axis&&!((axis[0] as number)<=(row.firstTime as number)&&(row.firstTime as number)<=(row.time as number)&&(row.time as number)<=(axis[axis.length-1] as number)))reject('A notice is read at the published times.');
  }
  return value as unknown as ResultNotices;
}
