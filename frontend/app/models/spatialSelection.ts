/** Mesh, regions and data of a spatial model, and their transport. The equations and the solution stay in Python. */
import type {HojaMotor} from '../motor/hojasMotor';
import type {ResultadoMotor} from '../motor/modeloNumerico';
import {readSpatialRecipe,type Nested,type SideKind,type SpatialField,type SpatialRecipe} from '../../motores/resultados/spatial';
import {leerResultados} from '../../motores/resultados/lector';
import {ModelDiagnosticError,responseError} from '../../motores/modelo/assessment';
import {steadySignature} from '../../motores/modelo/steadyContract';
import {equationSource} from './modelRequest';

export type SavedSpatialSelection={version:1;recipe:SpatialRecipe};
export type SpatialDatum={id:string;latex:string;unit:string;varies:boolean;positive:boolean;absolute:boolean};
/** What a model in time starts from. */
export type SpatialStart={id:string;begins:number;unit:'s';starts:{field:string;equationId:string;latex:string}[]};
export type SpatialPreview={format:'rage.spatial-discretization';version:1;modelId:string;sourceSignature:string;fields:(SpatialField&{equation:{id:string;latex:string};fluxLaw:{id:string;latex:string}})[];
  axes:{id:string;lower:number;upper:number;unit:'m'}[];sides:{id:string;axis:string;end:'lower'|'upper';conditions:{field:string;kind:SideKind;equationId:string;latex:string}[]}[];data:SpatialDatum[];scheme:{title:string;latex:string}[];limits:{cells:number;regions:number};time:SpatialStart|null;
  mesh:{axes:{id:string;edges:number[];cells:number;smallest:number;largest:number}[];cells:number;checkCells:number;regions:Nested[]}|null};

/** A model whose recorded deduction declares a body: it is discretized in Transform. A model with a selected time formulation
 * keeps it, because a body may also be declared only to integrate a balance over it. */
export function isSpatialModel(model:HojaMotor){
  const book=model.commonModel?.motores.equationWorkbench??model.equationWorkbench;
  return !model.derivedSelection&&!model.commonModel?.flowsheet&&!!book?.operations.slice(0,book.cursor).some(op=>op.kind==='declare_spatial_domain');
}
export function readSavedSpatial(value:unknown):SavedSpatialSelection{
  const saved=value as SavedSpatialSelection;
  if(!saved||typeof saved!=='object'||Object.keys(saved).sort().join()!=='recipe,version'||saved.version!==1)throw new Error('The stored mesh and data of the spatial model are not valid.');
  readSpatialRecipe(saved.recipe);return saved;
}
export const spatialSourceSignature=(model:HojaMotor)=>steadySignature(equationSource(model));
export const withRecipe=(model:HojaMotor,recipe:SpatialRecipe|undefined):HojaMotor=>({...model,spatialSelection:recipe&&{version:1,recipe},resultado:undefined,resultadoRef:undefined,chartReference:undefined});

async function request(endpoint:'compilation'|'resolver',model:HojaMotor,recipe:SpatialRecipe|null,signal?:AbortSignal):Promise<unknown>{
  const timeout=AbortSignal.timeout(600000);
  const response=await fetch(`${process.env.NEXT_PUBLIC_API_URL??'http://localhost:8004'}/modelo/${endpoint}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...equationSource(model),spatialExecution:recipe}),cache:'no-store',signal:signal?AbortSignal.any([signal,timeout]):timeout});
  const value=await response.json();if(!response.ok)throw responseError(value,response.status,'The spatial model was rejected.');return value;
}
export function readSpatialPreview(value:unknown,modelId:string):SpatialPreview{
  const p=value as SpatialPreview;
  if(!p||p.format!=='rage.spatial-discretization'||p.version!==1||p.modelId!==modelId||typeof p.sourceSignature!=='string'||![p.fields,p.axes,p.sides,p.data,p.scheme].every(Array.isArray)||!p.axes.length||!p.fields.length||p.sides.length!==2*p.axes.length||!Number.isInteger(p.limits?.cells)||p.time!==null&&(!Number.isFinite(p.time?.begins)||p.time.starts?.length!==p.fields.length))throw new Error('Invalid discretization preview.');
  if(p.mesh&&(p.mesh.axes.length!==p.axes.length||p.mesh.axes.some((axis,n)=>axis.id!==p.axes[n].id||axis.edges.length!==axis.cells+1||axis.edges.some((e,i)=>!Number.isFinite(e)||i>0&&e<=axis.edges[i-1]))||p.mesh.cells!==p.mesh.axes.reduce((n,a)=>n*a.cells,1)))throw new Error('Invalid mesh preview.');
  return p;
}
export async function previewSpatial(model:HojaMotor,recipe:SpatialRecipe|null,signal?:AbortSignal){return readSpatialPreview(await request('compilation',model,recipe,signal),model.id);}
const codeOf=(error:ModelDiagnosticError)=>error.diagnostics[0]?.code;
export type LoadedSpatial={preview:SpatialPreview;/** The deduction changed after the mesh was chosen. */outdated:boolean;/** The stored mesh no longer applies. */problem?:Error};
/** The published problem with the stored mesh; without it when the deduction or the body changed. */
export async function loadSpatial(model:HojaMotor,signal?:AbortSignal):Promise<LoadedSpatial>{
  const recipe=model.spatialSelection?.recipe;
  if(recipe)try{return {preview:await previewSpatial(model,recipe,signal),outdated:false};}
  catch(error){
    if(signal?.aborted||!(error instanceof ModelDiagnosticError))throw error;
    // The problem itself may be refused: then the second request gives that reason.
    const preview=await previewSpatial(model,null,signal),outdated=codeOf(error)==='outdated_recipe';
    return {preview,outdated,...(outdated?{}:{problem:error})};
  }
  return {preview:await previewSpatial(model,null,signal),outdated:false};
}
/** A recipe for the current deduction that keeps every earlier choice that still has a meaning. */
export function recipeFor(preview:SpatialPreview,previous?:SpatialRecipe):SpatialRecipe{
  const axes=preview.axes.map(axis=>axis.id),regions=(previous?.regions??[]).filter(row=>Object.keys(row.box).sort().join()===[...axes].sort().join());
  return {format:'rage.spatial-execution',version:preview.time?2:1,...(preview.time&&{time:previous?.time??{duration:'',unit:'s',intervals:20,tolerance:'1e-5'}}),sourceSignature:preview.sourceSignature,mesh:Object.fromEntries(axes.map(id=>[id,previous?.mesh[id]??{cells:axes.length>2?12:40,ratio:'1'}])),regions,
    values:Object.fromEntries(preview.data.filter(d=>!d.varies).map(d=>[d.id,previous?.values[d.id]??{text:'',unit:d.unit}])),
    fields:Object.fromEntries(preview.data.filter(d=>d.varies).map(d=>[d.id,withRegions(previous?.fields[d.id]??{unit:d.unit,background:'',regions:{}},regions)]))};
}
const withRegions=(field:SpatialRecipe['fields'][string],regions:SpatialRecipe['regions'])=>({...field,regions:Object.fromEntries(regions.map(row=>[row.id,field.regions[row.id]??'']))});
/** Every field has one value for each region, also after a region is added or removed. */
export const setRegions=(recipe:SpatialRecipe,regions:SpatialRecipe['regions']):SpatialRecipe=>({...recipe,regions,fields:Object.fromEntries(Object.entries(recipe.fields).map(([id,field])=>[id,withRegions(field,regions)]))});

export async function solveSpatial(model:HojaMotor,signature:string,signal?:AbortSignal):Promise<ResultadoMotor>{
  const recipe=model.spatialSelection?.recipe;if(!recipe)throw new Error('Choose the mesh in Transform first.');
  const common=leerResultados(await request('resolver',model,recipe,signal));
  const result:ResultadoMotor={version:4,motor:'rage.spatial',modo:'steady',metodo:String(common.procedencia.metodo),tiempos:[],x:[],dx:1,valores:[],componentes:[],estado:'resuelto',mensaje:'',pasos:0,rechazados:0,conservacion:[],unidadEstado:'mixta',firma:signature,commonResult:common,verificationChecks:common.verificaciones};
  validateSavedSpatial(result,model.id,signature);
  if(JSON.stringify(common.procedencia.spatial!.recipe)!==JSON.stringify(recipe)&&steadySignature(common.procedencia.spatial!.recipe)!==steadySignature(recipe))throw new Error('The result belongs to another mesh or other data.');
  return result;
}
export function validateSavedSpatial(result:ResultadoMotor,id:string,signature:string){
  if(result.version!==4||result.motor!=='rage.spatial'||result.firma!==signature||result.estado!=='resuelto'||result.commonResult?.modeloId!==id||result.commonResult.estado!=='resuelto'||!result.commonResult.procedencia.spatial||result.valores.length||result.tiempos.length)throw new Error('The saved spatial result is invalid or outdated. Run the model again.');
  leerResultados(result.commonResult);
}

const METRES:Record<string,number>={m:1,dm:0.1,cm:0.01,mm:0.001};
/** A box in centimetres for a new region: the widest part of the first coordinate that no region takes, or the whole body. Limits keep all their digits. */
export function freeBox(axes:{id:string;lower:number;upper:number}[],regions:SpatialRecipe['regions']):Record<string,[string,string]>{
  const cm=(v:number)=>Number((v*100).toPrecision(15)).toString(),[first]=axes,taken=regions.map(row=>row.box[first.id].map(v=>(v.trim()?Number(v):NaN)*METRES[row.unit]));
  let free:[number,number]=[first.lower,first.upper];
  if(taken.length&&taken.every(row=>row.every(Number.isFinite))){
    const ends=[first.lower,...taken.map(row=>row[1])],gaps=ends.map(a=>[a,Math.min(first.upper,...taken.map(row=>row[0]).filter(b=>b>=a-1e-12))] as [number,number])
      .filter(([a,b])=>b-a>1e-9*(first.upper-first.lower)&&!taken.some(([low,high])=>low<b-1e-12&&high>a+1e-12));
    if(gaps.length)free=gaps.reduce((best,gap)=>gap[1]-gap[0]>best[1]-best[0]?gap:best);
  }
  return Object.fromEntries(axes.map((axis,n)=>[axis.id,(n?[axis.lower,axis.upper]:free).map(cm) as [string,string]]));
}
