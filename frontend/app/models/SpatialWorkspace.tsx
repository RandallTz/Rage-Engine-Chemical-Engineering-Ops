'use client';
import {useEffect,useRef,useState,type ReactNode} from 'react';
import Link from 'next/link';
import {useRouter} from 'next/navigation';
import type {HojaMotor} from '../motor/hojasMotor';
import {guardarHoja,leerHojas} from '../motor/hojasMotor';
import {firmaHoja} from '../motor/modeloHojaMotor';
import {guardarResultadoMotor,saveRejectedAttempt} from '../motor/resultadosMotor';
import FormulaMateria from '../motor/FormulaMateria';
import AssessmentText from './AssessmentText';
import Progress from './Progress';
import {problemText} from './english';
import {freeBox,loadSpatial,previewSpatial,recipeFor,setRegions,solveSpatial,spatialSourceSignature,withRecipe,type LoadedSpatial,type SpatialPreview} from './spatialSelection';
import type {Nested,SpatialRecipe,SpatialTimes} from '../../motores/resultados/spatial';
import {spatialWords} from './spatialWords';
import {modelUrl} from './workflow';
import styles from './workspace.module.css';
import ui from './spatialWorkspace.module.css';

const UNITS:Record<string,string[]>={K:['K','degC'],m:['m','cm','mm'],s:['s','min','h','day']};
const TOLERANCES=[['1e-3','Quick'],['1e-5','Normal'],['1e-7','Fine']] as const;
const brief=(v:number)=>Number(v.toPrecision(4)).toString();
/** Reads the published problem again when the deduction changes. An answer for an earlier deduction is never shown. */
function useSpatial(model:HojaMotor){
  const source=spatialSourceSignature(model),[attempt,setAttempt]=useState(0),key=`${attempt}:${source}`;
  const [state,setState]=useState<{key:string;loaded?:LoadedSpatial;error?:Error}>();
  useEffect(()=>{
    const latest=leerHojas().find(row=>row.id===model.id);if(!latest)return;
    const abort=new AbortController();
    loadSpatial(latest,abort.signal).then(loaded=>{if(!abort.signal.aborted)setState({key,loaded});}).catch(error=>{if(!abort.signal.aborted)setState({key,error:error as Error});});
    return()=>abort.abort();
  },[key,model.id]);
  const current=state?.key===key?state:undefined;
  return {...current,retry:()=>setAttempt(n=>n+1),show:(preview:SpatialPreview)=>setState({key,loaded:{preview,outdated:false}})};
}
function Refusal({error,retry,id,children}:{error:Error;retry:()=>void;id:string;children?:ReactNode}){
  return <><section className={styles.executionSelection} aria-label="Spatial discretization"><h2>This model cannot be discretized yet</h2><p role="alert">{problemText(error)}</p><AssessmentText error={error}/><p><Link href={modelUrl(id)}>Review Model →</Link></p><button className={styles.secondary} onClick={retry}>Try again</button></section>{children}</>;
}
/** The published problem: what the discretization reads. */
function Problem({preview}:{preview:SpatialPreview}){
  return <section className={styles.executionSelection} aria-label="Published spatial problem"><h2>Problem to discretize</h2>
    {preview.fields.map((field,n)=>{const words=spatialWords(field,preview.fields);return <div key={field.id}>{preview.fields.length>1&&<h3>{words.field}</h3>}<FormulaMateria bloque latex={field.equation.latex} lectura="Field equation"/>
      <table className={ui.table}><thead><tr><th>Side</th><th>Place</th><th>Condition</th><th>Equation from the deduction</th></tr></thead><tbody>{preview.sides.map(side=>{const axis=preview.axes.find(a=>a.id===side.axis)!,condition=side.conditions[n];return <tr key={side.id}><td>{side.id}</td><td>{side.axis} = {brief(side.end==='lower'?axis.lower:axis.upper)} m</td><td>{words.kind[condition.kind]}</td><td><FormulaMateria latex={condition.latex} lectura={`Condition on ${side.id}`}/></td></tr>;})}{preview.time?.starts.filter(row=>row.field===field.id).map(row=><tr key="start"><td>start</td><td>{preview.time!.id} = {brief(preview.time!.begins)} s</td><td>Value at the start</td><td><FormulaMateria latex={row.latex} lectura="Value at the start"/></td></tr>)}</tbody></table></div>;})}
  </section>;
}
/** The cells and the regions, in the proportions of the body. */
function MeshDrawing({preview}:{preview:SpatialPreview}){
  const mesh=preview.mesh!,[x,y]=mesh.axes,W=640,wide=x.edges.at(-1)!-x.edges[0],tall=y?y.edges.at(-1)!-y.edges[0]:0;
  const H=y?Math.min(420,Math.max(60,W*tall/wide)):60,scale=y&&W*tall/wide>420?420/tall*wide:W;
  const px=(v:number)=>(v-x.edges[0])/wide*scale,py=(v:number)=>y?H-(v-y.edges[0])/tall*H:0;
  const thin=(edges:number[])=>{const step=Math.max(1,Math.ceil((edges.length-1)/80));return {step,shown:edges.filter((_,i)=>i%step===0||i===edges.length-1)};},a=thin(x.edges),b=y?thin(y.edges):{step:1,shown:[]};
  const z=mesh.axes[2],half=z?Math.floor(z.cells/2):0,region=(i:number,j:number)=>[i,...(y?[j]:[]),...(z?[half]:[])].reduce<Nested>((row,k)=>(row as Nested[])[k],mesh.regions) as number;
  const tints=['#dbe8e0','#e9dfcb','#d7e0ee','#ead6d6','#e1dbec','#dfe6c9'];
  const blocks:{key:string;x:number;y:number;w:number;h:number;fill:string}[]=[];
  // Neighbouring cells of one region along x are drawn as one rectangle.
  for(let j=0;j<(y?.cells??1);j++)for(let i=0;i<x.cells;){const r=region(i,j);let k=i+1;while(k<x.cells&&region(k,j)===r)k++;if(r>=0)blocks.push({key:`${i}:${j}`,x:px(x.edges[i]),y:y?py(y.edges[j+1]):0,w:px(x.edges[k])-px(x.edges[i]),h:y?py(y.edges[j])-py(y.edges[j+1]):H,fill:tints[r%tints.length]});i=k;}
  return <figure className={ui.mesh}><svg viewBox={`-1 -1 ${scale+2} ${H+2}`} width={scale} role="img" aria-label={`Mesh of ${mesh.cells} cells`}>
    {blocks.map(({key,...rect})=><rect key={key} x={rect.x} y={rect.y} width={rect.w} height={rect.h} fill={rect.fill}/>)}
    {a.shown.map(v=><path key={`x${v}`} d={`M${px(v)} 0V${H}`}/>)}{b.shown.map(v=><path key={`y${v}`} d={`M0 ${py(v)}H${scale}`}/>)}<rect width={scale} height={H} className={ui.frame}/></svg>
    {z&&<figcaption>The drawing is a cut across z = {brief((z.edges[half]+z.edges[half+1])/2)} m, through the middle layer of {z.cells}.</figcaption>}
    {(a.step>1||b.step>1)&&<figcaption>The drawing shows one line in every {Math.max(a.step,b.step)}; the mesh has all of them.</figcaption>}</figure>;
}
function Units({unit,label,change,units}:{unit:string;label:string;change:(unit:string)=>void;units?:string[]}){
  return units?<select aria-label={label} value={unit} onChange={e=>change(e.target.value)}>{[...new Set([...units,unit])].map(u=><option key={u} value={u}>{u==='degC'?'°C':u}</option>)}</select>:<input aria-label={label} className={ui.unit} value={unit} onChange={e=>change(e.target.value)}/>;
}

/** `children` is what the workspace shows when the common discretization does not cover the model. */
export function SpatialTransform({model,children}:{model:HojaMotor;children?:ReactNode}){
  const spatial=useSpatial(model),preview=spatial.loaded?.preview;
  if(spatial.error)return <Refusal error={spatial.error} retry={spatial.retry} id={model.id}>{children}</Refusal>;
  if(!preview)return <section className={styles.executionSelection}><Progress label="Reading the published equation and its conditions…"/></section>;
  return <><Problem preview={preview}/><MeshForm key={preview.sourceSignature} model={model} loaded={spatial.loaded!} show={spatial.show}/></>;
}
function MeshForm({model,loaded,show}:{model:HojaMotor;loaded:LoadedSpatial;show:(preview:SpatialPreview)=>void}){
  const {preview}=loaded,stored=model.spatialSelection?.recipe,axes=preview.axes;
  const [recipe,setRecipe]=useState<SpatialRecipe>(()=>recipeFor(preview,stored)),[error,setError]=useState<Error>(),[busy,setBusy]=useState(false),controller=useRef<AbortController|null>(null);
  useEffect(()=>()=>controller.current?.abort(),[]);
  const geometry=(r:SpatialRecipe|undefined)=>r&&JSON.stringify([r.sourceSignature,r.mesh,r.regions]),saved=!!preview.mesh&&geometry(stored)===geometry(recipe);
  const varying=preview.data.some(d=>d.varies);
  async function use(){
    const abort=new AbortController();controller.current?.abort();controller.current=abort;setBusy(true);setError(undefined);
    try{
      const latest=leerHojas().find(row=>row.id===model.id);if(!latest)throw new Error('The model is no longer available.');
      const source=spatialSourceSignature(latest),next=await previewSpatial(latest,recipe,abort.signal);abort.signal.throwIfAborted();
      const now=leerHojas().find(row=>row.id===model.id);if(!now||spatialSourceSignature(now)!==source)throw new Error('The model changed while the mesh was prepared. Choose it again.');
      guardarHoja(withRecipe(now,recipe));show(next);
    }catch(failure){if(!abort.signal.aborted)setError(failure as Error);}finally{if(controller.current===abort)setBusy(false);}
  }
  const setMesh=(id:string,part:Partial<{cells:number;ratio:string}>)=>setRecipe(r=>({...r,mesh:{...r.mesh,[id]:{...(('cells' in r.mesh[id])?r.mesh[id]:{cells:40,ratio:'1'}),...part}}}));
  const region=(id:string,part:Partial<SpatialRecipe['regions'][number]>)=>setRecipe(r=>setRegions(r,r.regions.map(row=>row.id===id?{...row,...part}:row)));
  function addRegion(){
    let n=1;while(recipe.regions.some(row=>row.id===`region_${n}`))n++;
    setRecipe(r=>setRegions(r,[...r.regions,{id:`region_${n}`,name:`Region ${n}`,unit:'cm',box:freeBox(axes,r.regions)}]));
  }
  const total=axes.reduce((count,axis)=>{const row=recipe.mesh[axis.id];return count*('cells' in row?row.cells:row.edges.length-1);},1);
  return <section className={styles.executionSelection} aria-label="Spatial discretization"><h2>Mesh and discretization</h2>
    <p>The body is divided in cells and the balance is written for each one, so what leaves a cell enters its neighbour exactly. Up to {preview.limits.cells.toLocaleString('en')} cells.</p>
    {loaded.outdated&&<p role="alert" className={styles.error}>The deduction changed after this mesh was chosen. Your mesh and data are kept below: review them and use them again.</p>}
    {loaded.problem&&<p role="alert" className={styles.error}>The stored mesh no longer applies. {problemText(loaded.problem)}</p>}
    <div className={ui.fields}>{axes.map(axis=>{const row=recipe.mesh[axis.id];return <fieldset key={axis.id}><legend>Along {axis.id} · {brief(axis.upper-axis.lower)} m</legend>{'cells' in row?<><label>Cells<input type="number" min={1} max={preview.limits.cells} value={row.cells||''} onChange={e=>setMesh(axis.id,{cells:Math.round(Number(e.target.value))})}/></label><label>Last cell ÷ first cell<input value={row.ratio} inputMode="decimal" onChange={e=>setMesh(axis.id,{ratio:e.target.value})}/><small>1 gives equal cells. 0.1 makes the last ones ten times smaller.</small></label></>:<><p>{row.edges.length-1} cells with given limits.</p><button className={styles.secondary} onClick={()=>setMesh(axis.id,{})}>Use equal cells</button></>}</fieldset>;})}</div>
    {(varying||recipe.regions.length>0)&&<><h3>Regions</h3><p>A region is {axes.length>2?'a box':axes.length>1?'a rectangle':'a part of the coordinate'} with its own value of {preview.data.filter(d=>d.varies).map(d=>d.id).join(', ')||'the data that vary in space'}, for example another material. Two regions may touch but not overlap. The mesh follows their limits.</p>
      {recipe.regions.map(row=><fieldset key={row.id} className={ui.region}><legend>{row.name||row.id}</legend><label>Name<input value={row.name} onChange={e=>region(row.id,{name:e.target.value})}/></label>{axes.map(axis=>([0,1] as const).map(k=><label key={axis.id+k}>{axis.id} {k?'to':'from'}<input inputMode="decimal" value={row.box[axis.id][k]} onChange={e=>region(row.id,{box:{...row.box,[axis.id]:row.box[axis.id].map((v,i)=>i===k?e.target.value:v) as [string,string]}})}/></label>))}<label>Unit<Units unit={row.unit} units={UNITS.m} label={`Unit of ${row.name}`} change={unit=>region(row.id,{unit})}/></label><button className={styles.secondary} onClick={()=>setRecipe(r=>setRegions(r,r.regions.filter(other=>other.id!==row.id)))}>Remove</button></fieldset>)}
      <button className={styles.secondary} disabled={recipe.regions.length>=preview.limits.regions} onClick={addRegion}>Add a region</button></>}
    {error&&<><p role="alert" className={styles.error}>{problemText(error)}</p></>}
    <p className={ui.actions}><button className={styles.primary} disabled={busy||saved||!Number.isFinite(total)||total<1} onClick={()=>void use()}>{busy?'Preparing the mesh…':saved?'Mesh in use':'Use this mesh'}</button> {saved?<Link href={modelUrl(model.id,'solve')}>Continue to Solve →</Link>:<span>{total.toLocaleString('en')} cells before following the regions</span>}</p>
    {saved&&preview.mesh&&<><MeshDrawing preview={preview}/><table className={ui.table}><thead><tr><th>Coordinate</th><th>Cells</th><th>Smallest cell, m</th><th>Largest cell, m</th></tr></thead><tbody>{preview.mesh.axes.map(axis=><tr key={axis.id}><td>{axis.id}</td><td>{axis.cells}</td><td>{brief(axis.smallest)}</td><td>{brief(axis.largest)}</td></tr>)}</tbody></table>
      <p>{preview.mesh.cells.toLocaleString('en')} cells, with one unknown value of each field in each cell. Solve also runs a mesh of {preview.mesh.checkCells.toLocaleString('en')} cells to estimate the error.</p></>}
    <h3>Discrete equations</h3><dl className={ui.scheme}>{preview.scheme.map(row=><div key={row.title}><dt>{row.title}</dt><dd><FormulaMateria bloque latex={row.latex} lectura={row.title}/></dd></div>)}</dl>
    <p>Q is the flow that leaves the cell P through a face, K the coefficient of the flux law, S the source, R what a balance gains for each unit of a field, A the area of the face, d the distance from the centre of a cell to the face and V the volume of the cell.{preview.time&&' C is what a unit of volume stores for each unit of the field. The steps in time are chosen in Solve.'}</p>
  </section>;
}

export function SpatialSolve({model,children}:{model:HojaMotor;children?:ReactNode}){
  const spatial=useSpatial(model),loaded=spatial.loaded;
  if(spatial.error)return <Refusal error={spatial.error} retry={spatial.retry} id={model.id}>{children}</Refusal>;
  if(!loaded)return <section className={styles.executionSelection}><Progress label="Reading the published equation and its conditions…"/></section>;
  if(!loaded.preview.mesh)return <section className={styles.executionSelection} aria-label="Spatial solution"><h2>Choose the mesh first</h2><p role="alert">{loaded.outdated?'The deduction changed after the mesh was chosen.':loaded.problem?problemText(loaded.problem):'This model depends on position, so it is discretized before it is solved.'}</p><Link className={styles.primary} href={modelUrl(model.id,'transform')}>Review the mesh in Transform →</Link></section>;
  return <SolveForm model={model} preview={loaded.preview}/>;
}
function SolveForm({model,preview}:{model:HojaMotor;preview:SpatialPreview}){
  const router=useRouter(),recipe=recipeFor(preview,model.spatialSelection?.recipe),[busy,setBusy]=useState(false),[error,setError]=useState<Error>(),controller=useRef<AbortController|null>(null);
  useEffect(()=>()=>controller.current?.abort(),[]);
  const constants=preview.data.filter(d=>!d.varies),varying=preview.data.filter(d=>d.varies);
  const time=recipe.time,missing=[...(time&&!time.duration.trim()?['duration']:[]),...constants.filter(d=>!recipe.values[d.id].text.trim()).map(d=>d.id),...varying.flatMap(d=>recipe.regions.filter(r=>!recipe.fields[d.id].regions[r.id].trim()).map(r=>`${d.id} in ${r.name}`)),...varying.filter(d=>!recipe.regions.length&&!recipe.fields[d.id].background.trim()).map(d=>d.id)];
  function save(next:SpatialRecipe){controller.current?.abort();try{const latest=leerHojas().find(row=>row.id===model.id);if(latest)guardarHoja(withRecipe(latest,next));setError(undefined);}catch(failure){setError(failure as Error);}}
  const value=(id:string,part:Partial<{text:string;unit:string}>)=>save({...recipe,values:{...recipe.values,[id]:{...recipe.values[id],...part}}});
  const times=(part:Partial<SpatialTimes>)=>save({...recipe,time:{...time!,...part}});
  const field=(id:string,part:Partial<SpatialRecipe['fields'][string]>)=>save({...recipe,fields:{...recipe.fields,[id]:{...recipe.fields[id],...part}}});
  async function run(){
    const abort=new AbortController();controller.current?.abort();controller.current=abort;setBusy(true);setError(undefined);
    const current=leerHojas().find(row=>row.id===model.id);if(!current){setBusy(false);return;}
    const pin=firmaHoja(current),changed='The model changed while solving. The outdated result was discarded.';
    try{
      const result=await solveSpatial(current,pin,abort.signal);
      const latest=leerHojas().find(row=>row.id===model.id);if(!latest||firmaHoja(latest)!==pin)throw new Error(changed);
      await guardarResultadoMotor(model.id,result,abort.signal);
      const saved=leerHojas().find(row=>row.id===model.id);if(!saved||firmaHoja(saved)!==pin)throw new Error(changed);
      guardarHoja({...saved,resultado:undefined,resultadoRef:{firma:pin,estado:'resuelto',fecha:new Date().toISOString()}});router.push(modelUrl(model.id,'results'));
    }catch(failure){if(!abort.signal.aborted){setError(failure as Error);try{await saveRejectedAttempt(model.id,pin,failure,abort.signal);}catch(storage){if(!abort.signal.aborted)setError(storage as Error);}}}
    finally{if(controller.current===abort)setBusy(false);}
  }
  const label=(d:SpatialPreview['data'][number])=><FormulaMateria latex={d.latex} lectura={d.id}/>,units=(d:SpatialPreview['data'][number])=>d.absolute?UNITS.K:undefined;
  return <><Problem preview={preview}/><section className={styles.executionSelection} aria-label="Spatial solution"><h2>Data</h2><p>{preview.mesh!.cells.toLocaleString('en')} cells · <Link href={modelUrl(model.id,'transform')}>Review the mesh in Transform →</Link></p>
    {constants.length>0&&<table className={ui.table}><thead><tr><th>Quantity</th><th>Value</th><th>Unit</th></tr></thead><tbody>{constants.map(d=><tr key={d.id}><td>{label(d)}</td><td><input aria-label={d.id} inputMode="decimal" value={recipe.values[d.id].text} onChange={e=>value(d.id,{text:e.target.value})}/></td><td><Units unit={recipe.values[d.id].unit} units={units(d)} label={`Unit of ${d.id}`} change={unit=>value(d.id,{unit})}/></td></tr>)}</tbody></table>}
    {varying.map(d=><div key={d.id}><h3>{label(d)} by region</h3><table className={ui.table}><thead><tr><th>Region</th><th>Value</th></tr></thead><tbody>{recipe.regions.map(r=><tr key={r.id}><td>{r.name}</td><td><input aria-label={`${d.id} in ${r.name}`} inputMode="decimal" value={recipe.fields[d.id].regions[r.id]} onChange={e=>field(d.id,{regions:{...recipe.fields[d.id].regions,[r.id]:e.target.value}})}/></td></tr>)}<tr><td>{recipe.regions.length?'Rest of the body':'Whole body'}</td><td><input aria-label={`${d.id} in the rest of the body`} inputMode="decimal" value={recipe.fields[d.id].background} onChange={e=>field(d.id,{background:e.target.value})}/></td></tr></tbody></table><label className={ui.fieldUnit}>Unit <Units unit={recipe.fields[d.id].unit} units={units(d)} label={`Unit of ${d.id}`} change={unit=>field(d.id,{unit})}/></label></div>)}
    {time&&<><h3>Time</h3><div className={ui.fields}><fieldset><legend>From {preview.time!.id} = {brief(preview.time!.begins)} s</legend><label>Duration<input aria-label="Duration" inputMode="decimal" value={time.duration} onChange={e=>times({duration:e.target.value})}/></label><label>Unit<Units unit={time.unit} units={UNITS.s} label="Unit of the duration" change={unit=>times({unit})}/></label></fieldset>
      <fieldset><legend>Results</legend><label>Intervals between results<input aria-label="Intervals between results" type="number" min={1} max={500} value={time.intervals||''} onChange={e=>times({intervals:Math.round(Number(e.target.value))})}/><small>The result has the start and the end of each interval. The calculation takes its own, smaller steps.</small></label></fieldset>
      <fieldset><legend>Accuracy of the steps</legend><label>Allowed error of a step<select aria-label="Allowed error of a step" value={time.tolerance} onChange={e=>times({tolerance:e.target.value})}>{!TOLERANCES.some(([v])=>v===time.tolerance)&&<option value={time.tolerance}>{time.tolerance}</option>}{TOLERANCES.map(([v,name])=><option key={v} value={v}>{name} · {v} of the range of the field</option>)}</select><small>The size of each step follows from it.</small></label></fieldset></div></>}
    {missing.length>0&&<p>Missing: {missing.join(', ')}.</p>}
    {error&&<><p role="alert" className={styles.error}>{problemText(error)}</p><AssessmentText error={error}/></>}
    <p className={ui.actions}><button className={styles.primary} disabled={busy||missing.length>0} onClick={()=>void run()}>Solve</button></p>{busy&&<Progress label="Solving the mesh and the finer mesh of the error estimate…" onCancel={()=>{controller.current?.abort();setBusy(false);}}/>}
    <p>{time?'Finite volumes in space and an implicit method of fourth order in time, with steps that follow the changes. The balance of every cell closes in every step. A second run with smaller cells and steps gives':'Finite volumes. The equations of all the cells are solved together, directly or by iterations, whichever is expected to be faster. There is no tolerance to choose: the result reports its residual, its balance and the estimated error of the mesh.'}{time&&' the estimated error of the result.'}</p>
  </section></>;
}
