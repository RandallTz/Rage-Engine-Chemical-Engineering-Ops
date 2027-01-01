/** Strict reader for `procedencia.spatial`: v1, steady, and v2, in time (docs/contracts/results-format.md).
 * Mirrors core/resultados/spatial.py: the client only validates, Python publishes every value. */
import type {ConjuntoResultados} from './contrato';

export type SideKind='value'|'flux'|'closed'|'exchange';
export type MeshAxis={id:string;edges:number[];cells:number;smallest:number;largest:number};
/** When the results of a model in time are given, and the error allowed in each step, relative to the range of the field. */
export type SpatialTimes={duration:string;unit:string;intervals:number;tolerance:string};
export type SpatialRecipe={format:'rage.spatial-execution';version:1|2;time?:SpatialTimes;sourceSignature:string;mesh:Record<string,{cells:number;ratio:string}|{edges:string[];unit:string}>;
  regions:{id:string;name:string;unit:string;box:Record<string,[string,string]>}[];values:Record<string,{text:string;unit:string}>;fields:Record<string,{unit:string;background:string;regions:Record<string,string>}>};
/** Integers nested by the coordinates, the first one outside. */
export type Nested=number|Nested[];
export type SpatialField={id:string;latex:string;family:string;unit:string;fluxUnit:string;totalUnit:string;/** Only in time: of what is stored, made or left since the start. */amountUnit?:string};
export type FieldEstimate={maximum:number;rootMeanSquare:number;location:number[];sides:Record<string,number>};
/** The same estimate at every instant, and that of the amounts that left. */
export type HistoryEstimate={maximum:number[];rootMeanSquare:number[];location:number[][];sides:Record<string,number[]>;left:Record<string,number[]>};
export type SpatialTime={axis:string;duration:number;tolerance:number;checkTolerance:number;steps:number;rejected:number;smallest:number;largest:number;checkSteps:number};
/** How the linear systems of one mesh were solved: one row for each method, with why the direct solution replaced the iteration. */
export type LinearUse={method:'sparse_lu'|'multigrid_krylov';matrices:number;solutions:number;iterations:number;reasons:string[]};
export type SpatialEvidence={/** Absent in the results saved before it was published. */linearSystems?:{chosen:LinearUse[];check:LinearUse[]};version:1|2;time?:SpatialTime;sourceSignature:string;recipe:SpatialRecipe;fields:SpatialField[];axes:MeshAxis[];cells:number;checkCells:number;regions:Nested[];
  sides:{id:string;axis:string;end:'lower'|'upper';conditions:{field:string;kind:SideKind;meshDependent:boolean;/** Only in time: the instants, by number, whose flow says how large the cells are. */unresolved?:number[]}[]}[];errorEstimate:{/** Of the mean of each cell; `cells_cut_in_three`, in results saved before, of its centre. */method:'cell_means_cut_in_three'|'cells_cut_in_three';factor:number;fields:Record<string,FieldEstimate|HistoryEstimate>};
  notices:{code:string;field:string;sides:string[];message:string}[]};
const NOTICES=['corner_jump','corner_layer','side_jump','material_point','reaction_layer','uneven_data','negative_values','time_layer','start_jump','limit_layer'],KINDS=['value','flux','closed','exchange'];
// Largest tolerance of each check of a solved result, as in core/resultados/spatial.py.
/** Seconds in the units of time that the interface offers. Python checks the duration in any other. */
const SECONDS:Record<string,number>={ms:1e-3,s:1,min:60,h:3600,day:86400};
const LINEAR=['sparse_lu','multigrid_krylov'];
const LIMITS={residual:1e-10,balance:1e-9};
type Obj=Record<string,unknown>;
const object=(v:unknown):v is Obj=>!!v&&typeof v==='object'&&!Array.isArray(v);
const exact=(v:unknown,keys:string[]):v is Obj=>object(v)&&Object.keys(v).sort().join()===[...keys].sort().join();
const finite=(v:unknown,least=-Infinity):v is number=>typeof v==='number'&&Number.isFinite(v)&&v>=least;
const text=(v:unknown):v is string=>typeof v==='string'&&v.length<=200;
const close=(a:number,b:number,scale:number)=>Math.abs(a-b)<=1e-9*Math.max(scale,1e-300);

/** Shape of a stored recipe. Python checks its units, numbers and geometry. */
export function readSpatialRecipe(value:unknown):SpatialRecipe{
  const fail=():never=>{throw new Error('The stored mesh and data of the spatial model are not valid.');};
  const timed=object(value)&&value.version===2;
  if(!exact(value,['format','version','sourceSignature','mesh','regions','values','fields',...(timed?['time']:[])])||value.format!=='rage.spatial-execution'||value.version!==1&&!timed||!text(value.sourceSignature)||!object(value.mesh)||!Array.isArray(value.regions)||!object(value.values)||!object(value.fields))return fail();
  for(const row of Object.values(value.mesh))if(!(exact(row,['cells','ratio'])?Number.isInteger(row.cells)&&text(row.ratio):exact(row,['edges','unit'])&&text(row.unit)&&Array.isArray(row.edges)&&row.edges.every(text)))fail();
  for(const row of value.regions)if(!exact(row,['id','name','unit','box'])||!text(row.id)||!text(row.name)||!text(row.unit)||!object(row.box)||Object.values(row.box).some(pair=>!Array.isArray(pair)||pair.length!==2||!pair.every(text)))fail();
  for(const row of Object.values(value.values))if(!exact(row,['text','unit'])||!text(row.text)||!text(row.unit))fail();
  for(const row of Object.values(value.fields))if(!exact(row,['unit','background','regions'])||!text(row.unit)||!text(row.background)||!object(row.regions)||!Object.values(row.regions).every(text))fail();
  const time=value.time;if(timed&&!(exact(time,['duration','unit','intervals','tolerance'])&&[time.duration,time.unit,time.tolerance].every(text)&&Number.isInteger(time.intervals)))fail();
  return value as unknown as SpatialRecipe;
}
export function readSpatialEvidence(result:ConjuntoResultados,fail:(path:string,reason:string)=>never):SpatialEvidence{
  const reject=(reason:string):never=>fail('procedencia.spatial',reason),value:unknown=result.procedencia.spatial;
  const timed=object(value)&&value.version===2;
  if(!exact(value,['version','sourceSignature','recipe','fields','axes','cells','checkCells','regions','sides','errorEstimate','notices',...(timed?['time']:[]),...(object(value)&&'linearSystems' in value?['linearSystems']:[])])||value.version!==1&&!timed)return reject('Expected spatial evidence version 1 or 2 with exactly its fields.');
  const evidence=value as unknown as SpatialEvidence,axes=evidence.axes,estimate=evidence.errorEstimate as unknown;
  try{readSpatialRecipe(evidence.recipe);}catch(error){return reject((error as Error).message);}
  if(result.procedencia.motor!=='rage.spatial'||evidence.recipe.version!==evidence.version||evidence.recipe.sourceSignature!==evidence.sourceSignature)return reject('The evidence and its recipe do not match.');
  if('linearSystems' in evidence){
    const used:unknown=evidence.linearSystems,names=(rows:unknown)=>Array.isArray(rows)?rows.map(row=>object(row)?row.method:undefined):[],count=(v:unknown)=>Number.isInteger(v)&&(v as number)>=0;
    if(!exact(used,['chosen','check'])||[used.chosen,used.check].some(rows=>!names(rows).length||names(rows).join()!==LINEAR.filter(name=>names(rows).includes(name)).join()
      ||(rows as unknown[]).some(row=>!exact(row,['method','matrices','solutions','iterations','reasons'])||![row.matrices,row.solutions,row.iterations].every(count)||!Array.isArray(row.reasons)||!row.reasons.every(v=>typeof v==='string'&&v)||(row.method==='sparse_lu'?row.iterations!==0:row.reasons.length>0))))return reject('Invalid count of the linear systems.');
    if(result.procedencia.metodo!==`finite_volume_${timed?'sdirk4_':''}${names(used.chosen).join('_and_')}`)return reject('The method of the result is that of the chosen mesh.');
  }
  if(!Array.isArray(axes)||axes.length<1||axes.length>3||result.ejes.length!==axes.length+(timed?1:0))return reject('One to three coordinates are executed.');
  const instants=timed?result.ejes[0].valores:[0],places=timed?result.ejes.slice(1):result.ejes;
  if(timed){
    const time=evidence.time as unknown,axis=result.ejes[0],chosen=evidence.recipe.time!;
    if(!exact(time,['axis','duration','tolerance','checkTolerance','steps','rejected','smallest','largest','checkSteps'])||axis.rol!=='tiempo'||axis.unidadSI!=='s'||time.axis!==axis.id||instants.length!==chosen.intervals+1)return reject('The instants are not those of the recipe.');
    const {duration,tolerance,checkTolerance,steps,rejected,smallest,largest,checkSteps}=time as unknown as SpatialTime,last=instants.length-1;
    if(!finite(duration)||duration<=0||instants.some((t,n)=>!close(t,instants[0]+duration*n/last,Math.abs(instants[0])+duration)))reject('The instants divide the duration in equal parts.');
    const unit=Object.hasOwn(SECONDS,chosen.unit)?SECONDS[chosen.unit]:undefined;if(unit&&!close(duration,Number(chosen.duration)*unit,duration))reject('The duration is not that of the recipe.');
    if(tolerance!==Number(chosen.tolerance)||!finite(checkTolerance)||checkTolerance<=0||checkTolerance>=tolerance)reject('The check mesh uses a smaller tolerance than the one chosen.');
    if(![steps,rejected,checkSteps].every(Number.isInteger)||steps<last||checkSteps<last||rejected<0||!finite(smallest)||smallest<=0||!finite(largest)||smallest>largest||largest>duration/last*(1+1e-9))reject('Every interval has at least one step.');
    if(result.series.some(s=>s.ejes[0]!==axis.id))reject('Every series of a result in time has one value for each instant.');
  }
  axes.forEach((row,n)=>{
    const axis=places[n];
    if(!exact(row,['id','edges','cells','smallest','largest'])||axis.id!==row.id||axis.rol!=='coordenada'||!Array.isArray(row.edges)||row.edges.length!==axis.valores.length+1||row.cells!==axis.valores.length||!row.edges.every(e=>finite(e)))reject('The mesh is not that of the result.');
    axis.valores.forEach((c,i)=>{const [a,b]=[row.edges[i],row.edges[i+1]];if(b<=a||!close(c,(a+b)/2,Math.abs(row.edges[0])+Math.abs(row.edges.at(-1)!)))reject('The published coordinates are the cell centres.');});
    const widths=row.edges.slice(1).map((e,i)=>e-row.edges[i]),length=row.edges.at(-1)!-row.edges[0],[least,most]=widths.reduce(([a,b],w)=>[Math.min(a,w),Math.max(b,w)],[Infinity,0]);
    if(!finite(row.smallest,0)||!finite(row.largest,0)||!close(row.smallest,least,length)||!close(row.largest,most,length))reject('The smallest and largest cells follow from the edges.');
  });
  if(evidence.cells!==axes.reduce((n,a)=>n*a.cells,1)||evidence.checkCells!==evidence.cells*3**axes.length)reject('The cell counts disagree with the mesh.');
  const series=new Map(result.series.map(row=>[row.id,row])),names=axes.map(a=>a.id),{fields,sides}=evidence;
  const flat=(values:unknown):unknown[]=>Array.isArray(values)?values.flatMap(flat):[values],same=(a:unknown[],b:unknown[])=>a.length===b.length&&a.every((v,i)=>v===b[i]);
  if(axes.some(a=>{const chosen=evidence.recipe.mesh[a.id] as {cells?:number;edges?:string[]}|undefined;return !chosen||a.cells!==(chosen.edges?chosen.edges.length-1:chosen.cells);}))reject('The mesh is that of the recipe.');
  const material=flat(evidence.regions);if(material.length!==evidence.cells||material.some(v=>!Number.isInteger(v)||(v as number)< -1||(v as number)>=evidence.recipe.regions.length))reject('Every cell has the background or one region of the recipe.');
  if(!Array.isArray(fields)||!fields.length||fields.some(f=>!exact(f,['id','latex','family','unit','fluxUnit','totalUnit',...(timed?['amountUnit']:[])])||!Object.values(f).every(v=>typeof v==='string'))||new Set(fields.map(f=>f.id)).size!==fields.length)return reject('Every field occurs once with its units.');
  if(!Array.isArray(sides)||sides.length!==2*axes.length||new Set(sides.map(s=>s.axis+':'+s.end)).size!==2*axes.length||new Set(sides.map(s=>s.id)).size!==sides.length)return reject('Every side of the domain occurs once.');
  for(const side of sides)if(!exact(side,['id','axis','end','conditions'])||!names.includes(side.axis)||!['lower','upper'].includes(side.end)||!Array.isArray(side.conditions)||!same(side.conditions.map(c=>c.field),fields.map(f=>f.id))||side.conditions.some(c=>!exact(c,['field','kind','meshDependent',...(timed?['unresolved']:[])])||timed&&(!Array.isArray(c.unresolved)||c.unresolved.some((n,i,all)=>!Number.isInteger(n)||n<0||n>=instants.length||i>0&&n<=all[i-1]))||!KINDS.includes(c.kind)||typeof c.meshDependent!=='boolean'))reject('Every side has one condition for each field.');
  if(!exact(estimate,['method','factor','fields'])||!['cell_means_cut_in_three','cells_cut_in_three'].includes(estimate.method as string)||estimate.factor!==1.5||!object(estimate.fields)||!same(Object.keys(estimate.fields).sort(),fields.map(f=>f.id).sort()))return reject('Invalid error estimate.');
  const ids=sides.map(s=>s.id);
  fields.forEach((row,n)=>{
    const whole=new Map<string,number[]>(),stride=new Map<string,number>();
    // All the values of a series, once; each instant reads its own part.
    const all=(id:string,along:string[],unit:string)=>{const found=series.get(id),axis=timed?[result.ejes[0].id]:[];if(!whole.has(id)){const list=found?flat(found.valores):[];if(!list.every(v=>finite(v)))reject(`The series ${id} has a value that is not finite.`);whole.set(id,list as number[]);stride.set(id,list.length/instants.length);}
      if(!found||!same(found.ejes,[...axis,...along])||found.unidadSI!==unit)reject(`The series ${id} is missing or has other axes or units.`);return whole.get(id)!;};
    const amounts=timed?['stored:'+row.id,'made:'+row.id,...ids.map(id=>`left:${row.id}:${id}`)].map(id=>all(id,[],row.amountUnit!)):[];
    let turned=0;
    if(timed)instants.forEach((_,k)=>{const [stored,made,...left]=amounts.map(list=>list[k]);turned=Math.max(turned,Math.abs(stored)+Math.abs(made)+left.reduce((sum,v)=>sum+Math.abs(v),0));if(k===0&&turned||Math.abs(stored+left.reduce((sum,v)=>sum+v,0)-made)>1e-8*turned)reject('What is stored and what left do not add up to what was produced.');});
    const everything=all('field:'+row.id,names,row.unit),lowest=everything.reduce((a,b)=>Math.min(a,b),Infinity),size=everything.reduce((a,b)=>Math.max(a,Math.abs(b)),0),negative=row.unit!=='K'&&lowest< -1e-12*size;
    const told=Array.isArray(evidence.notices)&&evidence.notices.some(note=>note?.code==='negative_values'&&note.field===row.id);
    if(negative&&!told||told&&!negative&&!timed)reject('Negative values are reported exactly where they occur.');
    const history=(estimate.fields as Obj)[row.id] as HistoryEstimate;
    if(timed&&(!exact(history,['maximum','rootMeanSquare','location','sides','left'])||!object(history.sides)||!object(history.left)||!same(Object.keys(history.left).sort(),[...ids].sort())||[history.maximum,history.rootMeanSquare,history.location,...Object.values(history.sides),...Object.values(history.left)].some(list=>!Array.isArray(list)||list.length!==instants.length)||!Object.values(history.left).flat().every(v=>finite(v,0))))reject('The error is estimated at every instant.');
    instants.forEach((_,moment)=>{
    const read=(id:string,along:string[],unit:string)=>{const list=all(id,along,unit),count=stride.get(id)!;return timed?list.slice(moment*count,(moment+1)*count):list;};
    const values=read('field:'+row.id,names,row.unit),absolute=row.unit==='K';if(absolute&&values.some(v=>v<=0))reject('An absolute temperature is positive.');
    names.forEach((axis,at)=>{
      // The flux of a cell is the mean of its two faces, so from the lower side it leads to the flux of the upper one.
      const flux=read(`flux:${row.id}:${axis}`,names,row.fluxUnit),count=axes[at].cells,step=axes.slice(at+1).reduce((n,a)=>n*a.cells,1),others=names.filter(a=>a!==axis);
      const [low,high]=['lower','upper'].map(end=>read(`side_flux:${row.id}:${sides.find(s=>s.axis===axis&&s.end===end)!.id}`,others,row.fluxUnit));
      low.forEach((out,line)=>{
        const first=Math.floor(line/step)*step*count+line%step;let face=-out,size=Math.abs(out)+Math.abs(high[line]);
        for(let n=0;n<count;n++){const q=flux[first+n*step];face=2*q-face;size+=2*Math.abs(q);}
        if(!(Math.abs(face-high[line])<=1e-6*size))reject('The flux inside the body does not lead to the flux of its sides.');
      });
    });
    let sum=0,exchanged=0;
    for(const side of sides){
      const along=names.filter(a=>a!==side.axis),place=row.id+':'+side.id,flux=read('side_flux:'+place,along,row.fluxUnit),walls=read('side_value:'+place,along,row.unit),[total]=read('total:'+place,[],row.totalUnit);
      const faces=along.reduce<number[]>((all,id)=>{const {edges}=axes.find(a=>a.id===id)!;return all.flatMap(area=>edges.slice(1).map((e,i)=>area*(e-edges[i])));},[1]).map((area,i)=>area*flux[i]),size=faces.reduce((n,q)=>n+Math.abs(q),0);
      const at=names.indexOf(side.axis),step=axes.slice(at+1).reduce((n,a)=>n*a.cells,1),count=axes[at].cells;
      if(flux.some((q,line)=>{const u=values[Math.floor(line/step)*step*count+line%step+(side.end==='lower'?0:(count-1)*step)],w=walls[line];return q*(u-w)<0&&Math.abs(u-w)>1e-9*Math.max(Math.abs(u),Math.abs(w));}))reject('The flow through a side goes from the higher value to the lower one.');
      if(!close(total,faces.reduce((n,q)=>n+q,0),size))reject('The total of a side is the integral of its flux.');
      if(absolute&&walls.some(v=>v<=0)||side.conditions[n].kind==='closed'&&flux.some(v=>v!==0))reject('A closed side has no flow, and an absolute temperature is positive.');
      sum+=total;exchanged+=size;
    }
    const [made]=read('production:'+row.id,[],row.totalUnit),[storing]=timed?read('storing:'+row.id,[],row.totalUnit):[0],tests=['balance:','cell_balance:',...(timed?['accumulated_balance:']:[])];
    if(Math.abs(sum+storing-made)>1e-8*(exchanged+Math.abs(made)+Math.abs(storing)))reject('The flow through the sides does not balance the production.');
    if(tests.some(id=>!result.verificaciones.some(c=>c.id===id+row.id&&c.tolerancia<=LIMITS.balance)))reject('The checks of the solution are missing.');
    const found:unknown=timed?{maximum:history.maximum[moment],rootMeanSquare:history.rootMeanSquare[moment],location:history.location[moment],sides:Object.fromEntries(Object.entries(history.sides).map(([id,list])=>[id,list[moment]]))}:history;
    if(!exact(found,['maximum','rootMeanSquare','location','sides'])||!finite(found.maximum,0)||!finite(found.rootMeanSquare,0)||found.rootMeanSquare>found.maximum*(1+1e-9)||!Array.isArray(found.location)||found.location.length!==axes.length||!found.location.every((v,n)=>finite(v,places[n].valores[0])&&v<=places[n].valores.at(-1)!)||!object(found.sides)||!same(Object.keys(found.sides).sort(),[...ids].sort())||!Object.values(found.sides).every(v=>finite(v,0)))reject('Invalid error estimate.');
    });
  });
  if(!result.verificaciones.some(row=>row.id==='linear_residual'&&row.tolerancia<=LIMITS.residual))reject('The checks of the solution are missing.');
  if(result.estado==='resuelto'&&result.verificaciones.some(row=>!finite(row.valor,0)||row.valor>row.tolerancia))reject('A solved spatial result meets all its checks.');
  if(!Array.isArray(evidence.notices)||evidence.notices.some(row=>!exact(row,['code','field','sides','message'])||!NOTICES.includes(row.code)||!fields.some(f=>f.id===row.field)||!row.sides.every(id=>ids.includes(id))||!row.message))reject('Invalid notice.');
  if(new Set(result.verificaciones.map(row=>row.id)).size!==result.verificaciones.length)reject('Every check occurs once.');
  if(new Set(evidence.notices.map(row=>JSON.stringify([row.code,row.field,[...row.sides].sort()]))).size!==evidence.notices.length||evidence.notices.some(row=>new Set(row.sides).size!==row.sides.length))reject('Every notice occurs once.');
  const late=new Set(evidence.notices.filter(note=>note.code==='time_layer').flatMap(note=>note.sides.map(side=>note.field+' '+side))),early=sides.flatMap(side=>side.conditions.filter(c=>c.unresolved?.length).map(c=>c.field+' '+side.id));
  if(early.length!==late.size||!early.every(id=>late.has(id)))reject('A side has instants without a reliable flow exactly where a notice says so.');
  const told=new Set(evidence.notices.filter(note=>note.code!=='time_layer').flatMap(note=>note.sides.map(side=>note.field+' '+side))),marked=sides.flatMap(side=>side.conditions.filter(c=>c.meshDependent).map(c=>c.field+' '+side.id));
  if(marked.length!==told.size||!marked.every(id=>told.has(id)))reject('A total depends on the mesh exactly where a notice says so.');
  return evidence;
}
