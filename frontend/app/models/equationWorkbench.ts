/** Storage and transport only; Python owns equation operations and dimensions. */
export const equationSourceRevision='physical-equation-graphs-8';
/** An expression being typed, with the quantities its positional identifiers (q_1, q_2, ...) referred to. */
export type ExpressionDraft={text:string;quantities?:{id:string;input:string}[]};
/** The same expression under the current identifiers: they are positions, so recording an operation can renumber them.
 * A quantity that no longer exists keeps its internal identity, which Python rejects as unknown instead of binding another one. */
export function currentExpression(draft:ExpressionDraft,quantities?:{id:string;input:string}[]):string{
  if(!draft.quantities||!quantities||draft.quantities===quantities)return draft.text;
  const before=new Map(draft.quantities.map(q=>[q.input,q.id])),after=new Map(quantities.map(q=>[q.id,q.input]));
  return draft.text.replace(/\b[A-Za-z][A-Za-z0-9_]*\b/g,name=>{const id=before.get(name);return id===undefined?name:after.get(id)??id;});
}
export type EquationFamily='matter'|'momentum'|'energy'|'thermodynamics'|'signal';
/** `ranges` states the published validity in numbers; Python compares it with the recorded domains. */
export type SourceRange={symbol:string;lower:string;upper:string;unit:string};
export type RelationSource={kind:string;citation:string;validRange:string;url?:string;table?:string;ranges?:SourceRange[]};
export type SpatialInterval={lower:string;upper:string;lowerOpen:boolean;upperOpen:boolean;endpointUnit?:string};
export type SpatialPart={name:string;coordinate:string;end:'lower'|'upper'};
export type EquationOperation={kind:string;family:EquationFamily;sources?:string[];symbol?:string;relation?:string;name?:string;unit?:string;left?:string;right?:string;reason?:string;dependencies?:string[];relationKind?:'definition'|'constitutive'|'constraint';source?:RelationSource;sourceSignatures?:Record<string,string>;domain?:string;domains?:string[];lower?:string;upper?:string;lowerOpen?:boolean;upperOpen?:boolean;endpointUnit?:string;applySigns?:true;
  chart?:'cartesian'|'cylindrical'|'spherical';coordinates?:string[];intervals?:SpatialInterval[];parts?:SpatialPart[];boundary?:string;form?:'value'|'flux'|'gradient';conditionKind?:'initial'|'dirichlet'|'neumann'|'robin'|'continuity';coefficient?:string;potential?:string;time?:string;instant?:string;instantUnit?:string;neighborBoundary?:string;neighborSymbol?:string;extensive?:string[];surfaces?:{rate:string;temperature:string}[];held?:string[];/** Velocity or flux-law coefficients, and the flux that a condition closes. */components?:string[];closes?:'inlet'|'outlet'|'closed'|'total'|'diffusive'};
export type EquationWorkbench={format:'rage.equation-workbench';version:1;operations:EquationOperation[];cursor:number;/** Replaced operations, each with the ones it re-pinned, before and after. */edits?:OperationEdits};
export type OperationEdits={entries:{operation:number;reason:string;changes:{operation:number;before:EquationOperation;after:EquationOperation}[]}[];cursor:number};
/** What Python says an operation states, and what replacing an earlier one does to it. */
export type EditedState={latex:string;conditions:string[];units:string[]};
export type SourceEditRow={operation:number;title:string;status:'edited'|'unchanged'|'changed'|'failing';before:EditedState;after:EditedState|null;undone?:true;message?:string};
export type SourceEdit={operation:number;recordable:boolean;recorded:boolean;rows:SourceEditRow[]};
export type EquationRow={id:string;title:string;family:EquationFamily;ownerId:string;kind:string;dependent:boolean;current:boolean;latex:string;/** State quantities of this equation, named by Python. */stateQuantityIds?:string[];derivation:{rule:string;inputIds:string[];beforeLatex:string[];assumptions:string[];branches?:{latex:string;admitted:boolean}[]}};
export type SpatialRow={equationId:string;coordinates:string[];fields:string[];operators:string[]};
/** PDE-4 publication block: Python's spatial model handed to Transform; Solve rejects it until discretization exists (F7). */
export type SpatialPublication={format:'rage.spatial-publication';version:1;requiresDiscretization:true;handoff:'transform';solve:{accepted:false;code:'requires_discretization'};
  domains:{id:string;chart:'cartesian'|'cylindrical'|'spherical';coordinates:{name:string;lower:string;upper:string;unit:string;lowerOpen:boolean;upperOpen:boolean}[];parts:{name:string;coordinate:string;end:'lower'|'upper';point:string;outwardNormal:1|-1}[]}[];
  fieldEquations:SpatialRow[];conditions:SpatialRow[];findings:(SpatialRow&{message:string})[];matematico:Record<string,unknown>|null;adapterFindings:{code:string;message:string;equationId:string|null}[];values:Record<string,{value:string;unit:string|null}>;
  /** Only with a given velocity, a directional flux law or a condition on a named flux. */transport?:{velocities:{equationId:string;axes:string[];components:string[]}[];fluxLaws:{equationId:string;directional:boolean;axes:string[]}[];conditions:{equationId:string;closes:string;flux:'total'|'diffusive'}[]}};
export type EquationWorkbenchReport={format:'rage.equation-workbench-report';version:1;modelId:string;draft?:boolean;replay?:{completed:number;failedOperation:number;message:string};definition:EquationWorkbench;findings?:{ownerId:string;family:EquationFamily;message:string}[];equations:EquationRow[];quantities:{id:string;input:string;latex:string;unit:string|null;coordinate:boolean;name:string}[];execution:{supported:boolean;reason:string};spatial?:SpatialPublication;sourceEdit?:SourceEdit};
const spatialKinds=['declare_spatial_domain','restrict_to_boundary','expand_normal_derivative','declare_condition','declare_fourier_law','expand_spatial_operators','localize_by_homogeneity'];
/** Second-law rules (F5) and their required inputs, mirroring core/mathematics/second_law.py. Python decides every step. */
export const secondLawRequired:Record<string,string[]>={declare_entropy_balance:['sources','relation','symbol','reason'],close_boundary:['sources','symbol','reason'],factor_uniform:['sources'],substitute_integral:['sources','relation'],partition_boundary:['sources','symbol','surfaces','reason'],process_rate:['sources','symbol','reason'],integrate_inequality:['sources','domains'],apply_inequality:['sources','domains'],equilibrium_condition:['sources','symbol','domains','reason']};
/** Transport rules (D1) and their required inputs, mirroring core/mathematics/transport.py. */
export const transportRequired:Record<string,string[]>={sum_components:['sources','symbol','reason'],declare_velocity:['sources','symbol','chart','components','reason'],reduce_advection:['sources','relation'],declare_flux_law:['sources','symbol','potential','components','reason'],apply_heat_capacity:['sources','symbol','potential','coefficient','reason'],declare_flux_condition:['sources','domains','boundary','closes','reason']};
const closesFields:Record<string,string[]>={inlet:['symbol','right'],outlet:[],closed:[],total:['right'],diffusive:['right']};
const needs=(kind:string,field:string)=>(secondLawRequired[kind]??transportRequired[kind])?.includes(field)??false;
const kinds=['combine','substitute','isolate','expand','factor','differentiate','integrate','volume_integrate','gauss','reynolds','zero','apply_zero','declare_symbol','declare_function','change_dependencies','declare_relation','declare_rate','multiply','divide','state_variation','state_derivative','declare_domain',...spatialKinds,...Object.keys(secondLawRequired),...Object.keys(transportRequired)];
const spatialFields=['chart','coordinates','intervals','parts'],boundaryFields=['boundary','form'],conditionFields=['conditionKind','coefficient','potential','time','instant','instantUnit','neighborBoundary','neighborSymbol'];
const partName=/^[A-Za-z][A-Za-z0-9_]{0,40}$/;
const conditionForms:Record<string,string[]>={initial:['value'],dirichlet:['value'],neumann:['gradient','flux'],robin:['gradient','flux'],continuity:['value','flux']};
/** Shape of the PDE-1/2/3 rules, mirroring core/mathematics/contract.py; Python still replays and checks every operation. */
function readSpatialOperation(op:Record<string,unknown>){
  const kind=op.kind as string;
  if(spatialFields.some(k=>Object.hasOwn(op,k))&&kind!=='declare_spatial_domain'&&!(['declare_velocity','declare_flux_law'].includes(kind)&&spatialFields.every(k=>k==='chart'||!Object.hasOwn(op,k))))throw new Error('Chart, coordinates, intervals and boundary parts belong only to spatial domain declarations.');
  if(boundaryFields.some(k=>Object.hasOwn(op,k))&&!['restrict_to_boundary','declare_condition'].includes(kind)&&!(kind==='declare_flux_condition'&&!Object.hasOwn(op,'form')))throw new Error('Boundary parts and restriction forms belong only to boundary restrictions and conditions.');
  if(conditionFields.some(k=>Object.hasOwn(op,k))&&kind!=='declare_condition'&&!conditionFields.filter(k=>Object.hasOwn(op,k)).every(k=>(kind==='declare_flux_law'?['potential']:['declare_fourier_law','apply_heat_capacity'].includes(kind)?['potential','coefficient']:[]).includes(k)))throw new Error('Condition fields belong only to typed condition declarations.');
  for(const k of ['boundary','neighborBoundary'])if(Object.hasOwn(op,k)&&(typeof op[k]!=='string'||!partName.test(op[k] as string)))throw new Error('Name a declared boundary part of the spatial domain.');
  for(const k of ['potential','time','neighborSymbol','coefficient','instant','instantUnit'])if(Object.hasOwn(op,k)&&(!string(op[k])||(op[k] as string).length>(['instant','instantUnit'].includes(k)?80:500)))throw new Error(`Invalid boundary condition field: ${k}.`);
  if(Object.hasOwn(op,'extensive')&&(kind!=='localize_by_homogeneity'||!Array.isArray(op.extensive)||!op.extensive.length||op.extensive.length>40||op.extensive.some(e=>!string(e)||e.length>160)||new Set(op.extensive).size!==op.extensive.length))throw new Error('Select the distinct extensive quantities of a homogeneous relation.');
  if(['restrict_to_boundary','expand_normal_derivative','expand_spatial_operators','volume_integrate','localize_by_homogeneity'].includes(kind)&&Array.isArray(op.domains)&&op.domains.length!==1)throw new Error('Select exactly one declared spatial domain.');
  if(kind==='declare_spatial_domain'&&spatialFields.every(k=>Object.hasOwn(op,k))){
    if(!['cartesian','cylindrical','spherical'].includes(op.chart as string))throw new Error('Select a supported orthogonal chart.');
    const coordinates=op.coordinates;if(!Array.isArray(coordinates)||coordinates.length<1||coordinates.length>3||coordinates.some(c=>!string(c)||c.length>160)||new Set(coordinates).size!==coordinates.length)throw new Error('Select one to three distinct active coordinates.');
    if(!Array.isArray(op.intervals)||op.intervals.length!==coordinates.length)throw new Error('Declare exactly one interval per active coordinate.');
    for(const value of op.intervals){const i=object(value,['lower','upper','lowerOpen','upperOpen'],['endpointUnit']);if(!string(i.lower)||i.lower.length>80||!string(i.upper)||i.upper.length>80||typeof i.lowerOpen!=='boolean'||typeof i.upperOpen!=='boolean'||i.endpointUnit!==undefined&&(!string(i.endpointUnit)||i.endpointUnit.length>80))throw new Error('Interval endpoints and openness must be explicit.');}
    if(!Array.isArray(op.parts)||op.parts.length>6)throw new Error('Declare at most six boundary parts.');
    for(const value of op.parts){const p=object(value,['name','coordinate','end']);if(typeof p.name!=='string'||!partName.test(p.name)||!coordinates.includes(p.coordinate)||!['lower','upper'].includes(p.end as string))throw new Error('A boundary part needs a name, an active coordinate and its lower or upper end.');}
  }
  if(kind==='declare_fourier_law'&&['potential','coefficient'].some(k=>!string(op[k])))throw new Error("Fourier's law names the temperature field and the thermal conductivity.");
  if(kind==='restrict_to_boundary'&&!['value','flux'].includes(op.form as string))throw new Error('Restrict to the boundary by value (trace) or by outward normal flux.');
  if(kind!=='declare_condition')return;
  const condition=op.conditionKind as string;if(!Object.hasOwn(conditionForms,condition))throw new Error('Classify the condition as initial, Dirichlet, Neumann, Robin or continuity.');
  const form=(op.form as string|undefined)??conditionForms[condition][0];if(!conditionForms[condition].includes(form))throw new Error(`A ${condition} condition does not accept the ${form} form.`);
  const allowed:Record<string,string[]>={initial:['time','instant','instantUnit'],dirichlet:[],neumann:[],robin:['coefficient','potential'],continuity:['neighborBoundary','neighborSymbol']};
  if(conditionFields.some(k=>k!=='conditionKind'&&Object.hasOwn(op,k)&&!allowed[condition].includes(k)))throw new Error(`This field does not belong to a ${condition} condition.`);
  if(condition==='initial'?Object.hasOwn(op,'boundary')||!Object.hasOwn(op,'time')||!Object.hasOwn(op,'instant'):!Object.hasOwn(op,'boundary'))throw new Error('An initial condition names its time and instant; a boundary condition names its oriented boundary part.');
  if(Object.hasOwn(op,'instantUnit')&&!Object.hasOwn(op,'instant'))throw new Error('An instant unit needs its instant.');
  if(condition==='robin'&&(!Object.hasOwn(op,'coefficient')||(form==='flux')!==Object.hasOwn(op,'potential')))throw new Error('A Robin condition needs its coefficient, and its flux form names the potential field.');
  const domains=Array.isArray(op.domains)?op.domains.length:0;
  if(condition==='continuity'?!Object.hasOwn(op,'neighborBoundary')||!Object.hasOwn(op,'neighborSymbol')||Object.hasOwn(op,'right')||domains!==2:!Object.hasOwn(op,'right')||domains!==1)throw new Error('A condition names its prescribed value and one domain, or a continuity condition its neighbour and two domains.');
}
function readTransportOperation(op:Record<string,unknown>){
  const kind=op.kind as string,count=Array.isArray(op.components)?op.components.length:0;
  if(Object.hasOwn(op,'components')&&(!(kind==='declare_velocity'?[3]:kind==='declare_flux_law'?[1,3,6]:[]).includes(count)||(op.components as unknown[]).some(c=>!string(c)||c.length>500)))throw new Error('Give the three components of a velocity, or one, three or six coefficients of a flux law.');
  if(kind==='declare_flux_law'&&(count>1)!==Object.hasOwn(op,'chart'))throw new Error('A flux law with a direction names the chart of its coefficients; an isotropic one does not.');
  if(['declare_velocity','declare_flux_law'].includes(kind)&&Object.hasOwn(op,'chart')&&!['cartesian','cylindrical','spherical'].includes(op.chart as string))throw new Error('Select a supported orthogonal chart.');
  if(kind!=='declare_flux_condition'){if(Object.hasOwn(op,'closes'))throw new Error('Only a condition on a flux says which flux it closes.');return;}
  if(typeof op.closes!=='string'||!Object.hasOwn(closesFields,op.closes))throw new Error('Say which flux the condition closes.');
  if(['symbol','right'].some(k=>Object.hasOwn(op,k)!==closesFields[op.closes as string].includes(k))||!Array.isArray(op.domains)||op.domains.length!==1)throw new Error('An inlet names the transported field and its value; a given flux names its value; an outlet or a closed side has neither.');
}
function readSecondLawOperation(op:Record<string,unknown>){
  const kind=op.kind as string;
  if(Object.hasOwn(op,'surfaces')){
    if(kind!=='partition_boundary'||!Array.isArray(op.surfaces)||!op.surfaces.length||op.surfaces.length>12)throw new Error('Name between one and twelve surfaces, only in a boundary partition.');
    for(const value of op.surfaces){const s=object(value,['rate','temperature']);if([s.rate,s.temperature].some(v=>!string(v)||v.length>160))throw new Error('Each surface needs its outward rate and its uniform temperature.');}
    if(new Set(op.surfaces.map(s=>s.rate)).size!==op.surfaces.length)throw new Error('Each surface has its own outward rate.');
  }
  if(['integrate_inequality','apply_inequality'].includes(kind)&&(!Array.isArray(op.domains)||op.domains.length!==1))throw new Error('Select exactly one recorded nonnegative domain.');
}
function readSpatialPublication(value:unknown,equations:Set<string>):SpatialPublication{
  const o=object(value,['format','version','requiresDiscretization','handoff','solve','domains','fieldEquations','conditions','findings','matematico','adapterFindings','values'],['transport']);
  const solve=object(o.solve,['accepted','code']);
  if(o.format!=='rage.spatial-publication'||o.version!==1||o.requiresDiscretization!==true||o.handoff!=='transform'||solve.accepted!==false||solve.code!=='requires_discretization')throw new Error('Invalid spatial publication.');
  if(!Array.isArray(o.domains)||!o.domains.length)throw new Error('A spatial publication names its declared domains.');
  for(const value of o.domains){const d=object(value,['id','chart','coordinates','parts']);if(!string(d.id)||!['cartesian','cylindrical','spherical'].includes(d.chart as string)||!Array.isArray(d.coordinates)||!Array.isArray(d.parts))throw new Error('Invalid spatial domain.');
    for(const c of d.coordinates){const x=object(c,['name','lower','upper','unit','lowerOpen','upperOpen']);if(!['name','lower','upper','unit'].every(k=>string(x[k]))||typeof x.lowerOpen!=='boolean'||typeof x.upperOpen!=='boolean')throw new Error('Invalid spatial coordinate interval.');}
    for(const p of d.parts){const x=object(p,['name','coordinate','end','point','outwardNormal']);if(!string(x.name)||!string(x.coordinate)||!['lower','upper'].includes(x.end as string)||!string(x.point)||(x.end==='lower'?x.outwardNormal!==-1:x.outwardNormal!==1))throw new Error('Invalid oriented boundary part.');}}
  const rows=(name:string,message:boolean)=>{const list=o[name];if(!Array.isArray(list))throw new Error('Invalid spatial rows.');for(const value of list){const r=object(value,['equationId','coordinates','fields','operators'],message?['message']:[]);if(!string(r.equationId)||!equations.has(r.equationId)||['coordinates','fields','operators'].some(k=>!Array.isArray(r[k])||(r[k] as unknown[]).some(v=>!string(v)))||message&&!string(r.message))throw new Error('A spatial row must name an equation of this report.');}};
  if(Object.hasOwn(o,'transport')){
    const t=object(o.transport,['velocities','fluxLaws','conditions']),lists=[t.velocities,t.fluxLaws,t.conditions];
    if(lists.some(list=>!Array.isArray(list)))throw new Error('Invalid transport record.');
    const texts=(value:unknown)=>Array.isArray(value)&&value.every(string)&&[0,3].includes(value.length),known=(id:unknown)=>string(id)&&equations.has(id);
    for(const value of t.velocities as unknown[]){const v=object(value,['equationId','axes','components']);if(!known(v.equationId)||!texts(v.axes)||!texts(v.components))throw new Error('Invalid given velocity.');}
    for(const value of t.fluxLaws as unknown[]){const l=object(value,['equationId','directional','axes']);if(!known(l.equationId)||typeof l.directional!=='boolean'||!texts(l.axes))throw new Error('Invalid flux law record.');}
    for(const value of t.conditions as unknown[]){const c=object(value,['equationId','closes','flux']);if(!known(c.equationId)||!Object.hasOwn(closesFields,c.closes as string)||c.flux!==(['outlet','diffusive'].includes(c.closes as string)?'diffusive':'total'))throw new Error('Invalid condition on a flux.');}
  }
  rows('fieldEquations',false);rows('conditions',false);rows('findings',true);
  if(!(o.fieldEquations as unknown[]).length)throw new Error('A spatial publication has at least one field equation.');
  if(o.matematico!==null&&(!o.matematico||typeof o.matematico!=='object'||Array.isArray(o.matematico)))throw new Error('Invalid nondimensional document.');
  if(!Array.isArray(o.adapterFindings)||o.adapterFindings.some(value=>{const f=object(value,['code','message','equationId']);return !string(f.code)||!string(f.message)||f.equationId!==null&&!string(f.equationId);})||(o.matematico===null)!==(o.adapterFindings.length>0))throw new Error('Invalid adapter findings.');
  if(!o.values||typeof o.values!=='object'||Array.isArray(o.values)||Object.values(o.values).some(value=>{const v=object(value,['value','unit']);return !string(v.value)||v.unit!==null&&!string(v.unit);}))throw new Error('Invalid exact endpoint values.');
  return o as unknown as SpatialPublication;
}
const families=['matter','momentum','energy','thermodynamics','signal'];
function object(value:unknown,required:string[],optional:string[]=[]):Record<string,unknown>{if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('Expected an equation operation object.');const o=value as Record<string,unknown>;if(required.some(k=>!Object.hasOwn(o,k))||Object.keys(o).some(k=>!required.includes(k)&&!optional.includes(k)))throw new Error('Unknown or missing equation operation fields.');return o;}
// Text with something besides the blanks of Python's str.strip. JavaScript's trim also removes U+FEFF and keeps U+001C to U+001F and U+0085.
const string=(v:unknown):v is string=>typeof v==='string'&&/[^\t-\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/.test(v);
/** Shape of the additive edit record, mirroring core/mathematics/contract.py. */
function readEdits(value:unknown){
  const record=object(value,['entries','cursor']);
  if(!Array.isArray(record.entries)||!record.entries.length||record.entries.length>100||!Number.isInteger(record.cursor)||(record.cursor as number)<0||(record.cursor as number)>record.entries.length)throw new Error('Invalid record of edited operations.');
  for(const item of record.entries){
    const entry=object(item,['operation','reason','changes']);
    if(!string(entry.reason)||entry.reason.length>500||!Array.isArray(entry.changes)||!entry.changes.length||entry.changes.length>400)throw new Error('An edit states its reason and the operations it changed.');
    const changes=entry.changes.map(change=>object(change,['operation','before','after'])),positions=changes.map(change=>change.operation as number);
    if(positions.some((n,index)=>!Number.isInteger(n)||n<1||n>400||index>0&&n<=positions[index-1])||positions[0]!==entry.operation)throw new Error('An edit starts at its replaced operation and lists later ones in order.');
    for(const side of ['before','after'])readEquationWorkbench({format:'rage.equation-workbench',version:1,operations:changes.map(change=>change[side]),cursor:0});
  }
}
function readRanges(value:unknown){
  const fail=():never=>{throw new Error('Invalid relation source field: ranges.');};
  if(!Array.isArray(value)||!value.length||value.length>8)return fail();
  const fields=['symbol','lower','upper','unit'];
  for(const row of value as Record<string,unknown>[])if(!row||typeof row!=='object'||Object.keys(row).length!==4||fields.some(key=>!string(row[key])||(row[key] as string).length>(key==='symbol'?160:80)))fail();
  if(new Set((value as SourceRange[]).map(row=>row.symbol)).size!==value.length)fail();
}
export function readEquationWorkbench(value:unknown):EquationWorkbench{
  const o=object(value,['format','version','operations','cursor'],['edits']);
  if(Object.hasOwn(o,'edits'))readEdits(o.edits);
  if(o.format!=='rage.equation-workbench'||o.version!==1||!Array.isArray(o.operations)||o.operations.length>400||!Number.isInteger(o.cursor)||(o.cursor as number)<0||(o.cursor as number)>o.operations.length)throw new Error('Invalid equation workbench history.');
  for(const value of o.operations){const op=object(value,['kind','family'],['sources','symbol','relation','name','unit','left','right','reason','dependencies','relationKind','sourceSignatures','domain','domains','lower','upper','lowerOpen','upperOpen','endpointUnit','source','extensive','surfaces','held','applySigns','components','closes',...spatialFields,...boundaryFields,...conditionFields]);if(!kinds.includes(op.kind as string)||!families.includes(op.family as string))throw new Error('Unknown equation operation.');for(const k of ['symbol','relation','name','unit','left','right','reason','endpointUnit'])if(k in op&&(!string(op[k])||(op[k] as string).length>500))throw new Error('Invalid equation operation argument.');if(op.sources!==undefined&&(!Array.isArray(op.sources)||!op.sources.length||op.sources.length>160||op.sources.some(s=>!string(s))||new Set(op.sources).size!==op.sources.length))throw new Error('Invalid equation operation inputs.');if(op.dependencies!==undefined&&(!['declare_function','change_dependencies'].includes(op.kind as string)||!Array.isArray(op.dependencies)||op.dependencies.length>12||op.dependencies.some(d=>!string(d))||new Set(op.dependencies).size!==op.dependencies.length))throw new Error('Invalid quantity dependencies.');if(op.held!==undefined&&(op.kind!=='state_derivative'||!Array.isArray(op.held)||op.held.length>40||op.held.some(h=>!string(h)||h.length>160)||new Set(op.held).size!==op.held.length))throw new Error('Select the distinct quantities held in a partial derivative.');if(op.relationKind!==undefined&&(op.kind==='declare_relation'?!['definition','constitutive','constraint'].includes(op.relationKind as string):op.kind!=='declare_rate'||!['definition','constitutive'].includes(op.relationKind as string)))throw new Error('Invalid relation classification.');}
  const required:Record<string,string[]>={...secondLawRequired,...transportRequired,state_variation:['sources','symbol','right','reason'],state_derivative:['sources','symbol','held','reason'],declare_domain:['sources','symbol','domain','reason'],combine:['sources'],substitute:['sources','relation','symbol'],isolate:['sources','symbol'],expand:['sources'],factor:['sources'],differentiate:['sources','symbol'],integrate:['sources','symbol','name'],volume_integrate:['sources'],gauss:['sources'],reynolds:['sources'],zero:['sources','symbol','reason'],apply_zero:['sources','symbol','reason'],declare_symbol:['name','unit'],declare_function:['name','unit','dependencies'],change_dependencies:['sources','symbol','dependencies','reason'],declare_relation:['left','right','reason'],declare_rate:['symbol','right','reason'],multiply:['sources','right'],divide:['sources','right'],declare_spatial_domain:['sources','chart','coordinates','intervals','parts','reason'],restrict_to_boundary:['sources','domains','boundary','form'],expand_normal_derivative:['sources','domains'],declare_condition:['sources','domains','conditionKind','symbol','reason'],declare_fourier_law:['sources','symbol','potential','coefficient'],expand_spatial_operators:['sources','domains'],localize_by_homogeneity:['sources','domains','symbol','extensive','reason']};
  for(const op of o.operations as EquationOperation[]){if(required[op.kind].some(key=>!Object.hasOwn(op,key))||!['combine','sum_components'].includes(op.kind)&&op.sources&&op.sources.length!==1)throw new Error('The equation operation is missing its required arguments.');}
  for(const op of o.operations as EquationOperation[]){
    if(op.source!==undefined){if(!['declare_relation','declare_rate'].includes(op.kind)||op.relationKind!=='constitutive')throw new Error('A source belongs to a constitutive relation.');if(!op.source||typeof op.source!=='object'||Array.isArray(op.source))throw new Error('Invalid relation source.');const source=op.source as unknown as Record<string,unknown>;if(source.ranges!==undefined)readRanges(source.ranges);for(const field of new Set([...Object.keys(source).filter(key=>key!=='ranges'),'kind','citation','validRange'])){const value=source[field];if(!['kind','citation','validRange','url','table'].includes(field)||!string(value)||value.length>1000||field==='url'&&!/^https?:\/\/[^\s/\\?#]+(?:[/?#][^\s\\]*)?$/i.test(value))throw new Error(`Invalid relation source field: ${field}.`);}}
    if(op.domain!==undefined&&(op.kind!=='declare_domain'||!['real','positive','nonnegative','negative','nonpositive','nonzero','zero','interval'].includes(op.domain)))throw new Error('Invalid real domain.');
    const endpoints=['lower','upper','lowerOpen','upperOpen'];
    if(op.domain==='interval'){
      if(!string(op.lower)||op.lower.length>80||!string(op.upper)||op.upper.length>80||typeof op.lowerOpen!=='boolean'||typeof op.upperOpen!=='boolean')throw new Error('Interval endpoints and openness must be explicit.');
    }else if(endpoints.some(key=>Object.hasOwn(op,key)))throw new Error('Endpoint fields belong only to interval declarations.');
    if(Object.hasOwn(op,'applySigns')&&(op.applySigns!==true||!['isolate','substitute'].includes(op.kind)||!op.domains?.length))throw new Error('Recorded signs apply only to an isolation or substitution with selected domains.');
    if(op.endpointUnit!==undefined&&op.domain!=='interval')throw new Error('Endpoint units belong only to interval declarations.');
    if(op.domains!==undefined&&(!['isolate','substitute','declare_relation','volume_integrate','restrict_to_boundary','expand_normal_derivative','declare_condition','expand_spatial_operators','localize_by_homogeneity'].includes(op.kind)&&!needs(op.kind,'domains')||!Array.isArray(op.domains)||!op.domains.length||op.domains.length>24||op.domains.some(id=>!string(id))||new Set(op.domains).size!==op.domains.length))throw new Error('Invalid recorded domain inputs.');
    readSpatialOperation(op as unknown as Record<string,unknown>);readSecondLawOperation(op as unknown as Record<string,unknown>);readTransportOperation(op as unknown as Record<string,unknown>);
    if(op.sourceSignatures===undefined)continue;
    const expected=new Set([...(op.sources??[]),...((op.kind==='substitute'||needs(op.kind,'relation'))&&op.relation?[op.relation]:[]),...(op.domains??[])]);
    const signatures=op.sourceSignatures;
    if(!signatures||typeof signatures!=='object'||Array.isArray(signatures)||Object.keys(signatures).length!==expected.size||Object.keys(signatures).some(id=>!expected.has(id))||Object.values(signatures).some(value=>typeof value!=='string'||!/^[0-9a-f]{64}$/.test(value)))throw new Error('Invalid equation source signatures.');
  }
  return value as EquationWorkbench;
}
function readSourceEdit(value:unknown,definition:EquationWorkbench){
  const edit=object(value,['operation','recordable','recorded','rows']),count=definition.operations.length;
  const state=(value:unknown)=>{const s=object(value,['latex','conditions','units']);if(!string(s.latex)||[s.conditions,s.units].some(list=>!Array.isArray(list)||list.some(text=>!string(text))))throw new Error('Invalid operation of an edit report.');};
  if(!Number.isInteger(edit.operation)||typeof edit.recordable!=='boolean'||typeof edit.recorded!=='boolean'||!Array.isArray(edit.rows)||edit.rows.length!==count-(edit.operation as number)+1)throw new Error('An edit report lists every operation from the edited one on.');
  let failing=false;
  edit.rows.forEach((value,index)=>{
    const row=object(value,['operation','title','status','before','after'],['message','undone']);
    if((row.operation as number)>definition.cursor!==(row.undone===true)||Object.hasOwn(row,'undone')&&row.undone!==true)throw new Error('An edit report marks exactly the operations that are undone.');
    if(row.operation!==(edit.operation as number)+index||!string(row.title)||!['edited','unchanged','changed','failing'].includes(row.status as string)||row.status==='edited'&&index>0)throw new Error('Invalid operation of an edit report.');
    if((row.status==='failing')!==(row.after===null)||(row.status==='failing')!==string(row.message))throw new Error('A failing operation states why, and has no result.');
    state(row.before);if(row.after!==null)state(row.after);failing||=row.status==='failing';
  });
  if(failing===edit.recordable||failing&&edit.recorded)throw new Error('An edit with a failing operation cannot be recorded.');
}
export function readEquationWorkbenchReport(value:unknown):EquationWorkbenchReport{
  const o=object(value,['format','version','modelId','definition','equations','quantities','execution'],['findings','draft','replay','spatial','sourceEdit']);
  if(o.draft!==undefined&&typeof o.draft!=='boolean')throw new Error('Invalid fundamental-law preview.');
  if(o.findings!==undefined&&(!Array.isArray(o.findings)||o.findings.some(value=>{const f=object(value,['ownerId','family','message']);return !string(f.ownerId)||!families.includes(f.family as string)||!string(f.message);})))throw new Error('Invalid equation capability finding.');
  if(o.format!=='rage.equation-workbench-report'||o.version!==1||!string(o.modelId)||!Array.isArray(o.equations)||!Array.isArray(o.quantities))throw new Error('Invalid equation workbench report.');readEquationWorkbench(o.definition);
  const ids=new Set<string>();
  for(const value of o.equations){const row=object(value,['id','title','family','ownerId','kind','dependent','current','latex','derivation'],['stateQuantityIds']);if(row.stateQuantityIds!==undefined&&(!Array.isArray(row.stateQuantityIds)||row.stateQuantityIds.some(id=>!string(id))))throw new Error('Invalid equation quantities.');if(!['id','title','ownerId','kind','latex'].every(k=>string(row[k]))||!families.includes(row.family as string)||typeof row.dependent!=='boolean'||typeof row.current!=='boolean'||ids.has(row.id as string))throw new Error('Invalid equation node.');const d=object(row.derivation,['rule','inputIds','beforeLatex','assumptions'],['branches']);if(!string(d.rule)||['inputIds','beforeLatex','assumptions'].some(k=>!Array.isArray(d[k])||(d[k] as unknown[]).some(v=>!string(v)))||(d.inputIds as string[]).some(id=>!ids.has(id))||(d.inputIds as string[]).length!==(d.beforeLatex as string[]).length)throw new Error('Invalid equation provenance.');if(d.branches!==undefined&&(!Array.isArray(d.branches)||!d.branches.length||d.branches.some(value=>{const b=object(value,['latex','admitted']);return !string(b.latex)||typeof b.admitted!=='boolean';})||(d.branches as {admitted:boolean}[]).filter(b=>b.admitted).length!==1))throw new Error('Invalid branch evidence.');ids.add(row.id as string);}
  for(const value of o.quantities){const q=object(value,['id','input','latex','unit','coordinate','name']);if(!string(q.id)||!string(q.input)||!string(q.latex)||!string(q.name)||q.unit!==null&&!string(q.unit)||typeof q.coordinate!=='boolean')throw new Error('Invalid mathematical quantity.');}
  const execution=object(o.execution,['supported','reason']);if(typeof execution.supported!=='boolean'||!string(execution.reason))throw new Error('Invalid equation execution scope.');
  if(o.spatial!==undefined)readSpatialPublication(o.spatial,ids);
  if(o.sourceEdit!==undefined)readSourceEdit(o.sourceEdit,o.definition as EquationWorkbench);
  if(o.replay!==undefined){const replay=object(o.replay,['completed','failedOperation','message']);if(!Number.isInteger(replay.completed)||(replay.completed as number)<0||replay.failedOperation!==(replay.completed as number)+1||(replay.failedOperation as number)>(o.definition as EquationWorkbench).cursor||!string(replay.message)||execution.supported)throw new Error('Invalid equation recovery report.');}
  return value as EquationWorkbenchReport;
}

/** A stored expression as the editor shows it: stable quantity identities become the identifiers of the current list. */
export function shownExpression(text:string,quantities:{id:string;input:string}[]):string{
  const names=new Map(quantities.filter(q=>/^x[0-9a-f]{10}$/.test(q.id)).map(q=>[q.id,q.input]));
  return text.replace(/\b[A-Za-z][A-Za-z0-9_]*\b/g,name=>names.get(name)??name);
}
/** Applied operations of one family that the form can show completely; anything else keeps its own route. */
export function editableOperations(definition:EquationWorkbench,family:EquationFamily,formKinds:string[]):{position:number;operation:EquationOperation}[]{
  return definition.operations.slice(0,definition.cursor).map((operation,index)=>({position:index+1,operation}))
    .filter(({operation:op})=>op.family===family&&formKinds.includes(op.kind)&&!(op.kind==='volume_integrate'&&op.domains)&&!(op.kind==='reynolds'&&op.symbol));
}

/** Presentation order only. Expressions and provenance come unchanged from Python. */
export function equationSections(report:EquationWorkbenchReport,family:EquationFamily,owner?:string){
  // Demo 0.3 C9: a control loop belongs to no physical region, so Signal rows (owned by 'system') are the family's own rows.
  if(family==='signal'){const rows=report.equations.filter(row=>row.family==='signal');const rootIds=new Set(rows.filter(row=>row.derivation.rule==='declared_law'&&!row.derivation.inputIds.length).map(row=>row.id));return {roots:rows.filter(row=>rootIds.has(row.id)),steps:rows.filter(row=>!rootIds.has(row.id)),result:rows.filter(row=>row.current),shared:[] as EquationRow[]};}
  const rows=report.equations.filter(row=>row.family===family&&(!owner||row.ownerId===owner||row.ownerId==='unbound'));
  const roots=rows.filter(row=>row.derivation.rule==='declared_law'&&!row.derivation.inputIds.length);
  const rootIds=new Set(roots.map(row=>row.id));
  return {roots,steps:rows.filter(row=>!rootIds.has(row.id)),result:rows.filter(row=>row.current),shared:report.equations.filter(row=>row.family===family&&row.ownerId==='system')};
}
