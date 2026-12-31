'use client';
import {useState} from 'react';
import FieldMap from '../../modules/field-map';
import LineChart from '../../modules/line-chart';
import type {ConjuntoResultados} from '../../motores/resultados/contrato';
import {spatialWords} from './spatialWords';
import styles from './workspace.module.css';
import ui from './spatialWorkspace.module.css';

type Nested=number|null|Nested[];
const num=(v:number)=>v===0?'0':Math.abs(v)>=1e6||Math.abs(v)<1e-3?v.toExponential(3):Number(v.toPrecision(6)).toLocaleString('en',{maximumFractionDigits:8});
const at=(values:Nested,cell:number[])=>cell.reduce<Nested>((row,k)=>(row as Nested[])[k],values) as number;
const flat=(values:Nested):number[]=>Array.isArray(values)?values.flatMap(flat):[values as number];
/** The published fields of a spatial result: a map, one profile, the flow through each side and the error estimate. Nothing is computed here. */
export default function SpatialResults({result}:{result:ConjuntoResultados}){
  const evidence=result.procedencia.spatial!,{axes}=evidence,series=new Map(result.series.map(row=>[row.id,row])),of=(id:string)=>series.get(id)!.valores as Nested;
  const [chosen,setChosen]=useState(evidence.fields[0].id),[quantity,setQuantity]=useState(''),[along,setAlong]=useState(0),[layer,setLayer]=useState(2),[cell,setCell]=useState(()=>axes.map(axis=>Math.floor(axis.cells/2)));
  const row=evidence.fields.find(f=>f.id===chosen)!,number=evidence.fields.indexOf(row),words=spatialWords(row,evidence.fields),estimate=evidence.errorEstimate.fields[row.id];
  const options=[{id:'',label:words.field,unit:row.unit,values:of('field:'+row.id)},...axes.map(axis=>({id:axis.id,label:`${words.flux} along ${axis.id}`,unit:row.fluxUnit,values:of(`flux:${row.id}:${axis.id}`)}))];
  const shown=options.find(o=>o.id===quantity)!,{label,unit}=shown,centres=result.ejes.map(axis=>axis.valores),axis=axes[along],flat3=axes.length===3;
  const moved=(n:number,k:number)=>cell.map((v,i)=>i===n?k:v),where=(n:number)=>`${axes[n].id} = ${num(centres[n][cell[n]])} m`,others=axes.map((_,n)=>n).filter(n=>n!==along);
  const inner=centres[along].map((c,k):[number,number]=>[c,at(shown.values,moved(along,k))]);
  const end=(which:'lower'|'upper')=>at(of(`side_value:${row.id}:${evidence.sides.find(s=>s.axis===axis.id&&s.end===which)!.id}`),others.map(n=>cell[n]));
  // The published values on the two sides close the profile; a flux has no such value.
  const points=quantity?inner:[[axis.edges[0],end('lower')] as [number,number],...inner,[axis.edges.at(-1)!,end('upper')] as [number,number]];
  const [low,high]=flat(shown.values).reduce(([a,b],v)=>[Math.min(a,v),Math.max(b,v)],[Infinity,-Infinity]);
  // The map shows two coordinates; a third one is held at the chosen cell.
  const [h,v]=flat3?[0,1,2].filter(n=>n!==layer):[0,1],plane=axes.length>1?centres[h].map((_,i)=>centres[v].map((_,j)=>at(shown.values,cell.map((k,n)=>n===h?i:n===v?j:k)))):undefined;
  const depth=['for one square metre of wall','for one metre of depth',''][axes.length-1],lower=label.toLowerCase();
  const slider=(n:number)=><label key={n}>{axes[n].id} <input type="range" aria-label={`Position along ${axes[n].id}`} min={0} max={axes[n].cells-1} value={cell[n]} onChange={e=>setCell(moved(n,Number(e.target.value)))}/></label>;
  // The core writes the identity of a field; one that the deduction composed says nothing to a reader.
  const readable=(message:string)=>evidence.fields.reduce((text,f)=>{const name=spatialWords(f,evidence.fields).field;return f.id.includes('__')?text.replaceAll(f.id,name[0].toLowerCase()+name.slice(1)):text;},message);
  function download(){
    const columns=evidence.fields.flatMap(f=>['field:'+f.id,...axes.map(a=>`flux:${f.id}:${a.id}`)]).map(id=>series.get(id)!);
    const cells=axes.reduce<number[][]>((all,a)=>all.flatMap(c=>Array.from({length:a.cells},(_,k)=>[...c,k])),[[]]);
    const text=[[...axes.map(a=>`${a.id} [m]`),...columns.map(c=>`${c.nombre} [${c.unidadSI}]`)],...cells.map(c=>[...c.map((k,n)=>centres[n][k]),...columns.map(s=>at(s.valores as Nested,c))])].map(line=>line.join(',')).join('\n');
    const url=URL.createObjectURL(new Blob([text],{type:'text/csv;charset=utf-8'})),a=document.createElement('a');a.href=url;a.download='spatial-field.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  return <>
    {evidence.fields.length>1&&<div className={ui.choices} role="group" aria-label="Field of the model">{evidence.fields.map(f=><button key={f.id} aria-pressed={f.id===chosen} onClick={()=>setChosen(f.id)}>{spatialWords(f,evidence.fields).field}</button>)}</div>}
    <dl className={ui.facts}><div><dt>Lowest {lower}</dt><dd>{num(low)} {unit}</dd></div><div><dt>Highest {lower}</dt><dd>{num(high)} {unit}</dd></div><div><dt>Largest estimated error of the {words.field.toLowerCase()}</dt><dd>{num(estimate.maximum)} {row.unit}</dd></div><div><dt>Cells</dt><dd>{evidence.cells.toLocaleString('en')}</dd></div></dl>
    {evidence.notices.filter(n=>n.field===row.id).map(n=><p key={n.code+n.sides.join()} role="note" className={ui.notice}>{readable(n.message)}</p>)}
    <section className={styles.executionSelection} aria-label="Field"><h2>{label} in the body{flat3&&` at ${where(layer)}`}</h2>
      <div className={ui.choices} role="group" aria-label="Quantity shown">{options.map(o=><button key={o.id} aria-pressed={o.id===quantity} onClick={()=>setQuantity(o.id)}>{o.label}</button>)}<button onClick={download}>Download CSV</button></div>
      {flat3&&<div className={ui.choices} role="group" aria-label="Cut of the body">{axes.map((a,n)=><button key={a.id} aria-pressed={layer===n} onClick={()=>setLayer(n)}>Cut across {a.id}</button>)}{slider(layer)}</div>}
      {plane&&<><FieldMap label={label} unit={unit} x={{label:`${axes[h].id}, m`,edges:axes[h].edges}} y={{label:`${axes[v].id}, m`,edges:axes[v].edges}} values={plane} scale={quantity?'diverging':'sequential'} cut={along===h?{along:'x',at:centres[v][cell[v]]}:along===v?{along:'y',at:centres[h][cell[h]]}:undefined} onPick={({i,j})=>setCell(cell.map((k,n)=>n===h?i:n===v?j:k))}/><p>Each cell has one colour. The dark lines join equal values. Click the map to move the profile{along===h||along===v?', whose place is the dashed line':''}.</p></>}
    </section>
    <section className={styles.executionSelection} aria-label="Profile"><h2>Profile along {axis.id}{others.length>0&&` at ${others.map(where).join(', ')}`}</h2>
      {others.length>0&&<div className={ui.choices} role="group" aria-label="Direction of the profile">{axes.map((a,n)=><button key={a.id} aria-pressed={along===n} onClick={()=>setAlong(n)}>Along {a.id}</button>)}{others.map(slider)}</div>}
      <LineChart label={`${label} along ${axis.id}`} x={{label:`${axis.id}, m`}} y={{label:`${label}, ${unit}`}} series={[{id:'profile',label,points}]}/>
    </section>
    <section className={styles.executionSelection} aria-label={`${words.flow} through each side`}><h2>{words.flow} through each side</h2><p>A positive value leaves the body.{depth&&` The values are ${depth}.`}</p>
      <table className={ui.table}><thead><tr><th>Side</th><th>Condition</th><th className={ui.number}>{words.flow} that leaves, {row.totalUnit}</th><th className={ui.number}>Estimated error, {row.totalUnit}</th></tr></thead><tbody>{evidence.sides.map(side=><tr key={side.id}><td>{side.id}</td><td>{words.kind[side.conditions[number].kind]}</td><td className={ui.number}>{num(of(`total:${row.id}:${side.id}`) as number)}</td><td className={ui.number}>{side.conditions[number].meshDependent?'not reliable, see the note':num(estimate.sides[side.id])}</td></tr>)}<tr><td>{words.produced}</td><td/><td className={ui.number}>{num(of('production:'+row.id) as number)}</td><td/></tr></tbody></table>
    </section>
    <section className={styles.executionSelection} aria-label="Error estimate"><h2>How good the mesh is</h2><p>The problem was solved again with every cell cut in three in each direction ({evidence.checkCells.toLocaleString('en')} cells), and the difference is multiplied by {evidence.errorEstimate.factor}. The largest estimated error of the {words.field.toLowerCase()} is {num(estimate.maximum)} {row.unit}, at {estimate.location.map((x,k)=>`${axes[k].id} = ${num(x)} m`).join(', ')}; the typical one is {num(estimate.rootMeanSquare)} {row.unit}. It estimates the error of the mesh, not that of the data or the assumptions.</p></section>
  </>;
}
