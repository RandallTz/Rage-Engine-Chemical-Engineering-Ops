/** Strict reader for `procedencia.networkStreams` v1 (docs/contracts/results-format.md).
 * Mirrors core/resultados/network_streams.py: the client only validates, Python publishes every value (SI). */
import type {ConjuntoResultados} from './contrato';

export type StreamEnd={stage:number;instanceId?:string;port:string};
export type NetworkStream={id:string;kind:'connection'|'inlet'|'outlet';from:StreamEnd|null;to:StreamEnd|null;massFlow:number;specificEnthalpy:number|null;pressure:number;
  components:{cas:string;molarMass:number;massFlow:number}[];temperature:number|null;phase:'liquid'|'vapour'|'mixed'|null;vapourFraction:number|null;reason?:string};
export type NetworkStreams={version:1;rows:NetworkStream[]};
const ROW='components,from,id,kind,massFlow,phase,pressure,specificEnthalpy,temperature,to,vapourFraction';
const ENDS:Record<string,[boolean,boolean]>={connection:[true,true],inlet:[false,true],outlet:[true,false]};
type Obj=Record<string,unknown>;
const object=(v:unknown):v is Obj=>!!v&&typeof v==='object'&&!Array.isArray(v),keys=(v:Obj,skip:string)=>Object.keys(v).filter(k=>k!==skip).sort().join();
const text=(v:unknown)=>typeof v==='string'&&!!v,positive=(v:unknown)=>Number.isFinite(v)&&(v as number)>0;

export function readNetworkStreams(result:ConjuntoResultados,fail:(path:string,reason:string)=>never):NetworkStreams{
  const reject=(message:string):never=>fail('procedencia.networkStreams',message);
  const value:unknown=result.procedencia.networkStreams,network=result.indexedNetwork;
  if(!object(value)||keys(value,'')!=='rows,version'||value.version!==1)return reject('Expected network streams version 1 with exactly its fields.');
  if(network?.mode!=='steady')return reject('Only a steady network publishes the states of its streams.');
  if(!Array.isArray(value.rows)||!value.rows.length)return reject('Network streams are present only with at least one row.');
  const seen=new Set<unknown>();
  for(const row of value.rows as unknown[]){
    if(!object(row)||keys(row,'reason')!==ROW||!Object.hasOwn(ENDS,String(row.kind)))return reject('A stream has unknown or missing fields.');
    if(!text(row.id)||seen.has(row.id))reject('Each stream has its own identity.');
    seen.add(row.id);
    (['from','to'] as const).forEach((side,i)=>{const end=row[side],present=ENDS[String(row.kind)][i];
      if((end!==null)!==present||present&&(!object(end)||keys(end,'instanceId')!=='port,stage'||!Number.isInteger(end.stage)||(end.stage as number)<1||(end.stage as number)>network.count||typeof end.port!=='string'||Object.hasOwn(end,'instanceId')&&typeof end.instanceId!=='string'))reject('The ends of a stream name an existing stage and its port.');});
    if(!Number.isFinite(row.massFlow)||(row.massFlow===0?row.specificEnthalpy!==null:!Number.isFinite(row.specificEnthalpy))||!positive(row.pressure))reject('The state of a stream is given by finite numbers.');
    const parts=row.components;
    if(!Array.isArray(parts)||!parts.length||parts.some(p=>!object(p)||keys(p,'')!=='cas,massFlow,molarMass'||!text(p.cas)||!positive(p.molarMass)||!Number.isFinite(p.massFlow))||new Set(parts.map(p=>p.cas)).size!==parts.length)return reject('A stream lists each of its species once, with its molar mass and mass flow.');
    const flows=parts.map(p=>p.massFlow as number),total=row.massFlow as number;
    if(Math.abs(flows.reduce((a,b)=>a+b,0)-total)>1e-9*Math.max(Math.abs(total),...flows.map(Math.abs)))reject('The flows of the species add up to the flow of the stream.');
    if(row.temperature===null){if(row.phase!==null||row.vapourFraction!==null||!text(row.reason))reject('A stream without a state gives the reason.');}
    else{const v=row.vapourFraction as number;if(Object.hasOwn(row,'reason')||!positive(row.temperature)||!Number.isFinite(v)||v<0||v>1||row.phase!==(v===0?'liquid':v===1?'vapour':'mixed'))reject('The phase of a stream agrees with its vapour fraction.');}
  }
  return value as unknown as NetworkStreams;
}
