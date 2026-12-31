/** Strict reader for `procedencia.spatial` v1 (docs/contracts/results-format.md).
 * Mirrors core/resultados/spatial.py: the client only validates, Python publishes every value. */
import type {ConjuntoResultados} from './contrato';

export type SideKind='temperature'|'flux'|'insulated'|'convection';
export type MeshAxis={id:string;edges:number[];cells:number;smallest:number;largest:number};
export type SpatialRecipe={format:'rage.spatial-execution';version:1;sourceSignature:string;mesh:Record<string,{cells:number;ratio:string}|{edges:string[];unit:string}>;
  regions:{id:string;name:string;unit:string;box:Record<string,[string,string]>}[];values:Record<string,{text:string;unit:string}>;fields:Record<string,{unit:string;background:string;regions:Record<string,string>}>};
export type SpatialEvidence={version:1;sourceSignature:string;recipe:SpatialRecipe;unknown:string;axes:MeshAxis[];cells:number;checkCells:number;regions:number[]|number[][];heatUnit:string;
  sides:{id:string;axis:string;end:'lower'|'upper';kind:SideKind;meshDependent:boolean}[];errorEstimate:{method:'cells_cut_in_three';factor:number;maximum:number;rootMeanSquare:number;location:number[];sides:Record<string,number>};
  notices:{code:'corner_jump'|'corner_layer'|'side_jump'|'material_point';sides:string[];message:string}[]};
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
  if(!exact(value,['version','sourceSignature','recipe','unknown','axes','cells','checkCells','regions','heatUnit','sides','errorEstimate','notices'])||value.version!==1)return reject('Expected spatial evidence version 1 with exactly its fields.');
  const evidence=value as unknown as SpatialEvidence,axes=evidence.axes,estimate=evidence.errorEstimate as unknown;
  try{readSpatialRecipe(evidence.recipe);}catch(error){return reject((error as Error).message);}
  if(result.procedencia.motor!=='rage.spatial'||evidence.recipe.sourceSignature!==evidence.sourceSignature)return reject('The evidence and its recipe do not match.');
  if(!Array.isArray(axes)||axes.length<1||axes.length>2||result.ejes.length!==axes.length)return reject('One or two coordinates are executed.');
  axes.forEach((row,n)=>{
    const axis=result.ejes[n];
    if(!exact(row,['id','edges','cells','smallest','largest'])||axis.id!==row.id||axis.rol!=='coordenada'||!Array.isArray(row.edges)||row.edges.length!==axis.valores.length+1||row.cells!==axis.valores.length||!row.edges.every(e=>finite(e)))reject('The mesh is not that of the result.');
    axis.valores.forEach((c,i)=>{const [a,b]=[row.edges[i],row.edges[i+1]];if(b<=a||!close(c,(a+b)/2,Math.abs(row.edges[0])+Math.abs(row.edges.at(-1)!)))reject('The published coordinates are the cell centres.');});
  });
  if(evidence.cells!==axes.reduce((n,a)=>n*a.cells,1)||evidence.checkCells!==evidence.cells*3**axes.length)reject('The cell counts disagree with the mesh.');
  const series=new Map(result.series.map(row=>[row.id,row])),field=series.get('temperature');
  if(!field||field.unidadSI!=='K'||field.ejes.join()!==axes.map(a=>a.id).join())reject('The temperature field is missing.');
  const flat=(values:unknown):unknown[]=>Array.isArray(values)?values.flatMap(flat):[values],positive=(values:unknown)=>flat(values).every(v=>finite(v)&&(v as number)>0);
  if(!positive(field!.valores)||axes.some(a=>!series.has('heat_flux_'+a.id)))reject('The temperatures are positive and every coordinate has its heat flux.');
  if(typeof evidence.unknown!=='string'||evidence.heatUnit!==(axes.length===2?'W/m':'W/m^2'))reject('The unknown or the unit of the heat is not valid.');
  if(axes.some(a=>{const chosen=evidence.recipe.mesh[a.id] as {cells?:number;edges?:string[]}|undefined;return !chosen||a.cells!==(chosen.edges?chosen.edges.length-1:chosen.cells);}))reject('The mesh is that of the recipe.');
  const material=flat(evidence.regions);if(material.length!==evidence.cells||material.some(v=>!Number.isInteger(v)||(v as number)< -1||(v as number)>=evidence.recipe.regions.length))reject('Every cell has the background or one region of the recipe.');
  if(!Array.isArray(evidence.sides)||new Set(evidence.sides.map(s=>s.axis+':'+s.end)).size!==2*axes.length||evidence.sides.length!==2*axes.length)reject('Every side of the domain occurs once.');
  for(const side of evidence.sides){
    if(!exact(side,['id','axis','end','kind','meshDependent'])||!axes.some(a=>a.id===side.axis)||!['lower','upper'].includes(side.end)||!['temperature','flux','insulated','convection'].includes(side.kind)||typeof side.meshDependent!=='boolean')reject('Invalid side.');
    if(['heat:','side_flux:','side_temperature:'].some(prefix=>!series.has(prefix+side.id))||!finite(series.get('heat:'+side.id)!.valores))reject('The heat of a side is missing.');
    if(!positive(series.get('side_temperature:'+side.id)!.valores)||(side.kind==='insulated'&&flat(series.get('side_flux:'+side.id)!.valores).some(v=>v!==0)))reject('A side has a positive temperature, and no heat where it is insulated.');
  }
  if(!finite(series.get('generation')?.valores))reject('The generated heat is missing.');
  for(const id of ['linear_residual','energy_balance','cell_balance'])if(!result.verificaciones.some(row=>row.id===id))reject('The checks of the solution are missing.');
  if(result.estado==='resuelto'&&result.verificaciones.some(row=>!finite(row.valor,0)||row.valor>row.tolerancia))reject('A solved spatial result meets all its checks.');
  const ids=evidence.sides.map(s=>s.id);
  if(!exact(estimate,['method','factor','maximum','rootMeanSquare','location','sides'])||![estimate.factor,estimate.maximum,estimate.rootMeanSquare].every(v=>finite(v,0))||!object(estimate.sides)||Object.keys(estimate.sides).sort().join()!==[...ids].sort().join()||!Object.values(estimate.sides).every(v=>finite(v,0)))reject('Invalid error estimate.');
  if(!Array.isArray(evidence.notices)||evidence.notices.some(row=>!exact(row,['code','sides','message'])||!['corner_jump','corner_layer','side_jump','material_point'].includes(row.code)||!row.sides.every(id=>ids.includes(id))||!row.message))reject('Invalid notice.');
  return evidence;
}
