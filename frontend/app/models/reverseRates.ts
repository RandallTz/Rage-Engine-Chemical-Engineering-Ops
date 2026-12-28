/** Transport of the recorded reverse-rate derivation. Python owns admission, algebra, package values and history. */
import type {ModeloComun} from '../../motores/modelo/contrato';
type RateDatum={dataId:string;texto:string;unidad:string};
type RatePair={rateConstant:RateDatum;energy:RateDatum};
export type ReverseRateOperation={id:string;kind:'derive_reverse_rate';title:string;forward:string;reverse:string;pressureDataId:string;inputs:Record<string,unknown>;
  evaluation:{Kc:number;KcUnit:string;Kx:number;Ka:number;Kgamma:number;reactionEnthalpy:number;chargeLineEnthalpy:number|null;equilibriumAmounts:number[];affinityResidual:number;vapourAssessed:boolean;provenance:Record<string,unknown>};
  before:RatePair;after:RatePair;notes:string[]};
export type ReverseRates={format:'rage.reverse-rate-derivation';version:1;volumes:Record<string,{operations:ReverseRateOperation[];cursor:number}>};
export type ReverseRateAction={kind:'derive';volumeId:string;forward:string;reverse:string;pressureDataId:string}|{kind:'undo'|'redo';volumeId:string};
export type ReverseRateReport={format:'rage.reverse-rate-report';version:1;modelId:string;model:unknown;derivation:{state:'current'|'stale'|'none';reasons:string[]}};

// The two texts Python writes (core/modelo/reverse_rates.py: TITLE, NEGATIVE_ENERGY); any other text is not evidence.
const TITLE='Derive the reverse rate constant and activation energy from equilibrium';
const NEGATIVE_ENERGY='The derived reverse activation energy is negative: the declared forward activation energy is below the reaction enthalpy. The reverse rate constant then falls as the temperature rises. Review the forward activation energy.';
const constant=(v:unknown)=>typeof v==='string'&&/^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(v.trim())&&Number.isFinite(Number(v));
function object(value:unknown,required:string[]):Record<string,unknown>{
  if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('Expected a reverse-rate object.');
  const o=value as Record<string,unknown>;
  if(required.some(k=>!Object.hasOwn(o,k))||Object.keys(o).some(k=>!required.includes(k)))throw new Error('Unknown or missing reverse-rate fields.');
  return o;
}
const text=(v:unknown)=>typeof v==='string'&&!!v.trim()&&v.length<=500;
export function readReverseRates(value:unknown,model:ModeloComun):ReverseRates{
  const root=object(value,['format','version','volumes']);
  if(root.format!=='rage.reverse-rate-derivation'||root.version!==1)throw new Error('Unsupported reverse-rate derivation format/version.');
  if(!root.volumes||typeof root.volumes!=='object'||Array.isArray(root.volumes)||Object.keys(root.volumes).length>160)throw new Error('Expected at most 160 reverse-rate histories.');
  for(const [owner,item] of Object.entries(root.volumes)){
    if(!model.volumenes.some(v=>v.id===owner))throw new Error('Unknown reverse-rate volume.');
    const entry=object(item,['operations','cursor']),operations=entry.operations,cursor=entry.cursor;
    if(!Array.isArray(operations)||!operations.length||operations.length>100||typeof cursor!=='number'||!Number.isInteger(cursor)||cursor<0||cursor>operations.length)throw new Error('Invalid reverse-rate history cursor.');
    operations.forEach((operation,index)=>{
      const op=object(operation,['id','kind','title','forward','reverse','pressureDataId','inputs','evaluation','before','after','notes']);
      if(op.kind!=='derive_reverse_rate'||op.id!=='step-'+(index+1)||op.title!==TITLE||![op.forward,op.reverse,op.pressureDataId].every(text))throw new Error('Unknown or misnumbered reverse-rate operation.');
      object(op.inputs,['forwardRateConstant','forwardEnergy','referenceTemperature','pressure','reactingVolume','charge','species','stoichiometry','elements','forwardOrders','reverseOrders','package']);
      const e=object(op.evaluation,['Kc','KcUnit','Kx','Ka','Kgamma','reactionEnthalpy','chargeLineEnthalpy','equilibriumAmounts','affinityResidual','vapourAssessed','provenance']);
      if([e.Kc,e.Kx,e.Ka,e.Kgamma,e.reactionEnthalpy,e.affinityResidual].some(n=>typeof n!=='number'||!Number.isFinite(n))||[e.Kc,e.Kx,e.Ka,e.Kgamma].some(n=>(n as number)<=0)||e.chargeLineEnthalpy!==null&&(typeof e.chargeLineEnthalpy!=='number'||!Number.isFinite(e.chargeLineEnthalpy)))throw new Error('Expected finite package values.');
      if(!text(e.KcUnit)||typeof e.vapourAssessed!=='boolean'||!Array.isArray(e.equilibriumAmounts)||!e.equilibriumAmounts.length||e.equilibriumAmounts.some(n=>typeof n!=='number'||!Number.isFinite(n)||n<0))throw new Error('Invalid recorded equilibrium evidence.');
      const provenance=object(e.provenance,['equilibrium','enthalpy','fingerprint','formation']);
      if(![provenance.equilibrium,provenance.enthalpy,provenance.fingerprint].every(text)||!provenance.formation||typeof provenance.formation!=='object'||Array.isArray(provenance.formation))throw new Error('Invalid reverse-rate provenance.');
      if(!Array.isArray(op.notes)||op.notes.length>1||op.notes.some(note=>note!==NEGATIVE_ENERGY))throw new Error('Unknown reverse-rate note.');
      const pairs=[op.before,op.after].map(moment=>{
        const pair=object(moment,['rateConstant','energy']);
        return [pair.rateConstant,pair.energy].map(d=>{const datum=object(d,['dataId','texto','unidad']);if(!Object.values(datum).every(text))throw new Error('Invalid reverse-rate datum.');if(!constant(datum.texto))throw new Error('A recorded rate datum is a finite real constant.');return JSON.stringify([datum.dataId,datum.unidad]);});
      });
      if(pairs[0].some((id,i)=>id!==pairs[1][i]))throw new Error('An operation writes the same two data, in the same units, before and after.');
    });
  }
  return value as ReverseRates;
}
export async function requestReverseRate(model:ModeloComun,action:ReverseRateAction):Promise<ReverseRateReport>{
  const response=await fetch(`${process.env.NEXT_PUBLIC_API_URL??'http://localhost:8004'}/modelo/reverse-rate`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({modelo:model,action}),signal:AbortSignal.timeout(60000)});
  const body=await response.json();
  if(!response.ok)throw new Error(body?.detail?.message??'The reverse-rate operation was rejected.');
  if(body?.format!=='rage.reverse-rate-report'||body.version!==1||body.modelId!==model.id)throw new Error('Unexpected reverse-rate response.');
  return body as ReverseRateReport;
}
