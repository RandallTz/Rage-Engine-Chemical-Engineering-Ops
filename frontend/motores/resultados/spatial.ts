/** Strict reader for `procedencia.spatial` v1 (docs/contracts/results-format.md).
 * Mirrors core/resultados/spatial.py: the client only validates, Python publishes every value. */
import type {ConjuntoResultados} from './contrato';

export type SideKind='value'|'flux'|'closed'|'exchange';
export type MeshAxis={id:string;edges:number[];cells:number;smallest:number;largest:number};
export type SpatialRecipe={format:'rage.spatial-execution';version:1;sourceSignature:string;mesh:Record<string,{cells:number;ratio:string}|{edges:string[];unit:string}>;
  regions:{id:string;name:string;unit:string;box:Record<string,[string,string]>}[];values:Record<string,{text:string;unit:string}>;fields:Record<string,{unit:string;background:string;regions:Record<string,string>}>};
/** Integers nested by the coordinates, the first one outside. */
export type Nested=number|Nested[];
export type SpatialField={id:string;latex:string;family:string;unit:string;fluxUnit:string;totalUnit:string};
export type FieldEstimate={maximum:number;rootMeanSquare:number;location:number[];sides:Record<string,number>};
export type SpatialEvidence={version:1;sourceSignature:string;recipe:SpatialRecipe;fields:SpatialField[];axes:MeshAxis[];cells:number;checkCells:number;regions:Nested[];
  sides:{id:string;axis:string;end:'lower'|'upper';conditions:{field:string;kind:SideKind;meshDependent:boolean}[]}[];errorEstimate:{method:'cells_cut_in_three';factor:number;fields:Record<string,FieldEstimate>};
  notices:{code:string;field:string;sides:string[];message:string}[]};
const NOTICES=['corner_jump','corner_layer','side_jump','material_point','reaction_layer','uneven_data','negative_values'],KINDS=['value','flux','closed','exchange'];
type Obj=Record<string,unknown>;
const object=(v:unknown):v is Obj=>!!v&&typeof v==='object'&&!Array.isArray(v);
const exact=(v:unknown,keys:string[]):v is Obj=>object(v)&&Object.keys(v).sort().join()===[...keys].sort().join();
const finite=(v:unknown,least=-Infinity):v is number=>typeof v==='number'&&Number.isFinite(v)&&v>=least;
const text=(v:unknown):v is string=>typeof v==='string'&&v.length<=200;
const close=(a:number,b:number,scale:number)=>Math.abs(a-b)<=1e-9*Math.max(scale,1e-300);

/** Shape of a stored recipe. Python checks its units, numbers and geometry. */
export function readSpatialRecipe(value:unknown):SpatialRecipe{
  const fail=():never=>{throw new Error('The stored mesh and data of the spatial model are not valid.');};
  if(!exact(value,['format','version','sourceSignature','mesh','regions','values','fields'])||value.format!=='rage.spatial-execution'||value.version!==1||!text(value.sourceSignature)||!object(value.mesh)||!Array.isArray(value.regions)||!object(value.values)||!object(value.fields))return fail();
  for(const row of Object.values(value.mesh))if(!(exact(row,['cells','ratio'])?Number.isInteger(row.cells)&&text(row.ratio):exact(row,['edges','unit'])&&text(row.unit)&&Array.isArray(row.edges)&&row.edges.every(text)))fail();
  for(const row of value.regions)if(!exact(row,['id','name','unit','box'])||!text(row.id)||!text(row.name)||!text(row.unit)||!object(row.box)||Object.values(row.box).some(pair=>!Array.isArray(pair)||pair.length!==2||!pair.every(text)))fail();
  for(const row of Object.values(value.values))if(!exact(row,['text','unit'])||!text(row.text)||!text(row.unit))fail();
  for(const row of Object.values(value.fields))if(!exact(row,['unit','background','regions'])||!text(row.unit)||!text(row.background)||!object(row.regions)||!Object.values(row.regions).every(text))fail();
  return value as SpatialRecipe;
}
export function readSpatialEvidence(result:ConjuntoResultados,fail:(path:string,reason:string)=>never):SpatialEvidence{
  const reject=(reason:string):never=>fail('procedencia.spatial',reason),value:unknown=result.procedencia.spatial;
  if(!exact(value,['version','sourceSignature','recipe','fields','axes','cells','checkCells','regions','sides','errorEstimate','notices'])||value.version!==1)return reject('Expected spatial evidence version 1 with exactly its fields.');
  const evidence=value as unknown as SpatialEvidence,axes=evidence.axes,estimate=evidence.errorEstimate as unknown;
  try{readSpatialRecipe(evidence.recipe);}catch(error){return reject((error as Error).message);}
  if(result.procedencia.motor!=='rage.spatial'||evidence.recipe.sourceSignature!==evidence.sourceSignature)return reject('The evidence and its recipe do not match.');
  if(!Array.isArray(axes)||axes.length<1||axes.length>3||result.ejes.length!==axes.length)return reject('One to three coordinates are executed.');
  axes.forEach((row,n)=>{
    const axis=result.ejes[n];
    if(!exact(row,['id','edges','cells','smallest','largest'])||axis.id!==row.id||axis.rol!=='coordenada'||!Array.isArray(row.edges)||row.edges.length!==axis.valores.length+1||row.cells!==axis.valores.length||!row.edges.every(e=>finite(e)))reject('The mesh is not that of the result.');
    axis.valores.forEach((c,i)=>{const [a,b]=[row.edges[i],row.edges[i+1]];if(b<=a||!close(c,(a+b)/2,Math.abs(row.edges[0])+Math.abs(row.edges.at(-1)!)))reject('The published coordinates are the cell centres.');});
  });
  if(evidence.cells!==axes.reduce((n,a)=>n*a.cells,1)||evidence.checkCells!==evidence.cells*3**axes.length)reject('The cell counts disagree with the mesh.');
  const series=new Map(result.series.map(row=>[row.id,row])),names=axes.map(a=>a.id),{fields,sides}=evidence;
  const flat=(values:unknown):unknown[]=>Array.isArray(values)?values.flatMap(flat):[values],same=(a:unknown[],b:unknown[])=>a.length===b.length&&a.every((v,i)=>v===b[i]);
  if(axes.some(a=>{const chosen=evidence.recipe.mesh[a.id] as {cells?:number;edges?:string[]}|undefined;return !chosen||a.cells!==(chosen.edges?chosen.edges.length-1:chosen.cells);}))reject('The mesh is that of the recipe.');
  const material=flat(evidence.regions);if(material.length!==evidence.cells||material.some(v=>!Number.isInteger(v)||(v as number)< -1||(v as number)>=evidence.recipe.regions.length))reject('Every cell has the background or one region of the recipe.');
  if(!Array.isArray(fields)||!fields.length||fields.some(f=>!exact(f,['id','latex','family','unit','fluxUnit','totalUnit'])||!Object.values(f).every(v=>typeof v==='string'))||new Set(fields.map(f=>f.id)).size!==fields.length)return reject('Every field occurs once with its units.');
  if(!Array.isArray(sides)||sides.length!==2*axes.length||new Set(sides.map(s=>s.axis+':'+s.end)).size!==2*axes.length||new Set(sides.map(s=>s.id)).size!==sides.length)return reject('Every side of the domain occurs once.');
  for(const side of sides)if(!exact(side,['id','axis','end','conditions'])||!names.includes(side.axis)||!['lower','upper'].includes(side.end)||!Array.isArray(side.conditions)||!same(side.conditions.map(c=>c.field),fields.map(f=>f.id))||side.conditions.some(c=>!exact(c,['field','kind','meshDependent'])||!KINDS.includes(c.kind)||typeof c.meshDependent!=='boolean'))reject('Every side has one condition for each field.');
  if(!exact(estimate,['method','factor','fields'])||estimate.method!=='cells_cut_in_three'||estimate.factor!==1.5||!object(estimate.fields)||!same(Object.keys(estimate.fields).sort(),fields.map(f=>f.id).sort()))return reject('Invalid error estimate.');
  const ids=sides.map(s=>s.id);
  fields.forEach((row,n)=>{
    const read=(id:string,along:string[],unit:string)=>{const found=series.get(id);if(!found||!same(found.ejes,along)||found.unidadSI!==unit||!flat(found.valores).every(v=>finite(v)))reject(`The series ${id} is missing or has other axes or units.`);return flat(found!.valores) as number[];};
    const values=read('field:'+row.id,names,row.unit),absolute=row.unit==='K';if(absolute&&values.some(v=>v<=0))reject('An absolute temperature is positive.');
    const negative=row.unit!=='K'&&values.some(v=>v< -1e-12*values.reduce((n,u)=>Math.max(n,Math.abs(u)),0));
    if(!Array.isArray(evidence.notices)||negative!==evidence.notices.some(note=>note?.code==='negative_values'&&note.field===row.id))reject('Negative values are reported exactly where they occur.');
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
    const [made]=read('production:'+row.id,[],row.totalUnit),tests=['balance:','cell_balance:'];
    if(Math.abs(sum-made)>1e-8*(exchanged+Math.abs(made)))reject('The flow through the sides does not balance the production.');
    if(tests.some(id=>!result.verificaciones.some(c=>c.id===id+row.id)))reject('The checks of the solution are missing.');
    const found=(estimate.fields as Obj)[row.id];
    if(!exact(found,['maximum','rootMeanSquare','location','sides'])||!finite(found.maximum,0)||!finite(found.rootMeanSquare,0)||!Array.isArray(found.location)||found.location.length!==axes.length||!found.location.every(v=>finite(v))||!object(found.sides)||!same(Object.keys(found.sides).sort(),[...ids].sort())||!Object.values(found.sides).every(v=>finite(v,0)))reject('Invalid error estimate.');
  });
  if(!result.verificaciones.some(row=>row.id==='linear_residual'))reject('The checks of the solution are missing.');
  if(result.estado==='resuelto'&&result.verificaciones.some(row=>!finite(row.valor,0)||row.valor>row.tolerancia))reject('A solved spatial result meets all its checks.');
  if(!Array.isArray(evidence.notices)||evidence.notices.some(row=>!exact(row,['code','field','sides','message'])||!NOTICES.includes(row.code)||!fields.some(f=>f.id===row.field)||!row.sides.every(id=>ids.includes(id))||!row.message))reject('Invalid notice.');
  if(new Set(result.verificaciones.map(row=>row.id)).size!==result.verificaciones.length)reject('Every check occurs once.');
  if(new Set(evidence.notices.map(row=>JSON.stringify([row.code,row.field,[...row.sides].sort()]))).size!==evidence.notices.length||evidence.notices.some(row=>new Set(row.sides).size!==row.sides.length))reject('Every notice occurs once.');
  const told=new Set(evidence.notices.flatMap(note=>note.sides.map(side=>note.field+' '+side))),marked=sides.flatMap(side=>side.conditions.filter(c=>c.meshDependent).map(c=>c.field+' '+side.id));
  if(marked.length!==told.size||!marked.every(id=>told.has(id)))reject('A total depends on the mesh exactly where a notice says so.');
  return evidence;
}
