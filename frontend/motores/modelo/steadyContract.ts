import {readThermodynamicClosures,type ThermodynamicClosureReport} from './thermodynamicClosureContract';
import {exactObject,readInverseSpecification,inverseDataIds,declaredInverseSI,type InverseEvidence,type SeedRegularity} from './inverseSpecification';
/** Versioned steady contracts. Validation and fingerprints only; no browser solver. */
import type {TemporalDerivedExecution} from './derivedExecution';
import type {ConjuntoResultados} from '../resultados/contrato';

export type SteadySelection = Omit<TemporalDerivedExecution,'version'|'initialValues'|'initialEquations'|'scaling'|'dae'|'algebraic'|'nonlinear'> & {
  version:5; initialValues?:never;initialEquations?:never;scaling?:never;dae?:never;
  algebraic:{quantityId:string;equationId:string}[];unknowns:string[];invariants:Record<string,string>;
  nonlinear:NonNullable<TemporalDerivedExecution['nonlinear']>;
};
export type SteadyClosure={volumeId:string;package:string;mode:'single_phase'|'equilibrium';specification:'PH'|'UV';anchor:'gas'|'liquid'|null;liquidOnly:boolean;outputs:{id:string;unit:string}[];constants:{id:string;value:number;unit:string}[]};
export type SteadyReport={
  kineticDiagnostics?:{version:1|2;volumeIds:string[];seedDependent?:boolean};
  thermodynamicClosures?:SteadyClosure[];
  format:'rage.compilation';version:2;study:'steady';sourceModelId:string;signature:string;
  sourceSignature:string;formulationSignature:string;dataSignature:string;settingsSignature:string;method:'damped_newton';
  selection:SteadySelection;variables:{id:string;name:string;unit:string;scaleSI:number;seedSI:number;boundsSI:number[]}[];
  rows:{id:string;family:string;before:string;after:string;identity:boolean}[];residualRows:{id:string;unit:string;scaleSI:number}[];
  invariants:{quantityId:string;equationId:string;dataId:string;value:number;unit:string}[];
  parameters:{id:string;dataId:string;value:number;unit:string}[];
  proofConditions:{equationId:string;kind:string;latex:string}[];runtimeConditions:SteadyReport['proofConditions'];scope:string;
  specificationSignature?:string;inverseSpecification?:InverseEvidence;
  derivedExecution?:never;
};
export type SteadyDiagnostics={thermodynamicClosures?:(ThermodynamicClosureReport&{phaseSet:string[]})[];version:1;verdict:'local_regular_root';globalUniqueness:'not_proved';method:'damped_newton';
  sourceSignature:string;formulationSignature:string;dataSignature:string;settingsSignature:string;compilationSignature:string;
  quantityIds:string[];equationIds:string[];variableScales:number[];residualScales:number[];smallestSingularValue:number;
  conditionThreshold:number;inverseThreshold:number;relativeAmplification:number;inverseAmplification:number;initialResidualNorm:number;
  inverseSpecification?:{specificationSignature:string;freedInputs:string[];specificationRows:string[];seedRegularity:SeedRegularity};
  solver:{iterations:number;evaluations:number;backtracks:number;residualNorm:number;stepNorm:number;conditionInfinity:number;terminationReason:string;completedProbes:number;uniqueness:string};scope:string;resultSignature:string;
};
const fail=(message:string):never=>{throw new Error(message);};
const finite=(v:unknown):v is number=>typeof v==='number'&&Number.isFinite(v);
const identity=(v:unknown):v is string=>typeof v==='string'&&v.trim().length>0&&v.length<=160;
const same=(a:unknown,b:unknown)=>JSON.stringify(a)===JSON.stringify(b);
function object(v:unknown,fields?:string[]):Record<string,unknown>{
  if(!v||typeof v!=='object'||Array.isArray(v))fail('Invalid steady object.');
  const r=v as Record<string,unknown>;
  if(fields&&(fields.length!==Object.keys(r).length||fields.some(k=>!Object.hasOwn(r,k))))fail('Unknown or missing steady fields.');return r;
}
function array(v:unknown):unknown[]{if(!Array.isArray(v))fail('Expected steady array.');return v as unknown[];}
function exactKeys(v:object,expected:string[]){if(!same(Object.keys(v).sort(),[...expected].sort()))fail('Steady identities do not match.');}
export function readSteadySelection(value:unknown,data?:Record<string,unknown>):SteadySelection{
  const r=object(value,['format','version','sourceSignature','timeId','states','algebraic','unknowns','parameters','invariants','reconstructions','checks','nonlinear']);
  if(r.format!=='rage.derived-execution'||r.version!==5||typeof r.sourceSignature!=='string'||!/^[a-f0-9]{64}$/.test(r.sourceSignature)||!identity(r.timeId))fail('Invalid steady selection identity.');
  const datum=(v:unknown)=>{if(!identity(v)||data&&!Object.hasOwn(data,v))fail('Missing steady datum.');};
  for(const name of ['parameters','invariants']){const mapping=object(r[name]);if(Object.keys(mapping).length>200)fail('Too many steady bindings.');for(const [k,v] of Object.entries(mapping)){if(!identity(k))fail('Invalid quantity ID.');datum(v);}}
  for(const name of ['states','algebraic','reconstructions','checks']){
    const rows=array(r[name]),fields=name==='checks'?['equationId','scaleDataId']:['quantityId','equationId'];
    if(rows.length>200)fail('Too many steady rows.');
    const seen=new Set();for(const row of rows){const item=object(row,fields);if(fields.some(k=>!identity(item[k]))||seen.has(item[fields[0]]))fail('Invalid or duplicate steady row.');seen.add(item[fields[0]]);if(name==='checks')datum(item.scaleDataId);}
  }
  const s=r as unknown as SteadySelection,states=s.states.map(r=>r.quantityId),algebraic=s.algebraic.map(r=>r.quantityId);
  const owned=[s.timeId,...states,...algebraic,...s.reconstructions.map(r=>r.quantityId),...Object.keys(s.parameters)];
  if(new Set(owned).size!==owned.length||Object.keys(s.invariants).some(k=>!states.includes(k)))fail('Invalid steady quantity ownership.');
  const rowIds=[...s.states,...s.algebraic,...s.reconstructions].map(r=>r.equationId);if(new Set(rowIds).size!==rowIds.length)fail('Steady rows must be distinct.');
  const unknowns=array(s.unknowns);if(!unknowns.length||unknowns.length>200||unknowns.some(v=>!identity(v))||new Set(unknowns).size!==unknowns.length||!same([...unknowns].sort(),[...states.filter(k=>!Object.hasOwn(s.invariants,k)),...algebraic].sort()))fail('Steady unknowns must cover unbound states and algebraic variables.');
  const c=object(s.nonlinear,['variables','residualScales','residualTolerance','stepTolerance','maxIterations','maxBacktracks']);
  const variables=object(c.variables),scales=object(c.residualScales);exactKeys(variables,s.unknowns);exactKeys(scales,[...s.states.filter(r=>!Object.hasOwn(s.invariants,r.quantityId)),...s.algebraic].map(r=>r.equationId));
  Object.values(variables).forEach(v=>Object.values(object(v,['seedDataId','lowerDataId','upperDataId','scaleDataId'])).forEach(datum));Object.values(scales).forEach(datum);
  for(const k of ['residualTolerance','stepTolerance'])if(!finite(c[k])||Number(c[k])<=0)fail('Invalid steady tolerance.');
  for(const [k,limit] of [['maxIterations',30],['maxBacktracks',20]] as const)if(!Number.isSafeInteger(c[k])||Number(c[k])<1||Number(c[k])>limit)fail('Invalid steady iteration budget.');return s;
}

/** SHA-256 over sorted JSON with numbers encoded as IEEE-754 binary64 bytes.
 * Python and JavaScript therefore agree on 1 versus 1.0 and exponent formatting. */
export function steadySignature(value:unknown):string{
  function canonical(v:unknown):unknown{
    if(typeof v==='number'){if(!Number.isFinite(v))fail('Nonfinite fingerprint input.');const b=new ArrayBuffer(8);new DataView(b).setFloat64(0,v);return {$binary64:Array.from(new Uint8Array(b),x=>x.toString(16).padStart(2,'0')).join('')};}
    if(Array.isArray(v))return v.map(canonical);
    if(v&&typeof v==='object')return Object.fromEntries(Object.keys(v).sort().map(k=>[k,canonical((v as Record<string,unknown>)[k])]));return v;
  }
  return sha256Hex(JSON.stringify(canonical(value)));
}

/** SHA-256 of the UTF-8 text, in hexadecimal. */
export function sha256Hex(text:string):string{
  const bytes=new TextEncoder().encode(text),length=Math.ceil((bytes.length+9)/64)*64,data=new Uint8Array(length);data.set(bytes);data[bytes.length]=128;
  const view=new DataView(data.buffer);view.setUint32(length-8,Math.floor(bytes.length/0x20000000));view.setUint32(length-4,bytes.length*8);
  const k=[0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2];
  const h=[0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19],w=new Uint32Array(64),rotate=(x:number,n:number)=>(x>>>n)|(x<<(32-n));
  for(let offset=0;offset<length;offset+=64){for(let i=0;i<16;i++)w[i]=view.getUint32(offset+i*4);for(let i=16;i<64;i++){const x=w[i-15],y=w[i-2];w[i]=(rotate(x,7)^rotate(x,18)^(x>>>3))+w[i-16]+(rotate(y,17)^rotate(y,19)^(y>>>10))+w[i-7];}
    let [a,b,c,d,e,f,g,z]=h;for(let i=0;i<64;i++){const t1=(z+(rotate(e,6)^rotate(e,11)^rotate(e,25))+((e&f)^(~e&g))+k[i]+w[i])|0,t2=((rotate(a,2)^rotate(a,13)^rotate(a,22))+((a&b)^(a&c)^(b&c)))|0;z=g;g=f;f=e;e=(d+t1)|0;d=c;c=b;b=a;a=(t1+t2)|0;}[a,b,c,d,e,f,g,z].forEach((v,i)=>h[i]=(h[i]+v)|0);
  }return h.map(v=>(v>>>0).toString(16).padStart(8,'0')).join('');
}

export function readSteadyClosures(value:unknown):SteadyClosure[]{
  const rows=array(value) as SteadyClosure[];
  if(!rows.length||new Set(rows.map(row=>object(row).volumeId)).size!==rows.length)fail('Missing or duplicate steady closure volumes.');
  const outputIds=new Set<string>();
  for(const row of rows){
    object(row,['volumeId','package','mode','specification','anchor','liquidOnly','outputs','constants']);
    if(!identity(row.volumeId)||!identity(row.package)||!['single_phase','equilibrium'].includes(row.mode)||!['PH','UV'].includes(row.specification)||![null,'gas','liquid'].includes(row.anchor)||typeof row.liquidOnly!=='boolean')fail('Invalid steady closure identity.');
    if(!array(row.outputs).length)fail('A steady closure must declare its outputs.');
    for(const q of row.outputs){object(q,['id','unit']);if(!identity(q.id)||!identity(q.unit)||outputIds.has(q.id))fail('Invalid or duplicate closure output.');outputIds.add(q.id);}
    const constants=new Set<string>();
    for(const q of array(row.constants) as SteadyClosure['constants']){object(q,['id','value','unit']);if(!identity(q.id)||!identity(q.unit)||!finite(q.value)||constants.has(q.id))fail('Invalid package constant.');constants.add(q.id);}
  }
  return rows;
}

export function readSteadyReport(value:unknown):SteadyReport{
  const inverse=!!value&&typeof value==='object'&&'inverseSpecification' in value;
  const closures=!!value&&typeof value==='object'&&'thermodynamicClosures' in value;
  const r=object(value,['format','version','study','sourceModelId','signature','sourceSignature','formulationSignature','dataSignature','settingsSignature','method','selection','variables','rows','residualRows','invariants','parameters','proofConditions','runtimeConditions','scope',...(inverse?['specificationSignature','inverseSpecification']:[]),...(closures?['thermodynamicClosures']:[]),...('kineticDiagnostics' in object(value)?['kineticDiagnostics']:[])]) as unknown as SteadyReport;
  if('kineticDiagnostics' in r){const version=(object(r.kineticDiagnostics) as {version?:unknown}).version;
    // Version 2 adds seedDependent: with substrate inhibition the steady state is the root the seed reached (N5).
    const block=object(r.kineticDiagnostics,version===2?['version','volumeIds','seedDependent']:['version','volumeIds']),ids=array(block.volumeIds),owners=(r.thermodynamicClosures??[]).filter(c=>c.anchor!==null).map(c=>c.volumeId);
    if(version!==1&&version!==2||version===2&&typeof block.seedDependent!=='boolean'||!ids.length||new Set(ids).size!==ids.length||ids.some(id=>!identity(id)||!owners.includes(id as string)))fail('Invalid kinetic diagnostic identities.');}
  if(closures)readSteadyClosures(r.thermodynamicClosures);
  const s=readSteadySelection(r.selection);if(r.format!=='rage.compilation'||r.version!==2||r.study!=='steady'||r.method!=='damped_newton'||!identity(r.sourceModelId)||typeof r.scope!=='string')fail('Invalid steady compilation.');
  for(const k of ['signature','sourceSignature','formulationSignature','dataSignature','settingsSignature'] as const)if(typeof r[k]!=='string'||!/^[a-f0-9]{64}$/.test(r[k]))fail('Invalid steady fingerprint.');
  if(r.sourceSignature!==s.sourceSignature||r.formulationSignature!==steadySignature(s)||r.settingsSignature!==steadySignature(s.nonlinear))fail('Stale steady compilation.');
  const augmentation=inverse?readInverseEvidence(r):{unknowns:s.unknowns,parameters:s.parameters,rowIds:[]};
  array(r.variables);if(!same(r.variables.map(v=>v.id),augmentation.unknowns))fail('Steady unknown order mismatch.');
  for(const v of r.variables){object(v,['id','name','unit','scaleSI','seedSI','boundsSI']);if(typeof v.name!=='string'||typeof v.unit!=='string'||!finite(v.scaleSI)||v.scaleSI<=0||!finite(v.seedSI)||array(v.boundsSI).length!==2||!v.boundsSI.every(finite)||!(v.boundsSI[0]<v.boundsSI[1])||v.seedSI<v.boundsSI[0]||v.seedSI>v.boundsSI[1])fail('Invalid steady variable.');}
  array(r.rows);if(!same(r.rows.map(v=>v.id),[...s.states,...s.algebraic].map(v=>v.equationId)))fail('Steady row order mismatch.');
  for(const v of r.rows){object(v,['id','family','before','after','identity']);if(typeof v.identity!=='boolean'||[v.family,v.before,v.after].some(x=>typeof x!=='string'))fail('Invalid steady row.');}
  array(r.residualRows);if(r.residualRows.length!==r.variables.length||!same(r.residualRows.map(v=>v.id),[...r.rows.filter(v=>!v.identity).map(v=>v.id),...augmentation.rowIds]))fail('Invalid steady square block.');
  for(const v of r.residualRows){object(v,['id','unit','scaleSI']);if(typeof v.unit!=='string'||!finite(v.scaleSI)||v.scaleSI<=0)fail('Invalid residual scale.');}
  array(r.invariants);if(steadySignature(Object.fromEntries(r.invariants.map(v=>[v.quantityId,v.dataId])))!==steadySignature(s.invariants)||r.invariants.length!==Object.keys(s.invariants).length)fail('Invariant bindings mismatch.');
  for(const v of r.invariants){object(v,['quantityId','equationId','dataId','value','unit']);if(!finite(v.value)||typeof v.unit!=='string'||!r.rows.some(row=>row.id===v.equationId&&row.identity))fail('Invalid invariant evidence.');}
  array(r.parameters);if(steadySignature(Object.fromEntries(r.parameters.map(v=>[v.id,v.dataId])))!==steadySignature(augmentation.parameters)||r.parameters.length!==Object.keys(augmentation.parameters).length)fail('Parameter bindings mismatch.');
  for(const v of r.parameters){object(v,['id','dataId','value','unit']);if(!finite(v.value)||typeof v.unit!=='string')fail('Invalid steady parameter.');}
  for(const rows of [r.proofConditions,r.runtimeConditions])for(const v of array(rows)){if(Object.values(object(v,['equationId','kind','latex'])).some(x=>typeof x!=='string'))fail('Invalid steady condition.');}return r;
}

function readInverseEvidence(report:SteadyReport){
  const block=exactObject(report.inverseSpecification,['format','version','record','data','rows','freedInputs','seedRegularity','invalidates','retains','scope']) as unknown as InverseEvidence;
  const record=readInverseSpecification(block.record),s=report.selection,freed=record.freedInputs.map(v=>v.quantityId),rowIds=record.specifications.map(v=>'specification.'+v.id);
  if(block.format!=='rage.inverse-specification'||block.version!==1||!same(Object.keys(object(block.data)).sort(),inverseDataIds(record)))fail('Invalid inverse evidence identity/data.');
  for(const d of Object.values(block.data))if(Object.values(object(d,['texto','unidad'])).some(v=>typeof v!=='string'))fail('Invalid inverse declaration.');
  if(report.specificationSignature!==steadySignature([record,block.data]))fail('Stale specification signature.');
  if(freed.some(id=>!Object.hasOwn(s.parameters,id))||record.specifications.some(v=>![...s.unknowns,...s.reconstructions.map(r=>r.quantityId)].includes(v.quantityId)))fail('Invalid specified or freed quantity.');
  array(block.rows);array(block.freedInputs);
  if(!same(block.rows.map(v=>v.id),rowIds)||!same(block.rows.map(v=>v.quantityId),record.specifications.map(v=>v.quantityId))||!same(block.freedInputs.map(v=>v.quantityId),freed))fail('Inverse row or freed-input ordering mismatch.');
  for(const row of block.rows){object(row,['id','quantityId','targetSI','unit','latex']);if(!finite(row.targetSI)||typeof row.unit!=='string'||typeof row.latex!=='string')fail('Invalid specification row.');}
  for(const row of block.freedInputs){object(row,['quantityId','unit']);if(typeof row.unit!=='string')fail('Invalid freed input.');}
  const seed=object(block.seedRegularity,['augmentedSigmaMin','forwardSigmaMin','sensitivitySigmaMin','sensitivity']);
  if(!finite(seed.augmentedSigmaMin)||seed.augmentedSigmaMin<=0||Number.EPSILON/seed.augmentedSigmaMin>1e-8||!finite(seed.forwardSigmaMin)||seed.forwardSigmaMin<0)fail('Seed regularity gate failed.');
  if((seed.sensitivity===null)!==(seed.sensitivitySigmaMin===null)||seed.sensitivity!==null&&(!finite(seed.sensitivitySigmaMin)||seed.sensitivitySigmaMin<0||array(seed.sensitivity).length!==freed.length||(seed.sensitivity as unknown[]).some(row=>array(row).length!==freed.length||array(row).some(v=>!finite(v)))))fail('Invalid inverse sensitivity.');
  if(!same(block.invalidates,['solve','results'])||!same(block.retains,['model','transform'])||typeof block.scope!=='string')fail('Invalid inverse invalidation scope.');
  const close=(a:number,b:number)=>finite(a)&&Math.abs(a-b)<=1e-12*Math.max(Math.abs(a),Math.abs(b));
  const declared=(id:string,unit:string)=>declaredInverseSI(block.data[id],unit);
  for(const [i,row] of block.rows.entries()){
    const spec=record.specifications[i],residual=report.residualRows.at(-block.rows.length+i),variable=report.variables.find(v=>v.id===row.quantityId);
    if(!close(row.targetSI,declared(spec.targetDataId,row.unit))||!residual||residual.unit!==row.unit||!close(residual.scaleSI,declared(spec.residualScaleDataId,row.unit))||variable&&variable.unit!==row.unit)fail('Specification target, units or scale differ from declarations.');
  }
  for(const [i,row] of block.freedInputs.entries()){
    const entry=record.freedInputs[i],v=report.variables.at(-freed.length+i);
    if(!v||v.id!==row.quantityId||v.unit!==row.unit||!Array.isArray(v.boundsSI)||v.boundsSI.length!==2||[v.seedSI,...v.boundsSI,v.scaleSI].some((n,j)=>!close(n,declared([entry.seedDataId,entry.lowerDataId,entry.upperDataId,entry.scaleDataId][j],row.unit))))fail('Freed-input seed, bounds or scale differ from declarations.');
  }
  return {unknowns:[...s.unknowns,...freed],parameters:Object.fromEntries(Object.entries(s.parameters).filter(([id])=>!freed.includes(id))),rowIds};
}

export function steadyResultSignature(result:ConjuntoResultados):string{
  const provenance:Record<string,unknown>=Object.fromEntries(Object.entries(result.procedencia).filter(([k])=>k!=='assessment'));
  provenance.steadyDiagnostics=Object.fromEntries(Object.entries(result.procedencia.steadyDiagnostics!).filter(([k])=>k!=='resultSignature'));
  return steadySignature({...result,procedencia:provenance});
}
/** Units in the last place of |x| (numpy.spacing of a nonnegative binary64). */
function spacing(x:number):number{
  const view=new DataView(new ArrayBuffer(8));view.setFloat64(0,Math.abs(x));
  view.setBigUint64(0,view.getBigUint64(0)+BigInt(1));return view.getFloat64(0)-Math.abs(x);
}
/** Coarsest binary64 step resolution of the published root in scaled units, max_i 4 spacing(|z_i|)/x_i (F5 item 1).
 * Mirrors core/compilador/steady.py::attainable_step: the solver also accepts convergence when every step component
 * is within its coordinate's resolution, and the evidence keeps only the step norm. */
function attainableStep(result:ConjuntoResultados,quantityIds:string[],scales:number[]):number{
  const values=new Map(result.series.map(v=>[v.id,v.valores as unknown]));
  const root=quantityIds.map(q=>values.get('steady.'+q));
  if(root.length!==scales.length||root.some(v=>!finite(v)))fail('The steady root is not published as one finite scalar per unknown.');
  return root.reduce<number>((m,v,i)=>Math.max(m,4*spacing(v as number)/scales[i]),0);
}
/** Mirrors core/solvers/nonlinear.py::roundoff_step: the largest scaled Newton step ||J^-1 r||_inf that a residual of
 * infinity norm residualNorm can produce, 2 sqrt(n) ||r||_inf / sigma_min. The solver also accepts a root at the
 * residual's round-off (no backtracked trial lowers a merit within the residual tolerance) when its step obeys it. */
function roundoffStep(n:number,residualNorm:number,smallestSingularValue:number):number{
  return smallestSingularValue>0?2*Math.sqrt(n)*residualNorm/smallestSingularValue:Infinity;
}
export function readSteadyResult(result:ConjuntoResultados):void{
  const inverse=Boolean(result.procedencia.compilation&&'inverseSpecification' in result.procedencia.compilation);
  const closures=Boolean(result.procedencia.compilation&&'thermodynamicClosures' in result.procedencia.compilation);
  const e=object(result.procedencia.steadyDiagnostics,['version','verdict','globalUniqueness','method','sourceSignature','formulationSignature','dataSignature','settingsSignature','compilationSignature','quantityIds','equationIds','variableScales','residualScales','smallestSingularValue','conditionThreshold','inverseThreshold','relativeAmplification','inverseAmplification','initialResidualNorm','solver','scope','resultSignature',...(inverse?['inverseSpecification']:[]),...(closures?['thermodynamicClosures']:[])]) as unknown as SteadyDiagnostics;
  const r=readSteadyReport(result.procedencia.compilation),s=r.selection,c=s.nonlinear;
  if(result.estado!=='resuelto'||result.ejes.length||result.eventos.length||result.modeloId!==r.sourceModelId||result.procedencia.motor!=='rage.compilador.steady'||result.procedencia.metodo!==e.method||e.version!==1||e.verdict!=='local_regular_root'||e.globalUniqueness!=='not_proved'||e.method!=='damped_newton'||typeof e.scope!=='string')fail('Invalid scalar steady verdict.');
  for(const k of ['sourceSignature','formulationSignature','dataSignature','settingsSignature'] as const)if(e[k]!==r[k])fail('Stale steady evidence.');
  if(e.compilationSignature!==r.signature||e.resultSignature!==steadyResultSignature(result)||!same(e.quantityIds,r.variables.map(v=>v.id))||!same(e.equationIds,r.residualRows.map(v=>v.id))||!same(e.variableScales,r.variables.map(v=>v.scaleSI))||!same(e.residualScales,r.residualRows.map(v=>v.scaleSI)))fail('Steady result fingerprint/order mismatch.');
  const n=e.solver;object(n,['iterations','evaluations','backtracks','residualNorm','stepNorm','conditionInfinity','terminationReason','completedProbes','uniqueness']);
  for(const k of ['iterations','evaluations','backtracks','completedProbes'] as const)if(!Number.isSafeInteger(n[k])||n[k]<0)fail('Invalid Newton counter.');
  if([n.residualNorm,n.stepNorm,n.conditionInfinity,e.smallestSingularValue,e.relativeAmplification,e.inverseAmplification,e.initialResidualNorm].some(x=>!finite(x)||x<0)||n.conditionInfinity<1||e.smallestSingularValue<=0||n.terminationReason!=='converged'||n.residualNorm>c.residualTolerance||n.stepNorm>Math.max(c.stepTolerance,attainableStep(result,e.quantityIds,e.variableScales),roundoffStep(e.quantityIds.length,n.residualNorm,e.smallestSingularValue))||n.iterations>c.maxIterations||e.conditionThreshold!==1e-8||e.inverseThreshold!==1e-8||e.relativeAmplification!==n.conditionInfinity*Number.EPSILON||e.inverseAmplification!==Number.EPSILON/e.smallestSingularValue||Math.max(e.relativeAmplification,e.inverseAmplification)>1e-8||n.uniqueness!=='local_root_only; finite probes do not prove global uniqueness')fail('Steady convergence/regularity gate failed.');
  if(inverse){const block=r.inverseSpecification!,summary=exactObject(e.inverseSpecification,['specificationSignature','freedInputs','specificationRows','seedRegularity']);
    if(summary.specificationSignature!==r.specificationSignature||!same(summary.freedInputs,block.freedInputs.map(v=>v.quantityId))||!same(summary.specificationRows,block.rows.map(v=>v.id))||steadySignature(summary.seedRegularity)!==steadySignature(block.seedRegularity))fail('Stale inverse specification diagnostics.');}
  if(closures){
    const rows=array(e.thermodynamicClosures) as NonNullable<SteadyDiagnostics['thermodynamicClosures']>;
    for(const row of rows)if(!array(row.phaseSet).every(identity)||new Set(row.phaseSet).size!==row.phaseSet.length)fail('Invalid closure phase set.');
    readThermodynamicClosures(rows.map(({phaseSet,...row})=>row));
    if(!same(rows.map(row=>row.volumeId),r.thermodynamicClosures!.map(row=>row.volumeId)))fail('Closure evidence volume mismatch.');
    for(const [i,row] of rows.entries())for(const key of ['package','mode','specification','anchor','liquidOnly'] as const)if(row[key]!==r.thermodynamicClosures![i][key])fail('Closure evidence identity mismatch.');
  }
  const expected=[...r.variables.map(v=>v.id),...Object.keys(s.invariants),...s.reconstructions.map(v=>v.quantityId)].map(k=>'steady.'+k).concat(e.equationIds.map(k=>'steady.residual.'+k),(r.thermodynamicClosures??[]).flatMap(row=>row.outputs.map(q=>'closure.'+q.id)));
  if(!same(result.series.map(v=>v.id).sort(),expected.sort())||result.series.some(v=>v.ejes.length||!finite(v.valores)))fail('Invalid scalar steady series.');
  const series=new Map(result.series.map(v=>[v.id,v]));
  for(const v of r.variables){const row=series.get('steady.'+v.id)!;if(row.unidadSI!==v.unit||Number(row.valores)<v.boundsSI[0]||Number(row.valores)>v.boundsSI[1])fail('Steady domain/unit mismatch.');}
  for(const v of r.invariants){const row=series.get('steady.'+v.quantityId)!;if(row.valores!==v.value||row.unidadSI!==v.unit)fail('Changed steady invariant.');}
  for(const row of r.thermodynamicClosures??[])for(const q of row.outputs)if(series.get('closure.'+q.id)?.unidadSI!==q.unit)fail('Closure output unit mismatch.');
  let maximum=0;for(const v of r.residualRows){const row=series.get('steady.residual.'+v.id)!;if(row.unidadSI!==v.unit)fail('Residual unit mismatch.');maximum=Math.max(maximum,Math.abs(Number(row.valores))/v.scaleSI);}
  for(const row of r.inverseSpecification?.rows??[]){const output=series.get('steady.'+row.quantityId)!,residual=series.get('steady.residual.'+row.id)!;
    const value=Number(output.valores),actual=Number(residual.valores);
    if(output.unidadSI!==row.unit||Math.abs(actual-(value-row.targetSI))>8*Number.EPSILON*Math.max(1,Math.abs(value),Math.abs(row.targetSI)))fail('Specification residual differs from its published output and target.');}
  const closureTolerances=Object.fromEntries((r.thermodynamicClosures??[]).map(row=>['thermodynamics.closure.'+row.volumeId,row.mode==='equilibrium'?1:1e-9]));
  const ids=[...Object.keys(closureTolerances),'steady.scaled_residual',...s.checks.map(v=>'conservation.'+v.equationId),...Object.keys(s.invariants).map(k=>'invariant.'+k)];
  const diagnosticIds=(r.kineticDiagnostics?.volumeIds??[]).map(id=>'reactions.equilibrium_limit.'+id);ids.push(...diagnosticIds);
  const seedRow=r.kineticDiagnostics?.seedDependent?'steady.root_depends_on_the_seed':null;if(seedRow)ids.push(seedRow);
  if(!same(result.verificaciones.map(v=>v.id).sort(),ids.sort())||maximum>c.residualTolerance||result.verificaciones.find(v=>v.id==='steady.scaled_residual')?.valor!==maximum)fail('Steady verification mismatch.');
  for(const v of result.verificaciones){
    // It states that uniqueness was not proved; it measures nothing, so it carries no value.
    if(v.id===seedRow){if(v.valor!==null||v.tolerancia!==0)fail('Invalid steady seed-dependence row.');continue;}
    if(diagnosticIds.includes(v.id)){if(v.valor!==null&&(!finite(v.valor)||v.valor<0)||v.tolerancia!==1e-3)fail('Invalid kinetic equilibrium-limit diagnostic.');continue;}const tol=v.id==='steady.scaled_residual'?c.residualTolerance:(closureTolerances[v.id]??1e-6);if(!finite(v.valor)||v.valor<0||v.valor>tol||v.tolerancia!==tol)fail('Steady verification failed.');}
}

export function steadyCSV(result:ConjuntoResultados):string{
  readSteadyResult(result);const quote=(v:string)=>'"'+v.replaceAll('"','""')+'"';
  return 'quantity,unit,value\n'+result.series.map(row=>[quote(row.nombre),quote(row.unidadSI),String(row.valores)].join(',')).join('\n');
}
