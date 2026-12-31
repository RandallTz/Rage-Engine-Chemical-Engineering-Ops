'use client';
import type {EquationFamily,EquationWorkbenchReport,ExpressionDraft} from './equationWorkbench';
import {AXES,chosen,fieldQuantities,fluxQuantities,openSides,spatialState,type AxisDraft,type SideCondition,type SpatialDraft} from './spatialOperations';
import {currentExpression} from './equationWorkbench';
import {spatialWords} from './spatialWords';
import styles from '../motor/motor.module.css';
import ui from './equationWorkbench.module.css';

const ORDER:SideCondition[]=['value','closed','flux','exchange'];
/** What each entry of a condition asks, by the family of the balance. */
const ASKS={energy:{value:['Temperature of the side','A declared quantity in K, for example T_w.'],flux:['Heat flux that leaves the body','A declared quantity in W/m2. Write −q_w when q_w enters the body.'],coefficient:['Heat transfer coefficient','A declared quantity in W/(m2*K).'],around:['Temperature of the fluid','A declared quantity in K, for example T_inf.']},
  matter:{value:['Mass concentration on the side','A declared quantity in kg/m3, for example c_w.'],flux:['Mass flux that leaves the body','A declared quantity in kg/(m2*s). Write −j_w when j_w enters the body.'],coefficient:['Mass transfer coefficient','A declared quantity in m/s.'],around:['Mass concentration of the surroundings','A declared quantity in kg/m3, for example c_inf.']}} as const;
/** The fields of the spatial operations, inside the existing operation panel. */
export default function SpatialOperationControls({kind,family,draft,change,report,editing}:{kind:string;family:EquationFamily;draft:SpatialDraft;change:(draft:SpatialDraft)=>void;report:EquationWorkbenchReport;editing:boolean}){
  const set=(part:Partial<SpatialDraft>)=>change({...draft,...part}),state=spatialState(report,family),words=spatialWords({id:'',family},[]),asks=ASKS[family==='matter'?'matter':'energy'],domain=draft.domain||state.domainOperations.at(-1)||'';
  const expression=(label:string,value:ExpressionDraft,put:(next:ExpressionDraft)=>void,hint?:string)=><label className={styles.diffusionChoice}>{label}<input aria-label={label} value={currentExpression(value,report.quantities)} onChange={event=>put({text:event.target.value,quantities:report.quantities})}/>{hint&&<span className={styles.groupHint}>{hint}</span>}</label>;
  const names=(rows:{id:string;name:string;unit:string|null}[])=>rows.map(q=><option key={q.id} value={q.id}>{q.name} · {q.unit??'unit not declared'}</option>);
  const axis=(n:number,part:Partial<AxisDraft>)=>set({axes:draft.axes.map((row,i)=>i===n?{...row,...part}:row)});
  if(kind==='declare_fourier_law'){
    const fields=fieldQuantities(report);
    return <><label className={styles.diffusionChoice}>Heat flux of the balance<select aria-label="Heat flux" value={chosen(draft.flux,fluxQuantities(report))} onChange={e=>set({flux:e.target.value})}><option value="">Select the heat flux</option>{names(fluxQuantities(report))}</select></label>
      <label className={styles.diffusionChoice}>Temperature field<select aria-label="Temperature field" value={chosen(draft.potential,fields)} onChange={e=>set({potential:e.target.value})}><option value="">Select the temperature</option>{names(fields)}</select>{!fields.length&&<span className={styles.groupHint}>Declare it first: Dependent quantity, for example T in K, that depends on x and y.</span>}</label>
      {expression('Thermal conductivity',draft.coefficient,coefficient=>set({coefficient}),'A declared constant such as k, or a declared quantity that depends on x and y when the body has more than one material.')}</>;
  }
  if(kind==='declare_spatial_domain')return <fieldset className={styles.operationGroup}><legend>Body with flat sides along the coordinates</legend>
    <label className={styles.diffusionChoice}>Dimensions<select aria-label="Number of dimensions" value={draft.axes.length} disabled={editing} onChange={e=>set({axes:AXES.slice(0,Number(e.target.value)).map((row,n)=>draft.axes[n]??{...row})})}><option value={1}>1 · x (a wall)</option><option value={2}>2 · x and y (a rectangle)</option><option value={3}>3 · x, y and z (a box)</option></select></label>
    <label className={styles.diffusionChoice}>Length unit<input aria-label="Length unit of the body" value={draft.unit} onChange={e=>set({unit:e.target.value})}/></label>
    {draft.axes.map((row,n)=><div key={row.coordinate}>{([['lower',`${row.coordinate} from`,0],['upper',`${row.coordinate} to`,1]] as const).map(([end,label,k])=><div key={end}><label className={styles.diffusionChoice}>{label}<input aria-label={label} value={row[end]} inputMode="decimal" onChange={e=>axis(n,{[end]:e.target.value})}/></label><label className={styles.diffusionChoice}>Name of that side<input aria-label={`Name of the ${end} side of ${row.coordinate}`} value={row.names[k]} onChange={e=>axis(n,{names:row.names.map((name,i)=>i===k?e.target.value:name) as [string,string]})}/></label></div>)}</div>)}</fieldset>;
  const choice=state.domainOperations.length>1&&<label className={styles.diffusionChoice}>Body<select aria-label="Body" value={domain} onChange={e=>set({domain:e.target.value,side:''})}>{state.domainOperations.map(id=><option key={id} value={id}>{id}</option>)}</select></label>;
  if(kind==='expand_spatial_operators')return <>{choice}{!domain&&<p role="note">Record the body and its sides first.</p>}</>;
  const sides=report.spatial?.domains.find(d=>d.id===domain)?.parts??[],open=openSides(report,domain,family);
  return <>{choice}<label className={styles.diffusionChoice}>Side<select aria-label="Side of the body" value={draft.side} disabled={editing} onChange={e=>set({side:e.target.value})}><option value="">Select a side</option>{sides.map(part=><option key={part.name} value={part.name} disabled={!editing&&!open.includes(part.name)}>{part.name} · {part.coordinate} = {part.point} m{open.includes(part.name)?'':' · recorded'}</option>)}</select>{sides.length>0&&<span className={styles.groupHint}>{open.length?`Without a condition: ${open.join(', ')}.`:'Every side has its condition.'}</span>}</label>
    <div className={ui.toolGroup} role="group" aria-label="Kind of condition"><div>{ORDER.map(value=>[value,words.kind[value]] as const).map(([value,label])=><button key={value} aria-pressed={draft.condition===value} disabled={editing} onClick={()=>set({condition:value})}>{label}</button>)}</div></div>
    {draft.condition==='value'&&expression(asks.value[0],draft.value,value=>set({value}),asks.value[1])}
    {draft.condition==='flux'&&expression(asks.flux[0],draft.value,value=>set({value}),asks.flux[1])}
    {draft.condition==='exchange'&&<>{expression(asks.coefficient[0],draft.exchange,exchange=>set({exchange}),asks.coefficient[1])}{expression(asks.around[0],draft.value,value=>set({value}),asks.around[1])}</>}
    {!editing&&['flux','exchange'].includes(draft.condition)&&<p className={styles.groupHint}>This records three operations: the condition on the flux, the flux law on that side, and its substitution.</p>}</>;
}
