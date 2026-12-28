import type {CantidadEstado} from './contratoTermodinamica';

/** Binary solid-liquid diagrams (F8, contract revision 1): types, strict request and response readers, plot projection
 * and CSV of POST /modelo/sle-diagrams. Nothing here computes equilibrium, converts a unit, interpolates, completes or
 * normalizes: every drawn or exported number is a published one. Description: docs/contracts/thermodynamic-layer.md
 * ("Solid-liquid diagrams"). */
export const SLE_REVISION=1;
export const SLE_OPERATION='binary_liquidus';
export const SLE_MODELS=['ideal-solution','unifac-original','unifac-dortmund'] as const;
export type SleModelId=typeof SLE_MODELS[number];
export const SLE_TEMPERATURE_UNITS=['K','degC','degF'] as const;
export type SleTemperatureUnit=typeof SLE_TEMPERATURE_UNITS[number];
export const SLE_PRESSURE_UNITS=['Pa','kPa','MPa','bar','atm'] as const;
export const SLE_UNIT_LABEL:Record<SleTemperatureUnit,string>={K:'K',degC:'°C',degF:'°F'};
export const SLE_POINTS={min:2,max:60};
export type SleStatus='invalid'|'incomplete'|'unsupported';
export type SleDiagnostic={code:string;status:SleStatus;path:string;message:string;componentIds:number[]};
export type SleComponent={id:number;identidadQuimica:{cas:string}};
export type SleRequest={revision:1;requestId:string;operation:'binary_liquidus';liquidModel:{id:SleModelId;version:'1'};components:SleComponent[];condition:{P:CantidadEstado};temperatureUnit:SleTemperatureUnit;points:number};
export type SleTemperature={T:number;TDisplay:number};
/** tmSolid is null for a solid whose record does not apply at T or whose species is absent from the liquid. */
export type SleCertificate={status:'pass';tmSolid:Record<string,number|null>;tpdMin:number;normalization:number;tolerance:number};
export type SleState=SleTemperature&{liquid:Record<string,number>;latentHeat:Record<string,number>;certificate:SleCertificate};
export type SlePoint=SleState&{index:number};
export type SleCause={cause:string;message:string};
export type SleRejected=SleTemperature&SleCause&{index:number};
export type SleBranch={componentId:number;requested:number;points:SlePoint[];rejected:SleRejected[];breaks:(SleCause&{after:number})[]};
export type SleSolid={componentId:number;cas:string;name:string;polymorph:string;data:{T_m:number;P_m:number;dh_m:number;dcp:number;dv:number;T_min:number};sources:Record<string,string>;
  meltingPoint:SleTemperature;lowerLimit:SleTemperature&{kind:'solid_record'|'activity_model';reason:string};upperLimit:SleTemperature&{kind:'melting_point'|'activity_model'}};
export type SleRegionId='liquid'|'solid-0-liquid'|'solid-1-liquid'|'solid-solid';
export type SleRegion={id:SleRegionId;phases:string[];anchor:SleTemperature&{x:number};evidence:string};
export type SleRejection={revision:1;requestId:string;operation:'binary_liquidus';status:SleStatus;identity:{liquidModel:{id:string;version:string}|null;querySignature:null;components:[]};branches:[];eutectic:null;regions:[];diagnostics:SleDiagnostic[]};
export type SleDiagram={revision:1;requestId:string;operation:'binary_liquidus';status:'ok'|'partial'|'no_points';
  identity:{liquidModel:{id:SleModelId;version:'1'};querySignature:string;components:{id:number;cas:string;name:string}[]};
  units:{T:'K';TDisplay:SleTemperatureUnit;P:'Pa';x:string;latentHeat:string;dh_m:string;dcp:string;dv:string};condition:{P:number};
  solids:SleSolid[];branches:SleBranch[];eutectic:SleState|null;eutecticRejection:SleCause|null;regions:SleRegion[];regionsOmitted:(SleCause&{id:SleRegionId})[];
  notes:string[];budget:{seconds:number;limitSeconds:number};diagnostics:SleDiagnostic[]};
export type SleResponse=SleRejection|SleDiagram;
export type SleCapabilities={revision:1;operations:{id:string;minPoints:number;maxPoints:number}[];liquidModels:{id:SleModelId;version:'1';label:string}[];solids:{cas:string;name:string;polymorph:string}[];temperatureUnits:string[];pressureUnits:string[];budgetSeconds:number;unsupported:{element:string;reason:string}[]};

function fail(message:string):never{throw new Error(`Incompatible solid-liquid diagram: ${message}.`);}
const text=(v:unknown):v is string=>typeof v==='string'&&v.length>0;
const finite=(v:unknown):v is number=>typeof v==='number'&&Number.isFinite(v);
const object=(v:unknown):v is Record<string,unknown>=>typeof v==='object'&&v!==null&&!Array.isArray(v);
const only=(v:unknown,keys:readonly string[]):v is Record<string,unknown>=>object(v)&&Object.keys(v).length===keys.length&&keys.every(k=>Object.hasOwn(v,k));
const LONE_SURROGATE=/[\uD800-\uDFFF]/gu;
/** Exact fields of a published object; an unknown field is a different contract, never ignored. */
const exact=(v:unknown,keys:readonly string[],where:string)=>{if(!only(v,keys))fail(`${where}: fields`);};
const TEMPERATURE=['T','TDisplay'],STATE=[...TEMPERATURE,'liquid','latentHeat','certificate'],CAUSE=['cause','message'];
const COMMON=['revision','requestId','operation','status','identity','branches','eutectic','regions','diagnostics'];
const UNITS={T:'K',P:'Pa',x:'mol/mol',latentHeat:'J/mol',dh_m:'J/mol',dcp:'J/(mol*K)',dv:'m3/mol'};
const member=(list:readonly string[],v:unknown)=>typeof v==='string'&&list.includes(v);
const REJECTED=['invalid','incomplete','unsupported'],REGIONS=['liquid','solid-0-liquid','solid-1-liquid','solid-solid'];
const REQUEST=['revision','requestId','operation','liquidModel','components','condition','temperatureUnit','points'];
function validCas(v:unknown){
  if(typeof v!=='string'||!/^\d{2,7}-\d{2}-\d$/.test(v))return false;
  const digits=v.replaceAll('-','').split('').map(Number),check=digits.pop();
  return digits.reverse().reduce((s,d,k)=>s+d*(k+1),0)%10===check;
}

/** Strict request reader, the twin of `_read` in backend/sle_diagrams.py: same statuses at the same paths. Data
 * availability (melting records, UNIFAC groups) is only known to the server. */
export function sleRequestIssues(raw:unknown):{status:SleStatus;path:string}[]{
  const out:{status:SleStatus;path:string}[]=[],add=(status:SleStatus,path:string)=>{out.push({status,path});};
  if(!object(raw)){add('invalid','');return out;}
  for(const k of Object.keys(raw))if(!REQUEST.includes(k))add('invalid',k.replace(LONE_SURROGATE,c=>`\\u${c.charCodeAt(0).toString(16)}`));
  for(const k of REQUEST)if(!Object.hasOwn(raw,k))add('incomplete',k);
  const has=(k:string)=>Object.hasOwn(raw,k);
  if(has('revision')&&raw.revision!==SLE_REVISION)add('invalid','revision');
  if(has('requestId')&&(!text(raw.requestId)||raw.requestId.search(LONE_SURROGATE)>=0))add('invalid','requestId');
  if(has('operation')&&raw.operation!==SLE_OPERATION)add('invalid','operation');
  if(has('liquidModel')){const m=raw.liquidModel;if(!only(m,['id','version']))add('invalid','liquidModel');else if(!member(SLE_MODELS,m.id)||m.version!=='1')add('unsupported','liquidModel');}
  if(has('components')){
    const list=raw.components;
    if(!Array.isArray(list))add('invalid','components');
    else{
      const ids:number[]=[],cas:string[]=[];
      list.forEach((c:unknown,k)=>{
        if(!only(c,['id','identidadQuimica']))return add('invalid',`components.${k}`);
        if(!only(c.identidadQuimica,['cas']))return add('invalid',`components.${k}.identidadQuimica`);
        if(!Number.isInteger(c.id)||(c.id as number)<1)return add('invalid',`components.${k}.id`);
        if(!validCas(c.identidadQuimica.cas))return add('invalid',`components.${k}.identidadQuimica.cas`);
        ids.push(c.id as number);cas.push(c.identidadQuimica.cas as string);
      });
      if(new Set(ids).size!==ids.length||new Set(cas).size!==cas.length)add('invalid','components');
      if(list.length!==2)add('unsupported','components');
    }
  }
  if(has('condition')){
    const c=raw.condition;
    if(!only(c,['P']))add('invalid','condition');
    else if(!only(c.P,['valor','unidad']))add('invalid','condition.P');
    else if(c.P.valor===null)add('incomplete','condition.P.valor');
    else if(!member(SLE_PRESSURE_UNITS,c.P.unidad))add('invalid','condition.P.unidad');
    else if(!finite(c.P.valor)||c.P.valor<=0)add('invalid','condition.P.valor');
  }
  if(has('temperatureUnit')&&!member(SLE_TEMPERATURE_UNITS,raw.temperatureUnit))add('invalid','temperatureUnit');
  if(has('points')&&!(Number.isInteger(raw.points)&&(raw.points as number)>=SLE_POINTS.min&&(raw.points as number)<=SLE_POINTS.max))add('invalid','points');
  return out;
}

export function readSleCapabilities(raw:unknown):SleCapabilities{
  const c=raw as SleCapabilities;
  if(!object(raw)||c.revision!==SLE_REVISION||!Array.isArray(c.operations)||c.operations.length!==1||c.operations[0].id!==SLE_OPERATION||!finite(c.operations[0].maxPoints)||!finite(c.budgetSeconds))fail('capabilities');
  if(!Array.isArray(c.liquidModels)||!c.liquidModels.length||c.liquidModels.some(m=>!member(SLE_MODELS,m?.id)||m.version!=='1'||!text(m.label)))fail('capabilities: liquid models');
  if(!Array.isArray(c.solids)||c.solids.some(s=>!validCas(s?.cas)||!text(s.name)||!text(s.polymorph)))fail('capabilities: solids');
  if(!Array.isArray(c.unsupported)||!Array.isArray(c.temperatureUnits)||!Array.isArray(c.pressureUnits))fail('capabilities: lists');
  return c;
}

/** Strict reader: identity, exact fields and consistency of everything the chart will draw. Two things need a unit
 * conversion or the activity model, which the browser does not have, and are therefore not rechecked: a pressure asked
 * in another unit than Pa and a uniform shift of every TDisplay outside K, and the composition of an interior point. */
export function readSleResponse(raw:unknown,s:SleRequest):SleResponse{
  const r=raw as SleDiagram;
  if(!object(raw)||r.revision!==SLE_REVISION||r.requestId!==s.requestId||r.operation!==s.operation||!(['ok','partial','no_points',...REJECTED].includes(r.status)))fail('identity or structure');
  if(![r.diagnostics,r.branches,r.regions].every(Array.isArray)||!object(r.identity))fail('arrays');
  for(const d of r.diagnostics)if(!only(d,['code','status','path','message','componentIds'])||!text(d.code)||typeof d.path!=='string'||!text(d.message)||!REJECTED.includes(d.status)||!Array.isArray(d.componentIds)||d.componentIds.some(i=>!s.components.some(c=>c.id===i)))fail('diagnostic');
  if(REJECTED.includes(r.status)){
    if(r.branches.length||r.regions.length||r.eutectic!==null||!r.diagnostics.some(d=>d.status as string===r.status))fail('a rejection with data or without its diagnostic');
    exact(raw,COMMON,'rejection');exact(r.identity,['liquidModel','querySignature','components'],'rejection: identity');
    const m=r.identity.liquidModel as SleRejection['identity']['liquidModel'];
    if(m!==null&&(!only(m,['id','version'])||m.id!==s.liquidModel.id||m.version!==s.liquidModel.version)||r.identity.querySignature!==null||!Array.isArray(r.identity.components)||r.identity.components.length)fail('rejection: identity');
    return raw as SleRejection;
  }
  exact(raw,[...COMMON,'units','condition','solids','eutecticRejection','regionsOmitted','notes','budget'],'response');
  exact(r.identity,['liquidModel','querySignature','components'],'identity');exact(r.identity.liquidModel,['id','version'],'liquid model');
  if(r.identity.liquidModel.id!==s.liquidModel.id||r.identity.liquidModel.version!==s.liquidModel.version)fail('another liquid model answered');
  if(!text(r.identity.querySignature))fail('query signature');
  const comps=r.identity.components;
  if(!Array.isArray(comps)||comps.length!==2||comps.some((c,k)=>!only(c,['id','cas','name'])||c.id!==s.components[k].id||c.cas!==s.components[k].identidadQuimica.cas||!text(c.name)))fail('components');
  const ids=comps.map(c=>String(c.id));
  const units:Record<string,string>={...UNITS,TDisplay:s.temperatureUnit};
  if(!only(r.units,Object.keys(units))||Object.entries(units).some(([k,v])=>(r.units as Record<string,string>)[k]!==v))fail('units');
  if(!only(r.condition,['P'])||!finite(r.condition.P)||r.condition.P<=0||s.condition.P.unidad==='Pa'&&r.condition.P!==s.condition.P.valor)fail('pressure');
  if(!Array.isArray(r.notes)||!r.notes.every(text)||!only(r.budget,['seconds','limitSeconds'])||!finite(r.budget.seconds)||!finite(r.budget.limitSeconds)||!Array.isArray(r.regionsOmitted))fail('notes or budget');
  const shown:SleTemperature[]=[];
  const temperature=(t:SleTemperature,where:string)=>{if(!object(t)||!finite(t.T)||t.T<=0||!finite(t.TDisplay)||s.temperatureUnit==='K'&&t.TDisplay!==t.T)fail(`${where}: temperature`);shown.push(t);};
  const cause=(c:SleCause,where:string,extra:string[]=[])=>{exact(c,[...CAUSE,...extra],where);if(!object(c)||!text(c.cause)||!text(c.message))fail(`${where}: cause`);};
  const state=(p:SleState,solids:string[],where:string)=>{
    temperature(p,where);
    if(!only(p.liquid,ids)||!ids.every(i=>finite(p.liquid[i])&&p.liquid[i]>=0&&p.liquid[i]<=1)||Math.abs(p.liquid[ids[0]]+p.liquid[ids[1]]-1)>1e-9)fail(`${where}: composition`);
    if(!only(p.latentHeat,solids)||!solids.every(i=>finite(p.latentHeat[i])))fail(`${where}: latent heat`);
    const c=p.certificate;
    if(!only(c,['status','tmSolid','tpdMin','normalization','tolerance'])||!only(c.tmSolid,ids)||![c.tpdMin,c.normalization,c.tolerance].every(finite)||c.tolerance<=0)fail(`${where}: certificate`);
    const pass=c.tpdMin>=-c.tolerance&&c.normalization<=1e-12&&ids.every(i=>{const tm=c.tmSolid[i];return solids.includes(i)?finite(tm)&&Math.abs(tm)<=c.tolerance:tm===null||finite(tm)&&tm>=-c.tolerance;});
    if(c.status!=='pass'||!pass)fail(`${where}: a published state must pass its own certificate`);
  };
  if(!Array.isArray(r.solids)||r.solids.length!==2)fail('solids');
  r.solids.forEach((x,k)=>{
    exact(x,['componentId','cas','name','polymorph','data','sources','meltingPoint','lowerLimit','upperLimit'],`solid ${k}`);
    exact(x.meltingPoint,TEMPERATURE,`solid ${k}, melting point`);exact(x.lowerLimit,[...TEMPERATURE,'kind','reason'],`solid ${k}, lower limit`);exact(x.upperLimit,[...TEMPERATURE,'kind'],`solid ${k}, upper limit`);
    if(x.componentId!==comps[k].id||x.cas!==comps[k].cas||x.name!==comps[k].name||!text(x.polymorph))fail(`solid ${k}: identity`);
    if(!only(x.data,['T_m','P_m','dh_m','dcp','dv','T_min'])||!Object.values(x.data).every(finite))fail(`solid ${k}: melting data`);
    if(!object(x.sources)||!Object.keys(x.sources).length||!Object.values(x.sources).every(text))fail(`solid ${k}: melting data without a source`);
    temperature(x.meltingPoint,`solid ${k}`);temperature(x.lowerLimit,`solid ${k}`);temperature(x.upperLimit,`solid ${k}`);
    if(!['solid_record','activity_model'].includes(x.lowerLimit.kind)||!text(x.lowerLimit.reason)||!['melting_point','activity_model'].includes(x.upperLimit.kind)||x.lowerLimit.T>=x.upperLimit.T||x.upperLimit.T>x.meltingPoint.T)fail(`solid ${k}: limits`);
    if(x.upperLimit.kind==='melting_point'&&x.upperLimit.T!==x.meltingPoint.T||x.lowerLimit.kind==='solid_record'&&x.lowerLimit.T!==x.data.T_min)fail(`solid ${k}: limits contradict its data`);
  });
  if((r.eutectic===null)===(r.eutecticRejection===null))fail('eutectic: one certified point or one cause');
  if(r.eutectic){exact(r.eutectic,STATE,'eutectic');state(r.eutectic,ids,'eutectic');}else cause(r.eutecticRejection!,'eutectic');
  if(r.branches.length!==2)fail('branches');
  let points=0,gaps=0;
  r.branches.forEach((b,k)=>{
    const where=`branch ${k}`,solid=r.solids[k],id=ids[k];
    exact(b,['componentId','requested','points','rejected','breaks'],where);
    if(b.componentId!==comps[k].id||b.requested!==s.points||![b.points,b.rejected,b.breaks].every(Array.isArray))fail(`${where}: structure`);
    b.points.forEach(p=>exact(p,[...STATE,'index'],`${where}, point`));b.points.forEach(p=>state(p,[id],`${where}, point ${p.index}`));
    b.rejected.forEach(p=>{temperature(p,`${where}, rejected`);cause(p,`${where}, rejected`,[...TEMPERATURE,'index']);});
    const grid=[...b.points,...b.rejected].sort((p,q)=>p.index-q.index);
    if(grid.length!==s.points||grid.some((p,j)=>p.index!==j))fail(`${where}: every requested point is published or rejected once`);
    if(b.points.some((p,j)=>j>0&&p.index<=b.points[j-1].index)||grid.some((p,j)=>j>0&&p.T>=grid[j-1].T))fail(`${where}: order`);
    if(grid[0].T!==solid.upperLimit.T||Math.abs(grid[grid.length-1].T-(r.eutectic??solid.lowerLimit).T)>1e-9)fail(`${where}: ends`);
    const last=b.points[b.points.length-1];
    if(r.eutectic&&last?.index===s.points-1&&Math.abs(last.liquid[id]-r.eutectic.liquid[id])>SAME_LIQUID)fail(`${where}: does not end at the eutectic liquid`);
    if(b.points[0]?.index===0&&solid.upperLimit.kind==='melting_point'&&b.points[0].liquid[id]!==1)fail(`${where}: the melting point is the pure species`);
    for(const x of b.breaks){cause(x,`${where}, break`,['after']);if(![x.after,x.after+1].every(j=>b.points.some(p=>p.index===j)))fail(`${where}: a break lies between two published points`);}
    points+=b.points.length;gaps+=b.rejected.length+b.breaks.length;
  });
  if(r.regions.length&&!r.eutectic)fail('regions without a eutectic');
  const seen=[...r.regions.map(x=>x.id),...r.regionsOmitted.map(x=>x.id)];
  if(new Set(seen).size!==seen.length||seen.some(x=>!REGIONS.includes(x))||r.eutectic&&seen.length!==REGIONS.length)fail('regions');
  r.regionsOmitted.forEach(x=>cause(x,'region',['id']));
  const phases:Record<SleRegionId,string[]>={'liquid':['liquid'],'solid-0-liquid':[`solid:${ids[0]}`,'liquid'],'solid-1-liquid':[`solid:${ids[1]}`,'liquid'],'solid-solid':[`solid:${ids[0]}`,`solid:${ids[1]}`]};
  for(const x of r.regions){
    exact(x,['id','phases','anchor','evidence'],'region');exact(x.anchor,[...TEMPERATURE,'x'],'region anchor');temperature(x.anchor,'region');
    if(JSON.stringify(x.phases)!==JSON.stringify(phases[x.id])||!text(x.evidence)||!finite(x.anchor.x)||x.anchor.x<=0||x.anchor.x>=1||(x.id==='solid-solid')!==(x.anchor.T<r.eutectic!.T))fail(`region ${x.id}`);
    // The state must lie on its own side: S1 + L richer in the first species than the eutectic, S2 + L poorer, each
    // below the melting point of its solid; the liquid below both; two solids only where both records apply.
    const T=x.anchor.T,xe=r.eutectic!.liquid[ids[0]],[a,b]=r.solids;
    const inside={'liquid':T<Math.min(a.upperLimit.T,b.upperLimit.T),'solid-0-liquid':x.anchor.x>xe&&T<a.upperLimit.T,'solid-1-liquid':x.anchor.x<xe&&T<b.upperLimit.T,'solid-solid':T>Math.max(a.lowerLimit.T,b.lowerLimit.T)}[x.id];
    if(!inside)fail(`region ${x.id}: the labelled state lies in another region`);
  }
  shown.sort((a,b)=>a.T-b.T);
  if(shown.some((t,k)=>k>0&&(t.T===shown[k-1].T?t.TDisplay!==shown[k-1].TDisplay:t.TDisplay<shown[k-1].TDisplay)))fail('display temperatures do not follow the temperatures in K');
  const complete=!!r.eutectic&&gaps===0&&!r.regionsOmitted.length;
  if(r.status!==(points===0?'no_points':complete?'ok':'partial')||(r.diagnostics.length===0)!==complete)fail('status contradicts its content');
  return r;
}

/** Agreement of the eutectic liquid solved from either branch: both states pass a 1e-10 saturation certificate. */
const SAME_LIQUID=1e-6;

const API=(process.env.NEXT_PUBLIC_API_URL??'http://localhost:8004')+'/modelo/sle-diagrams';
async function query(path:string,body?:SleRequest,signal?:AbortSignal,budgetMs=20000){
  const timeout=AbortSignal.timeout(budgetMs);
  const r=await fetch(API+path,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json'}:undefined,body:body?JSON.stringify(body):undefined,cache:'no-store',signal:signal?AbortSignal.any([signal,timeout]):timeout});
  if(r.status===404)throw new Error('The solid-liquid diagram service is not available in this backend.');
  if(!r.ok||!r.headers.get('content-type')?.includes('application/json'))throw new Error(`Solid-liquid diagram service unavailable (HTTP ${r.status}).`);
  return r.json() as Promise<unknown>;
}
export async function sleCapabilities(signal?:AbortSignal){return readSleCapabilities(await query('/capabilities',undefined,signal));}
export async function traceSle(s:SleRequest,signal?:AbortSignal,budgetSeconds=80){return readSleResponse(await query('',s,signal,1000*budgetSeconds),s);}

export function prepareSleRequest(model:SleModelId,cas:[string,string],P:CantidadEstado,temperatureUnit:SleTemperatureUnit,points:number,requestId:string):SleRequest{
  if(cas[0]===cas[1])throw new Error('Choose two different species.');
  const request:SleRequest={revision:1,requestId,operation:SLE_OPERATION,liquidModel:{id:model,version:'1'},components:cas.map((c,k)=>({id:k+1,identidadQuimica:{cas:c}})),condition:{P},temperatureUnit,points};
  const paths=sleRequestIssues(request).map(x=>x.path);
  if(paths.some(p=>p.startsWith('condition')))throw new Error('Enter a positive absolute pressure.');
  if(paths.includes('points'))throw new Error(`Enter an integer number of points between ${SLE_POINTS.min} and ${SLE_POINTS.max}.`);
  if(paths.length)throw new Error(`The request is not valid at ${paths.join(', ')}.`);
  return request;
}
export const isDiagram=(r:SleResponse):r is SleDiagram=>!REJECTED.includes(r.status);

export type SleMark={x:number;y:number;index:number;point:SlePoint};
export type SleSeries={id:string;label:string;marks:SleMark[];segments:SleMark[][]};
export type SlePlot={xLabel:string;yLabel:string;unit:string;series:SleSeries[];melting:{x:number;y:number;label:string}[];eutectic?:{x:number;y:number};regions:{id:SleRegionId;x:number;y:number;label:string}[];limits:{id:string;y:number;label:string}[]};
/** Projection of the published values onto the axes: x is the published fraction of the first component, y the
 * published display temperature. A segment joins only consecutive certified points with no published break. */
export function slePlot(r:SleDiagram):SlePlot{
  const first=String(r.identity.components[0].id),unit=SLE_UNIT_LABEL[r.units.TDisplay];
  const label:Record<SleRegionId,string>={'liquid':'L','solid-0-liquid':'S₁ + L','solid-1-liquid':'S₂ + L','solid-solid':'S₁ + S₂'};
  return {xLabel:`${r.identity.components[0].name} mole fraction [mol/mol]`,yLabel:`Temperature [${unit}]`,unit,
    series:r.branches.map((b,k)=>{
      const marks=b.points.map(p=>({x:p.liquid[first],y:p.TDisplay,index:p.index,point:p})),segments:SleMark[][]=[];
      marks.forEach((m,j)=>{if(j&&m.index===marks[j-1].index+1&&!b.breaks.some(x=>x.after===marks[j-1].index))segments[segments.length-1].push(m);else segments.push([m]);});
      return {id:`liquidus-${b.componentId}`,label:`Liquidus of ${r.solids[k].name}`,marks,segments};
    }),
    melting:r.solids.map((s,k)=>({x:k===0?1:0,y:s.meltingPoint.TDisplay,label:`Melting point of ${s.name}`})),
    ...(r.eutectic?{eutectic:{x:r.eutectic.liquid[first],y:r.eutectic.TDisplay}}:{}),
    regions:r.regions.map(x=>({id:x.id,x:x.anchor.x,y:x.anchor.TDisplay,label:label[x.id]})),
    limits:r.solids.map(s=>({id:`limit-${s.componentId}`,y:s.lowerLimit.TDisplay,label:s.lowerLimit.kind==='solid_record'?`${s.name} record ends`:'liquid model range ends'}))};
}

/** Published values only, at full precision. */
export function sleCsv(r:SleDiagram):string{
  const ids=r.identity.components.map(c=>String(c.id)),name=(id:number)=>r.identity.components.find(c=>c.id===id)!.name;
  const cell=(v:string|number|null)=>v===null?'':typeof v==='number'?String(v):`"${v.replaceAll('"','""')}"`;
  const certified=(p:SleState)=>[...ids.map(i=>p.liquid[i]),...ids.map(i=>p.certificate.tmSolid[i]),p.certificate.tpdMin,p.certificate.status];
  const blank=[null,null,null,null,null];
  const rows:(string|number|null)[][]=[['row','solid','index','T [K]',`T [${r.units.TDisplay}]`,...ids.map(i=>`x ${name(Number(i))} [mol/mol]`),...ids.map(i=>`tm solid ${name(Number(i))}`),'liquid tpd min','status','note']];
  for(const s of r.solids)rows.push(['melting point',s.name,null,s.meltingPoint.T,s.meltingPoint.TDisplay,...blank,'data',`${s.polymorph}; ${Object.entries(s.sources).map(([k,v])=>`${k}: ${v}`).join('; ')}`]);
  for(const b of r.branches){
    for(const p of b.points)rows.push(['liquidus',name(b.componentId),p.index,p.T,p.TDisplay,...certified(p),b.breaks.find(x=>x.after===p.index)?.message??'']);
    for(const p of b.rejected)rows.push(['gap',name(b.componentId),p.index,p.T,p.TDisplay,...blank,p.cause,p.message]);
  }
  if(r.eutectic)rows.push(['eutectic',null,null,r.eutectic.T,r.eutectic.TDisplay,...certified(r.eutectic),'']);
  return rows.map(row=>row.map(cell).join(',')).join('\n');
}
