'use client';
import {useMemo,useState} from 'react';
import FieldMap from '../../modules/field-map';
import LineChart from '../../modules/line-chart';
import type {ConjuntoResultados} from '../../motores/resultados/contrato';
import type {FieldEstimate,HistoryEstimate,LinearUse,SpatialEvidence} from '../../motores/resultados/spatial';
import {spatialWords} from './spatialWords';
import styles from './workspace.module.css';
import ui from './spatialWorkspace.module.css';

type Nested=number|null|Nested[];
const num=(v:number)=>v===0?'0':Math.abs(v)>=1e6||Math.abs(v)<1e-3?v.toExponential(3):Number(v.toPrecision(6)).toLocaleString('en',{maximumFractionDigits:8});
const at=(values:Nested,cell:number[])=>cell.reduce<Nested>((row,k)=>(row as Nested[])[k],values) as number;
/** One colour for each side, always in the order of the body. The legend and the table name them too. */
const SIDES=['#257de0','#f47230','#00b894','#f2a600','#ee7fac','#008a17'];
const flat=(values:Nested):number[]=>Array.isArray(values)?values.flatMap(flat):[values as number];
function save(rows:(string|number)[][],name:string){
  const url=URL.createObjectURL(new Blob([rows.map(line=>line.join(',')).join('\n')],{type:'text/csv;charset=utf-8'})),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
const METHODS={sparse_lu:'a direct method (sparse LU)',multigrid_krylov:'an iterative method (Krylov with multigrid)'};
/** What solved the equations of the two meshes, and why an iteration was replaced. */
function solved({chosen,check}:NonNullable<SpatialEvidence['linearSystems']>){
  const words=(rows:LinearUse[])=>rows.map(row=>METHODS[row.method]).join(' and '),same=words(chosen)===words(check),reasons=[...new Set([...chosen,...check].flatMap(row=>row.reasons))];
  return `The equations were solved with ${words(chosen)}${same?' on both meshes':`, and those of the check mesh with ${words(check)}`}.${reasons.length?` The direct method replaced the iterative one: ${reasons.join(' ')}`:''}`;
}
/** The published fields of a spatial result: a map, one profile, the flow through each side and the error estimate, at one instant when the
 * model depends on time, and then their history. Nothing is computed here. */
export default function SpatialResults({result}:{result:ConjuntoResultados}){
  const evidence=result.procedencia.spatial!,{axes,time}=evidence,series=new Map(result.series.map(row=>[row.id,row])),instants=time?result.ejes[0].valores:[];
  const [moment,setMoment]=useState(instants.length-1),every=(id:string)=>series.get(id)!.valores as Nested,of=(id:string)=>time?(every(id) as Nested[])[moment]:every(id);
  const [chosen,setChosen]=useState(evidence.fields[0].id),[quantity,setQuantity]=useState(''),[along,setAlong]=useState(0),[layer,setLayer]=useState(2),[cell,setCell]=useState(()=>axes.map(axis=>Math.floor(axis.cells/2)));
  const row=evidence.fields.find(f=>f.id===chosen)!,number=evidence.fields.indexOf(row),words=spatialWords(row,evidence.fields),whole=evidence.errorEstimate.fields[row.id];
  const history=time?whole as HistoryEstimate:undefined,estimate:FieldEstimate=history?{maximum:history.maximum[moment],rootMeanSquare:history.rootMeanSquare[moment],location:history.location[moment],sides:Object.fromEntries(Object.entries(history.sides).map(([id,list])=>[id,list[moment]]))}:whole as FieldEstimate;
  const now=time?` at ${time.axis} = ${num(instants[moment])} s`:'';
  const options=[{id:'',label:words.field,unit:row.unit,source:'field:'+row.id,values:of('field:'+row.id)},...axes.map(axis=>({id:axis.id,label:`${words.flux} along ${axis.id}`,unit:row.fluxUnit,source:`flux:${row.id}:${axis.id}`,values:of(`flux:${row.id}:${axis.id}`)}))];
  const shown=options.find(o=>o.id===quantity)!,{label,unit}=shown,centres=result.ejes.slice(time?1:0).map(axis=>axis.valores),axis=axes[along],flat3=axes.length===3;
  const moved=(n:number,k:number)=>cell.map((v,i)=>i===n?k:v),where=(n:number)=>`${axes[n].id} = ${num(centres[n][cell[n]])} m`,others=axes.map((_,n)=>n).filter(n=>n!==along);
  const inner=centres[along].map((c,k):[number,number]=>[c,at(shown.values,moved(along,k))]);
  const end=(which:'lower'|'upper')=>at(of(`side_value:${row.id}:${evidence.sides.find(s=>s.axis===axis.id&&s.end===which)!.id}`),others.map(n=>cell[n]));
  // The published values on the two sides close the profile; a flux has no such value.
  const points=quantity?inner:[[axis.edges[0],end('lower')] as [number,number],...inner,[axis.edges.at(-1)!,end('upper')] as [number,number]];
  const extremes=(values:Nested)=>flat(values).reduce<[number,number]>(([a,b],v)=>[Math.min(a,v),Math.max(b,v)],[Infinity,-Infinity]),[low,high]=extremes(shown.values);
  // One scale for every instant of the field, so that the colours can be compared. A flux begins too large for that.
  const range=useMemo(()=>time&&!quantity?extremes((series.get('field:'+chosen)!.valores) as Nested):undefined,[result,chosen,quantity]);// eslint-disable-line react-hooks/exhaustive-deps
  const early=(side:(typeof evidence.sides)[number],n:number)=>!!side.conditions[number].unresolved?.includes(n);
  // The map shows two coordinates; a third one is held at the chosen cell.
  const [h,v]=flat3?[0,1,2].filter(n=>n!==layer):[0,1],plane=axes.length>1?centres[h].map((_,i)=>centres[v].map((_,j)=>at(shown.values,cell.map((k,n)=>n===h?i:n===v?j:k)))):undefined;
  const depth=['for one square metre of wall','for one metre of depth',''][axes.length-1],lower=label.toLowerCase();
  const slider=(n:number)=><label key={n}>{axes[n].id} <input type="range" aria-label={`Position along ${axes[n].id}`} min={0} max={axes[n].cells-1} value={cell[n]} onChange={e=>setCell(moved(n,Number(e.target.value)))}/></label>;
  // The core writes the identity of a field; one that the deduction composed says nothing to a reader.
  const readable=(message:string)=>evidence.fields.reduce((text,f)=>{const name=spatialWords(f,evidence.fields).field;return f.id.includes('__')?text.replaceAll(f.id,name[0].toLowerCase()+name.slice(1)):text;},message);
  function download(){
    const columns=evidence.fields.flatMap(f=>['field:'+f.id,...axes.map(a=>`flux:${f.id}:${a.id}`)]).map(id=>series.get(id)!);
    const cells=axes.reduce<number[][]>((all,a)=>all.flatMap(c=>Array.from({length:a.cells},(_,k)=>[...c,k])),[[]]);
    save([[...axes.map(a=>`${a.id} [m]`),...columns.map(c=>`${c.nombre} [${c.unidadSI}]`)],...cells.map(c=>[...c.map((k,n)=>centres[n][k]),...columns.map(s=>at(of(s.id),c))])],'spatial-field.csv');
  }
  function downloadHistory(){
    const columns=result.series.filter(s=>s.ejes.length===1);
    // A flow that depends on the size of the cells is left empty, as in the chart.
    const hidden=(id:string,n:number)=>evidence.sides.some(side=>side.conditions.some(c=>id===`total:${c.field}:${side.id}`&&c.unresolved?.includes(n)));
    save([[`${time!.axis} [s]`,...columns.map(c=>`${c.nombre} [${c.unidadSI}]`)],...instants.map((t,n)=>[t,...columns.map(c=>hidden(c.id,n)?'':(c.valores as number[])[n])])],'spatial-history.csv');
  }
  const line=(id:string):[number,number][]=>instants.map((t,n)=>[t,(every(id) as number[])[n]]),clock={label:`${time?.axis}, s`};
  return <>
    {evidence.fields.length>1&&<div className={ui.choices} role="group" aria-label="Field of the model">{evidence.fields.map(f=><button key={f.id} aria-pressed={f.id===chosen} onClick={()=>setChosen(f.id)}>{spatialWords(f,evidence.fields).field}</button>)}</div>}
    {time&&<section className={styles.executionSelection} aria-label="Instant"><h2>Instant</h2><div className={ui.choices}><button aria-label="Earlier instant" disabled={moment===0} onClick={()=>setMoment(n=>n-1)}>◀</button><label className={ui.clock}><input type="range" aria-label="Instant shown" aria-valuetext={`${num(instants[moment])} s`} min={0} max={instants.length-1} value={moment} onChange={e=>setMoment(Number(e.target.value))}/></label><button aria-label="Later instant" disabled={moment===instants.length-1} onClick={()=>setMoment(n=>n+1)}>▶</button><strong>{time.axis} = {num(instants[moment])} s</strong><span>of {num(instants.at(-1)!)} s</span></div></section>}
    <dl className={ui.facts}><div><dt>Lowest {lower}</dt><dd>{num(low)} {unit}</dd></div><div><dt>Highest {lower}</dt><dd>{num(high)} {unit}</dd></div><div><dt>Largest estimated error of the {words.field.toLowerCase()}</dt><dd>{num(estimate.maximum)} {row.unit}</dd></div><div><dt>Cells</dt><dd>{evidence.cells.toLocaleString('en')}</dd></div></dl>
    {evidence.notices.filter(n=>n.field===row.id).map(n=><p key={n.code+n.sides.join()} role="note" className={ui.notice}>{readable(n.message)}</p>)}
    <section className={styles.executionSelection} aria-label="Field"><h2>{label} in the body{flat3&&` at ${where(layer)}`}{now}</h2>
      <div className={ui.choices} role="group" aria-label="Quantity shown">{options.map(o=><button key={o.id} aria-pressed={o.id===quantity} onClick={()=>setQuantity(o.id)}>{o.label}</button>)}<button onClick={download}>Download CSV</button></div>
      {flat3&&<div className={ui.choices} role="group" aria-label="Cut of the body">{axes.map((a,n)=><button key={a.id} aria-pressed={layer===n} onClick={()=>setLayer(n)}>Cut across {a.id}</button>)}{slider(layer)}</div>}
      {plane&&<><FieldMap label={label} unit={unit} x={{label:`${axes[h].id}, m`,edges:axes[h].edges}} y={{label:`${axes[v].id}, m`,edges:axes[v].edges}} values={plane} scale={quantity?'diverging':'sequential'} range={range} cut={along===h?{along:'x',at:centres[v][cell[v]]}:along===v?{along:'y',at:centres[h][cell[h]]}:undefined} onPick={({i,j})=>setCell(cell.map((k,n)=>n===h?i:n===v?j:k))}/><p>Each cell has one colour, that of its mean value. The dark lines join equal values.{range&&' The colours have the same meaning at every instant.'} Click the map to move the profile{along===h||along===v?', whose place is the dashed line':''}.</p></>}
    </section>
    <section className={styles.executionSelection} aria-label="Profile"><h2>Profile along {axis.id}{others.length>0&&` at ${others.map(where).join(', ')}`}{now}</h2>
      {others.length>0&&<div className={ui.choices} role="group" aria-label="Direction of the profile">{axes.map((a,n)=><button key={a.id} aria-pressed={along===n} onClick={()=>setAlong(n)}>Along {a.id}</button>)}{others.map(slider)}</div>}
      <LineChart label={`${label} along ${axis.id}`} x={{label:`${axis.id}, m`}} y={{label:`${label}, ${unit}`,range:range&&range[1]>range[0]?range:undefined}} series={[{id:'profile',label,points}]}/>
    </section>
    <section className={styles.executionSelection} aria-label={`${words.flow} through each side`}><h2>{words.flow} through each side{now}</h2><p>A positive value leaves the body.{depth&&` The values are ${depth}.`}</p>
      <table className={ui.table}><thead><tr><th>Side</th><th>Condition</th><th className={ui.number}>{words.flow} that leaves, {row.totalUnit}</th><th className={ui.number}>Estimated error, {row.totalUnit}</th></tr></thead><tbody>{evidence.sides.map(side=><tr key={side.id}><td>{side.id}</td><td>{words.kind[side.conditions[number].kind]}</td><td className={ui.number}>{num(of(`total:${row.id}:${side.id}`) as number)}</td><td className={ui.number}>{side.conditions[number].meshDependent||early(side,moment)?'not reliable, see the note':num(estimate.sides[side.id])}</td></tr>)}<tr><td>{words.produced}</td><td/><td className={ui.number}>{num(of('production:'+row.id) as number)}</td><td/></tr>{time&&<tr><td>Stored by the body</td><td/><td className={ui.number}>{num(of('storing:'+row.id) as number)}</td><td/></tr>}</tbody></table>
    </section>
    {time&&<section className={styles.executionSelection} aria-label="History"><h2>History</h2><div className={ui.choices}><button onClick={downloadHistory}>Download the history as CSV</button></div>
      <h3>{words.field} at {axes.map((_,n)=>where(n)).join(', ')}</h3><p>The place is the one chosen in the map and the profile.</p>
      <LineChart label={`${words.field} at the chosen place`} x={clock} y={{label:`${words.field}, ${row.unit}`}} series={[{id:'point',label:words.field,points:instants.map((t,n)=>[t,at((every('field:'+row.id) as Nested[])[n],cell)] as [number,number])}]}/>
      <h3>{words.flow} that leaves through each side</h3>{evidence.sides.some(side=>side.conditions[number].unresolved?.length)&&<p>The lines leave out the instants marked in the note above.</p>}
      <LineChart label={`${words.flow} that leaves through each side`} x={clock} y={{label:`${words.flow}, ${row.totalUnit}`}} series={evidence.sides.map((side,k)=>({id:side.id,label:side.id,color:SIDES[k],points:line(`total:${row.id}:${side.id}`).map((p,n)=>early(side,n)?null:p)}))}/>
      <h3>Amount stored in the body since the start</h3>
      <LineChart label="Amount stored since the start" x={clock} y={{label:`Stored, ${row.amountUnit}`}} series={[{id:'stored',label:'Stored',points:line('stored:'+row.id)}]}/>
      <table className={ui.table}><thead><tr><th>From the start to {time.axis} = {num(instants[moment])} s</th><th className={ui.number}>Amount, {row.amountUnit}</th><th className={ui.number}>Estimated error, {row.amountUnit}</th></tr></thead><tbody>{evidence.sides.map(side=><tr key={side.id}><td>Out through {side.id}</td><td className={ui.number}>{num(of(`left:${row.id}:${side.id}`) as number)}</td><td className={ui.number}>{side.conditions[number].meshDependent||early(side,moment)?'not reliable, see the note':num(history!.left[side.id][moment])}</td></tr>)}<tr><td>{words.produced}</td><td className={ui.number}>{num(of('made:'+row.id) as number)}</td><td/></tr><tr><td>Stored in the body</td><td className={ui.number}>{num(of('stored:'+row.id) as number)}</td><td/></tr></tbody></table>
    </section>}
    <section className={styles.executionSelection} aria-label="Error estimate"><h2>How good the {time?'mesh and the steps are':'mesh is'}</h2>{time&&<p>The calculation took {time.steps.toLocaleString('en')} steps, from {num(time.smallest)} to {num(time.largest)} s{time.rejected>0&&`, and repeated ${time.rejected} with a smaller size`}.</p>}<p>The problem was solved again with every cell cut in three in each direction ({evidence.checkCells.toLocaleString('en')} cells{time&&` and ${time.checkSteps.toLocaleString('en')} steps`}), and the difference {evidence.errorEstimate.method==='cells_cut_in_three'?'at the centre of each cell':'of the mean of each cell'} is multiplied by {evidence.errorEstimate.factor}. The largest estimated error of the {words.field.toLowerCase()}{now} is {num(estimate.maximum)} {row.unit}, at {estimate.location.map((x,k)=>`${axes[k].id} = ${num(x)} m`).join(', ')}; the typical one is {num(estimate.rootMeanSquare)} {row.unit}. It estimates the error of the {time?'mesh and the steps':'mesh'}, not that of the data or the assumptions{evidence.errorEstimate.method==='cells_cut_in_three'?'':', nor how far the value at a point of a cell is from its mean'}.</p>{evidence.linearSystems&&<p>{solved(evidence.linearSystems)}</p>}</section>
  </>;
}
