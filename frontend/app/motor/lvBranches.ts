import type {ContextoMuestraEquilibrio} from './contextoMuestraEquilibrio';
import type {CantidadEstado,ModeloEstado} from './contratoTermodinamica';
import type {Componente} from './materiaEstado';
import type {SustitucionDatosPuros} from './contratoCatalogo';

/** Liquid-vapour branches by arc length (F8b, contract revision 1, 27 December 2026).
 * Types, request preparation, strict reader and plot selection of POST /modelo/lv-branches
 * (backend/lv_branch_diagrams.py). Nothing here computes equilibrium, converts a unit, interpolates or joins two
 * segments: values, display units, certificates and marks are the backend's.
 * Description: docs/engine/equilibrium-diagrams.md section 6e. */
export const LV_BRANCH_REVISION=1;
export type LvOperation='isobaric'|'isothermal'|'envelope';
export type LvBranchKind='isobaric'|'isothermal'|'bubble'|'dew';
export type LvState='certified'|'unstable'|'failed';
export type LvDisplayUnits={T:string;P:string};
type Base={revision:1;requestId:string;components:Componente[];model:ModeloEstado;expectedModelFingerprint?:string;pureData?:SustitucionDatosPuros;displayUnits:LvDisplayUnits};
/** Binary T-xy at a fixed pressure. */
export type LvIsobaricRequest=Base&{operation:'isobaric';condition:{P:CantidadEstado}};
/** Binary P-xy at a fixed temperature. */
export type LvIsothermalRequest=Base&{operation:'isothermal';condition:{T:CantidadEstado}};
/** Bubble and dew curves of one overall composition, two or more components. Without a start temperature the trace
 * starts 1 K above the package's lower limit. */
export type LvEnvelopeRequest=Base&{operation:'envelope';composition:Record<string,number>;startTemperature?:CantidadEstado};
export type LvRequest=LvIsobaricRequest|LvIsothermalRequest|LvEnvelopeRequest;

export type LvCompetitor={kind:'liquid'|'vapor';composition:Record<string,number>;tm:number|null};
export type LvCertificate={state:LvState;
  residuals:{id:'common_support'|'equal_mu'|'normalization'|'phase_distinction';value:number;tolerance:number;scale:string;passes:boolean}[];
  stability:{state:'stable'|'unstable'|'not_tested';tmMinimum?:number|null;tolerance?:number;trials?:number;competitor?:LvCompetitor}};
export type LvPoint={id:string;s:number;T:number;P:number;display:{T:number;P:number};liquid:Record<string,number>;vapor:Record<string,number>;
  origin:'pure_end'|'envelope_start'|'continuation'|'turning_point'|'stability_boundary'|'domain_limit';certificate:LvCertificate};
export type LvSegment={id:string;state:LvState;pointIds:string[]};
export type LvBranch={id:string;kind:LvBranchKind;points:LvPoint[];segments:LvSegment[];
  end:{kind:'pure_component'|'domain_limit'|'budget'|'no_convergence';message:string}};
/** `located`: solved on the branch. `bracketed`: it lies between the two named points and its position was not solved.
 * `below_resolution`: a sign change smaller than the solver resolves (flat branch); not an extremum. */
export type LvTurningPoint={variable:'temperature'|'pressure';extremum:'minimum'|'maximum';status:'located'|'bracketed'|'below_resolution';
  located:boolean;
  /** d ln(variable)/ds at the traced points on each side; opposite signs. */
  slopes:[number,number];
  /** Located: the smaller, over its two sides, of the first resolved change of ln(variable). Otherwise: the most the weaker slope allows. */
  excursion:number;resolution:number;
  /** Largest |x - y| over the named points. */
  compositionGap:number};
export type LvMark={id:string;branchId:string;pointIds:string[];description:string}&(
  |{kind:'pure_end';componentId:number}|{kind:'start'|'interruption'}|{kind:'domain_limit';bound:string}
  |{kind:'azeotrope'|'turning_point';turningPoint:LvTurningPoint}
  |{kind:'stability_boundary';stabilityBoundary:{bracketArcLength:number;competitor:LvCompetitor|null}});
export type LvDiagnostic={code:string;status:'invalid'|'incomplete'|'unsupported';path:string;message:string;componentIds:number[]};
type Head={revision:1;requestId:string;operation:LvOperation;diagnostics:LvDiagnostic[]};
type Identity={model:ModeloEstado;modelFingerprint:string;querySignature:string;tracer:{id:string;version:string}};
export type LvRejection=Head&{status:'invalid'|'incomplete'|'unsupported';identity:{model:ModeloEstado|null;modelFingerprint:string|null;querySignature:null;tracer:{id:string;version:string}}};
export type LvResult=Head&{status:'complete'|'partial'|'no_branch';identity:Identity;
  condition:{components:{id:number;cas:string}[];fixed?:{variable:'T'|'P';value:number;display:number};composition?:Record<string,number>;startTemperature?:number|null};
  units:{T:'K';P:'Pa';display:LvDisplayUnits};branches:LvBranch[];marks:LvMark[];
  failures:{branch:string;cause:'no_start'|'not_evaluable'|'budget_exhausted';message:string}[];
  budget:{evaluations:number;seconds:number;limitSeconds:number;limitPointsPerBranch:number};method:string};
export type LvResponse=LvRejection|LvResult;
export type LvCapabilities={revision:1;operations:{id:LvOperation;components:{min:number;max:number|null}}[];
  packages:{model:ModeloEstado;componentsCAS:string[]}[];budget:{seconds:number;pointsPerBranch:number};displayUnits:{T:string[];P:string[]}};

function fail(message:string):never{throw new Error(`Incompatible liquid-vapour branch: ${message}.`);}
const text=(v:unknown):v is string=>typeof v==='string'&&v.length>0;
const finite=(v:unknown):v is number=>typeof v==='number'&&Number.isFinite(v);
const object=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);
const REJECTED=['invalid','incomplete','unsupported'],STATES=['certified','unstable','failed'];
const ORIGINS=['pure_end','envelope_start','continuation','turning_point','stability_boundary','domain_limit'];
const RESIDUALS=['common_support','equal_mu','normalization','phase_distinction'];

function composition(v:unknown,ids:string[],where:string){
  if(!object(v)||Object.keys(v).length!==ids.length||!ids.every(id=>finite(v[id])&&v[id]>=0&&v[id]<=1+1e-12))fail(`${where}: one mole fraction per component`);
  if(Math.abs(ids.reduce((s,id)=>s+(v[id] as number),0)-1)>1e-9)fail(`${where}: composition is not normalized`);
}
function competitor(c:LvCompetitor,ids:string[],where:string){
  if(!object(c)||!['liquid','vapor'].includes(c.kind)||(c.tm!==null&&!finite(c.tm)))fail(`${where}: competitor`);
  composition(c.composition,ids,`${where}: competitor`);
}
/** The published state must follow from its own residuals and stability. */
function certificate(c:LvCertificate,ids:string[],where:string){
  if(!object(c)||!STATES.includes(c.state)||!Array.isArray(c.residuals)||!object(c.stability))fail(`${where}: certificate`);
  for(const r of c.residuals){
    if(!RESIDUALS.includes(r.id)||!finite(r.value)||!finite(r.tolerance)||!text(r.scale)||typeof r.passes!=='boolean')fail(`${where}: residual`);
    if(r.passes!==(r.id==='phase_distinction'?r.value>r.tolerance:r.value<=r.tolerance))fail(`${where}: residual contradicts its value`);
  }
  const s=c.stability,solved=c.residuals.length===4&&new Set(c.residuals.map(r=>r.id)).size===4&&c.residuals.every(r=>r.passes);
  if(!['stable','unstable','not_tested'].includes(s.state))fail(`${where}: stability`);
  if(s.state!=='not_tested'){
    if(!finite(s.tolerance)||s.tolerance<=0||!Number.isInteger(s.trials)||s.trials!<1||(s.tmMinimum!==null&&!finite(s.tmMinimum)))fail(`${where}: stability`);
    if(s.tmMinimum!==null&&(s.state==='stable')!==(s.tmMinimum!>=-s.tolerance!))fail(`${where}: stability contradicts tm`);
    if((s.state==='unstable')!==!!s.competitor)fail(`${where}: an unstable point names its competitor`);
    if(s.competitor)competitor(s.competitor,ids,where);
  }
  if(c.state!==(!solved?'failed':s.state==='stable'?'certified':s.state==='unstable'?'unstable':'failed'))fail(`${where}: state contradicts its checks`);
}

function branch(b:LvBranch,ids:string[],s:LvRequest,limit:number){
  const where=`branch ${b?.id}`;
  if(!object(b)||!text(b.id)||!Array.isArray(b.points)||!b.points.length||!Array.isArray(b.segments)||!object(b.end)||!text(b.end.message))fail(where);
  if(!(s.operation==='envelope'?['bubble','dew']:[s.operation]).includes(b.kind))fail(`${where}: kind`);
  if(!['pure_component','domain_limit','budget','no_convergence'].includes(b.end.kind))fail(`${where}: end`);
  if(b.points.filter(p=>p.origin!=='turning_point'&&p.origin!=='stability_boundary').length>limit+1)fail(`${where}: more points than its budget`);
  b.points.forEach((p,k)=>{
    const at=`point ${p?.id}`;
    if(!object(p)||!text(p.id)||!finite(p.s)||!finite(p.T)||p.T<=0||!finite(p.P)||p.P<=0||!ORIGINS.includes(p.origin)||!object(p.display)||!finite(p.display.T)||!finite(p.display.P))fail(at);
    if(k&&!(p.s>b.points[k-1].s))fail(`${at}: arc length is not increasing`);
    composition(p.liquid,ids,`${at}/liquid`);composition(p.vapor,ids,`${at}/vapor`);certificate(p.certificate,ids,at);
    // Values already in the display unit are shown verbatim, so they must be the SI values when the units are SI.
    if((s.displayUnits.T==='K'&&p.display.T!==p.T)||(s.displayUnits.P==='Pa'&&p.display.P!==p.P))fail(`${at}: display value`);
    if(s.operation==='envelope'){
      const z=b.kind==='bubble'?p.liquid:p.vapor;
      if(ids.some(id=>Math.abs(z[id]-s.composition[id])>1e-9))fail(`${at}: another overall composition`);
    }
  });
  const states=new Map(b.points.map(p=>[p.id,p.certificate.state]));
  if(states.size!==b.points.length||JSON.stringify(b.segments.flatMap(g=>g.pointIds))!==JSON.stringify(b.points.map(p=>p.id)))fail(`${where}: segments do not partition its points`);
  b.segments.forEach((g,k)=>{
    if(!text(g.id)||!g.pointIds.length||g.pointIds.some(id=>states.get(id)!==g.state))fail(`${where}: segment state`);
    if(k&&g.state===b.segments[k-1].state)fail(`${where}: two consecutive segments of one state`);
  });
}

function mark(m:LvMark,branches:Map<string,LvBranch>,ids:string[],operation:LvOperation){
  const where=`mark ${m?.id}`,b=branches.get(m?.branchId);
  if(!object(m)||!text(m.id)||!b||!text(m.description)||!Array.isArray(m.pointIds)||!m.pointIds.length)fail(where);
  const points=m.pointIds.map(id=>b.points.find(p=>p.id===id)??fail(`${where}: point`));
  const extreme=(p:LvPoint)=>p===b.points[0]||p===b.points[b.points.length-1];
  let count=1;
  if(m.kind==='pure_end'){if(!extreme(points[0])||points[0].liquid[String(m.componentId)]!==1)fail(`${where}: pure component`);}
  else if(m.kind==='start'){if(points[0]!==b.points[0])fail(where);}
  else if(m.kind==='domain_limit'){if(!text(m.bound)||b.end.kind!=='domain_limit'||points[0]!==b.points[b.points.length-1])fail(where);}
  else if(m.kind==='interruption'){if(!['budget','no_convergence'].includes(b.end.kind)||points[0]!==b.points[b.points.length-1])fail(where);}
  else if(m.kind==='azeotrope'||m.kind==='turning_point'){
    const t=m.turningPoint;
    if(!object(t)||!['temperature','pressure'].includes(t.variable)||!['minimum','maximum'].includes(t.extremum)||!['located','bracketed','below_resolution'].includes(t.status)||![t.excursion,t.resolution,t.compositionGap].every(finite)||t.resolution<=0)fail(`${where}: turning point`);
    if(t.located!==(t.status==='located')||(t.status==='below_resolution')!==(t.excursion<=t.resolution))fail(`${where}: located contradicts its status`);
    if(!t.located)count=2;
    if(operation!=='envelope'&&t.variable!==(operation==='isobaric'?'temperature':'pressure'))fail(`${where}: the slice fixes this variable`);
    // The published end slopes have opposite signs, and their order is the kind of extremum.
    if(!Array.isArray(t.slopes)||t.slopes.length!==2||!t.slopes.every(finite)||t.slopes[0]===0||t.slopes[1]===0||(t.slopes[0]<0)===(t.slopes[1]<0)||(t.extremum==='minimum')!==(t.slopes[0]<0))fail(`${where}: extremum contradicts its slopes`);
    if(Math.max(...points.flatMap(p=>ids.map(id=>Math.abs(p.liquid[id]-p.vapor[id]))))!==t.compositionGap)fail(`${where}: composition gap`);
    const steps=b.points.filter(p=>p.origin!=='turning_point'&&p.origin!=='stability_boundary'),key=t.variable==='temperature'?'T' as const:'P' as const,sign=t.extremum==='minimum'?1:-1;
    if(t.located){
      const p=points[0],after=steps.findIndex(q=>q.s>p.s);
      if(p.origin!=='turning_point'||after<1)fail(`${where}: this point was not solved as a turning point`);
      if([steps[after-1],steps[after]].some(q=>sign*(q[key]-p[key])/p[key]<-t.resolution))fail(`${where}: its neighbours contradict the extremum`);
      if(operation!=='envelope'&&m.kind==='turning_point'&&p.certificate.state==='certified'&&t.compositionGap<=1e-6)fail(`${where}: an azeotrope published as a plain turning point`);
    }else if(points.length===2&&(steps.indexOf(points[0])<0||steps.indexOf(points[1])!==steps.indexOf(points[0])+1))fail(`${where}: the interval does not join consecutive points`);
    if(m.kind==='azeotrope'&&(!t.located||points[0].certificate.state!=='certified'||t.compositionGap>1e-6||ids.length!==2||ids.some(id=>Math.abs(points[0].liquid[id]-points[0].vapor[id])>1e-6)))fail(`${where}: not a certified azeotrope`);
  }else if(m.kind==='stability_boundary'){
    count=2;const q=m.stabilityBoundary;
    if(!object(q)||!finite(q.bracketArcLength)||q.bracketArcLength<0)fail(where);
    if(q.competitor)competitor(q.competitor,ids,where);
    if(points[0].certificate.state!=='certified'||points[1]?.certificate.state==='certified')fail(`${where}: sides`);
  }else fail(`mark kind ${(m as {kind:string}).kind}`);
  if(points.length!==count)fail(`${where}: ${count} point(s) expected`);
}

/** Strict reader: identity, structure and consistency of everything that will be drawn or exported. */
export function readLvBranches(raw:unknown,s:LvRequest):LvResponse{
  const r=raw as LvResponse;
  if(!object(r)||r.revision!==LV_BRANCH_REVISION||r.requestId!==s.requestId||r.operation!==s.operation||!object(r.identity))fail('identity or structure');
  if(!Array.isArray(r.diagnostics)||r.diagnostics.some(d=>!text(d.code)||typeof d.path!=='string'||!text(d.message)||!REJECTED.includes(d.status)||!Array.isArray(d.componentIds)))fail('diagnostic');
  if(!('branches' in r)){if(!REJECTED.includes(r.status)||!r.diagnostics.some(d=>d.status===r.status))fail('a rejection without its diagnostic');return r;}
  if(!['complete','partial','no_branch'].includes(r.status))fail('status');
  const i=r.identity;
  if(i.model?.id!==s.model.id||i.model.version!==s.model.version)fail('another package answered');
  if(!text(i.modelFingerprint)||!text(i.querySignature)||!text(i.tracer?.id))fail('fingerprint or signature');
  if(s.expectedModelFingerprint&&i.modelFingerprint!==s.expectedModelFingerprint)fail('another parameter fingerprint answered');
  const c=r.condition;
  if(!object(c)||!Array.isArray(c.components)||c.components.length!==s.components.length||c.components.some((x,k)=>x.id!==s.components[k].id||x.cas!==s.components[k].identidadQuimica?.cas))fail('components');
  const ids=c.components.map(x=>String(x.id));
  if(r.units?.T!=='K'||r.units.P!=='Pa'||r.units.display?.T!==s.displayUnits.T||r.units.display.P!==s.displayUnits.P)fail('units');
  if(s.operation==='envelope'){composition(c.composition,ids,'condition');if(ids.some(id=>c.composition![id]!==s.composition[id]))fail('another overall composition answered');}
  else{
    const variable=s.operation==='isobaric'?'P':'T',f=c.fixed,q=s.operation==='isobaric'?s.condition.P:s.condition.T;
    if(!f||f.variable!==variable||!finite(f.value)||f.value<=0||!finite(f.display))fail('fixed condition');
    if(q.unidad===(variable==='P'?'Pa':'K')&&f.value!==q.valor)fail('another fixed condition answered');
  }
  if(![r.branches,r.marks,r.failures].every(Array.isArray)||!text(r.method)||![r.budget?.evaluations,r.budget?.seconds,r.budget?.limitSeconds,r.budget?.limitPointsPerBranch].every(finite))fail('structure');
  for(const f of r.failures)if(!text(f.branch)||!['no_start','not_evaluable','budget_exhausted'].includes(f.cause)||!text(f.message))fail('failure');
  for(const b of r.branches){
    branch(b,ids,s,r.budget.limitPointsPerBranch);
    if(c.fixed&&b.points.some(p=>Math.abs((c.fixed!.variable==='P'?p.P:p.T)/c.fixed!.value-1)>1e-9))fail(`branch ${b.id}: another fixed condition`);
  }
  const byId=new Map(r.branches.map(b=>[b.id,b]));
  if(byId.size!==r.branches.length||new Set(r.marks.map(m=>m.id)).size!==r.marks.length)fail('duplicate identifiers');
  for(const m of r.marks)mark(m,byId,ids,s.operation);
  for(const b of r.branches){
    const kinds=r.marks.filter(m=>m.branchId===b.id&&['pure_end','domain_limit','interruption'].includes(m.kind)&&m.pointIds[0]===b.points[b.points.length-1].id).map(m=>m.kind);
    if(kinds.length!==1||kinds[0]!==(b.end.kind==='pure_component'?'pure_end':b.end.kind==='domain_limit'?'domain_limit':'interruption'))fail(`branch ${b.id}: its end is not marked`);
    b.segments.forEach((g,k)=>{
      const n=b.segments[k+1];
      if(n&&(g.state==='certified')!==(n.state==='certified')){
        const pair=[g.pointIds[g.pointIds.length-1],n.pointIds[0]];
        if(!r.marks.some(m=>m.kind==='stability_boundary'&&pair.every(id=>m.pointIds.includes(id))))fail(`branch ${b.id}: a certificate change without its mark`);
      }
    });
  }
  const broken=r.failures.length>0||r.branches.some(b=>['budget','no_convergence'].includes(b.end.kind));
  if(r.status!==(!r.branches.length?'no_branch':broken?'partial':'complete')||(!r.branches.length&&!r.failures.length))fail('status contradicts its branches');
  return r;
}

export function readLvCapabilities(raw:unknown):LvCapabilities{
  const c=raw as LvCapabilities;
  if(!object(c)||c.revision!==LV_BRANCH_REVISION||!Array.isArray(c.operations)||!Array.isArray(c.packages)||!finite(c.budget?.seconds)||c.budget.seconds<=0||![c.displayUnits?.T,c.displayUnits?.P].every(u=>Array.isArray(u)&&u.length&&u.every(text)))fail('capabilities');
  if(c.operations.some(o=>!['isobaric','isothermal','envelope'].includes(o.id)||!Number.isInteger(o.components?.min))||c.packages.some(p=>!text(p.model?.id)||!text(p.model.version)))fail('capabilities');
  return c;
}

const API=(process.env.NEXT_PUBLIC_API_URL??'http://localhost:8004')+'/modelo/lv-branches';
async function query(path:string,body?:LvRequest,signal?:AbortSignal,budgetMs=20000){
  const timeout=AbortSignal.timeout(budgetMs),r=await fetch(API+path,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json'}:undefined,body:body?JSON.stringify(body):undefined,cache:'no-store',signal:signal?AbortSignal.any([signal,timeout]):timeout});
  if(r.status===404)throw new Error('This backend does not publish liquid–vapour branches yet.');
  if(!r.ok||!r.headers.get('content-type')?.includes('application/json'))throw new Error(`Liquid–vapour branch service unavailable (HTTP ${r.status}).`);
  return r.json() as Promise<unknown>;
}
export async function lvCapabilities(signal?:AbortSignal){return readLvCapabilities(await query('/capabilities',undefined,signal));}
export async function traceLvBranches(s:LvRequest,signal?:AbortSignal,budgetMs=80000){return readLvBranches(await query('',s,signal,budgetMs),s);}

/** Request for the selected sample: its species, package, fingerprint and pure data are copied, never replaced. */
export function prepareLvRequest(m:ContextoMuestraEquilibrio,want:{operation:'isobaric';P:CantidadEstado}|{operation:'isothermal';T:CantidadEstado}|{operation:'envelope';composition:Record<string,number>;startTemperature?:CantidadEstado},displayUnits:LvDisplayUnits,requestId:string):LvRequest{
  const base:Base={revision:1,requestId,components:structuredClone(m.componentes),model:{id:m.modelo.id,version:m.modelo.version},displayUnits:{...displayUnits},...(m.huellaParametros?{expectedModelFingerprint:m.huellaParametros}:{}),...(m.datosPuros?{pureData:structuredClone(m.datosPuros)}:{})};
  if(want.operation==='isobaric')return {...base,operation:'isobaric',condition:{P:want.P}};
  if(want.operation==='isothermal')return {...base,operation:'isothermal',condition:{T:want.T}};
  return {...base,operation:'envelope',composition:{...want.composition},...(want.startTemperature?{startTemperature:want.startTemperature}:{})};
}

export type LvPlotPoint={id:string;x:number;y:number};
export type LvPlotLine={id:string;phase:'liquid'|'vapor';state:LvState;points:LvPlotPoint[]};
export type LvPlotMark={id:string;kind:LvMark['kind']|'bracketed_turning_point';label:string;points:LvPlotPoint[]};
export type LvPlot={xLabel:string;yLabel:string;unitInterval:boolean;lines:LvPlotLine[];marks:LvPlotMark[];flat:number};
const UNIT:Record<string,string>={degC:'°C',degF:'°F'};
export const lvUnit=(u:string)=>UNIT[u]??u;
/** Published coordinates verbatim: x and y against T or P for a binary slice, P against T for an envelope. One line
 * per segment and phase. Sign changes below the solver's resolution are counted, never drawn as extrema. */
export function lvPlot(r:LvResult,axisId:number,names:Record<string,string>):LvPlot{
  const envelope=r.operation==='envelope',id=String(axisId),u=r.units.display;
  if(!envelope&&!r.condition.components.some(c=>c.id===axisId))throw new Error('The axis component is not in the diagram.');
  const at=(b:LvBranch,p:LvPoint,phase:'liquid'|'vapor'):LvPlotPoint=>envelope?{id:p.id,x:p.display.T,y:p.display.P}:{id:p.id,x:p[phase][id],y:r.operation==='isobaric'?p.display.T:p.display.P};
  const phases=(b:LvBranch):('liquid'|'vapor')[]=>b.kind==='bubble'?['liquid']:b.kind==='dew'?['vapor']:['liquid','vapor'];
  const lines=r.branches.flatMap(b=>{const points=new Map(b.points.map(p=>[p.id,p]));return b.segments.flatMap(g=>phases(b).map(phase=>({id:`${g.id}/${phase}`,phase,state:g.state,points:g.pointIds.map(k=>at(b,points.get(k)!,phase))})));});
  const marks=r.marks.flatMap((m):LvPlotMark[]=>{
    const b=r.branches.find(x=>x.id===m.branchId)!,points=m.pointIds.map(k=>b.points.find(p=>p.id===k)!);
    if((m.kind==='turning_point'||m.kind==='azeotrope')&&m.turningPoint.status==='below_resolution')return [];
    const where=envelope?` (${b.kind})`:'',which=(b.points.find(p=>p.id===m.pointIds[0])!).certificate.state==='certified'?'':' (not an equilibrium)';
    const label=m.kind==='pure_end'?`Pure ${names[String(m.componentId)]??m.componentId}`
      :m.kind==='azeotrope'?`Azeotrope · ${m.turningPoint.extremum} ${m.turningPoint.variable}`
      :m.kind==='turning_point'?`${m.turningPoint.extremum==='minimum'?'Minimum':'Maximum'} ${m.turningPoint.variable}${m.turningPoint.located?which:', not located'}${where}`
      :m.kind==='stability_boundary'?`Stability limit${m.stabilityBoundary.competitor?` · another ${m.stabilityBoundary.competitor.kind} appears`:''}${where}`
      :m.kind==='domain_limit'?`Package limit${where}`:m.kind==='start'?`Trace start${where}`:`Interrupted${where}`;
    const kind=m.kind==='turning_point'&&!m.turningPoint.located?'bracketed_turning_point' as const:m.kind;
    // The first point of a stability boundary is the last certified one; the second only bounds it.
    const drawn=m.kind==='stability_boundary'?points.slice(0,1):points;
    return phases(b).map(phase=>({id:`${m.id}/${phase}`,kind,label,points:drawn.map(p=>at(b,p,phase))}));
  });
  const y=r.operation==='isobaric'?`Temperature / ${lvUnit(u.T)}`:`Pressure / ${lvUnit(u.P)}${u.P==='Pa'?'':' abs.'}`;
  return {xLabel:envelope?`Temperature / ${lvUnit(u.T)}`:`x, y · ${names[id]??id} [mol/mol]`,yLabel:y,unitInterval:!envelope,lines,marks,
    flat:r.marks.filter(m=>m.kind==='turning_point'&&m.turningPoint.status==='below_resolution').length};
}

const cell=(v:unknown)=>{const t=v===null||v===undefined?'':String(v);return /[",\n\r]/.test(t)?`"${t.replaceAll('"','""')}"`:t;};
/** One row per published point with its segment, certificate and marks; numbers verbatim. */
export function lvCsv(r:LvResult):string{
  const ids=r.condition.components,u=r.units.display;
  const head=['branch','kind','segment','point','arc_length','T [K]','P [Pa]',`T [${u.T}]`,`P [${u.P}]`,...ids.map(c=>`x ${c.cas}`),...ids.map(c=>`y ${c.cas}`),'state','equal_mu [RT]','tm_minimum','origin','marks','located'];
  const rows=r.branches.flatMap(b=>{const segment=new Map(b.segments.flatMap(g=>g.pointIds.map(id=>[id,g.id] as const)));return b.points.map(p=>{
    const marks=r.marks.filter(m=>m.pointIds.includes(p.id));
    return [b.id,b.kind,segment.get(p.id),p.id,p.s,p.T,p.P,p.display.T,p.display.P,...ids.map(c=>p.liquid[String(c.id)]),...ids.map(c=>p.vapor[String(c.id)]),p.certificate.state,p.certificate.residuals.find(q=>q.id==='equal_mu')?.value,p.certificate.stability.tmMinimum,p.origin,
      marks.map(m=>'turningPoint' in m?`${m.kind}:${m.turningPoint.status}`:m.kind).join('; '),marks.flatMap(m=>'turningPoint' in m?[String(m.turningPoint.located)]:[]).join('; ')];
  });});
  return [head,...rows].map(row=>row.map(cell).join(',')).join('\r\n')+'\r\n';
}
