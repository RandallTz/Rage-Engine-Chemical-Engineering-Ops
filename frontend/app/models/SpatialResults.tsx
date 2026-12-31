'use client';
import {useState} from 'react';
import FieldMap from '../../modules/field-map';
import LineChart from '../../modules/line-chart';
import type {ConjuntoResultados} from '../../motores/resultados/contrato';
import {SIDE_KIND} from './SpatialWorkspace';
import styles from './workspace.module.css';
import ui from './spatialWorkspace.module.css';

type Row=number|(number|null)[]|(number|null)[][]|null;
const num=(v:number)=>v===0?'0':Math.abs(v)>=1e6||Math.abs(v)<1e-3?v.toExponential(3):Number(v.toPrecision(6)).toLocaleString('en',{maximumFractionDigits:8});
/** The published field of a spatial result: its map, one profile, the heat of each side and the error estimate. Nothing is computed here. */
export default function SpatialResults({result}:{result:ConjuntoResultados}){
  const evidence=result.procedencia.spatial!,[x,y]=evidence.axes,series=new Map(result.series.map(row=>[row.id,row])),of=(id:string)=>series.get(id)!.valores as Row;
  const fields=['temperature',...evidence.axes.map(axis=>'heat_flux_'+axis.id)].map(id=>series.get(id)!);
  const [shown,setShown]=useState('temperature'),[along,setAlong]=useState<'x'|'y'>('x'),[cell,setCell]=useState(()=>evidence.axes.map(axis=>Math.floor(axis.cells/2)));
  const field=fields.find(row=>row.id===shown)!,centres=result.ejes.map(axis=>axis.valores),n=y&&along==='y'?1:0,axis=evidence.axes[n],other=y?1-n:undefined;
  const value=(k:number)=>!y?(field.valores as number[])[k]:n===0?(field.valores as number[][])[k][cell[1]]:(field.valores as number[][])[cell[0]][k];
  const end=(which:'lower'|'upper')=>{const side=evidence.sides.find(s=>s.axis===axis.id&&s.end===which)!,row=of('side_temperature:'+side.id);return typeof row==='number'?row:(row as number[])[cell[other!]];};
  const inner=centres[n].map((c,k):[number,number]=>[c,value(k)]);
  // The published temperatures of the two sides close the profile; a heat flux has no such value.
  const points=shown==='temperature'?[[axis.edges[0],end('lower')] as [number,number],...inner,[axis.edges.at(-1)!,end('upper')] as [number,number]]:inner;
  const all=(field.valores as Row[]).flat(2) as number[],[low,high]=all.reduce(([a,b],v)=>[Math.min(a,v),Math.max(b,v)],[Infinity,-Infinity]);
  const estimate=evidence.errorEstimate,name=field.nombre,unit=field.unidadSI,generation=of('generation') as number;
  function download(){
    const rows=y?centres[0].flatMap((a,i)=>centres[1].map((b,j)=>[a,b,...fields.map(f=>(f.valores as number[][])[i][j])])):centres[0].map((a,i)=>[a,...fields.map(f=>(f.valores as number[])[i])]);
    const text=[[...evidence.axes.map(a=>`${a.id} [m]`),...fields.map(f=>`${f.nombre} [${f.unidadSI}]`)],...rows].map(row=>row.join(',')).join('\n');
    const url=URL.createObjectURL(new Blob([text],{type:'text/csv;charset=utf-8'})),a=document.createElement('a');a.href=url;a.download='temperature-field.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  return <>
    <dl className={ui.facts}><div><dt>Lowest {name.toLowerCase()}</dt><dd>{num(low)} {unit}</dd></div><div><dt>Highest {name.toLowerCase()}</dt><dd>{num(high)} {unit}</dd></div><div><dt>Largest estimated error of the temperature</dt><dd>{num(estimate.maximum)} K</dd></div><div><dt>Cells</dt><dd>{evidence.cells.toLocaleString('en')}</dd></div></dl>
    {evidence.notices.map(row=><p key={row.code+row.sides.join()} role="note" className={ui.notice}>{row.message}</p>)}
    <section className={styles.executionSelection} aria-label="Field"><h2>{name} in the body</h2>
      <div className={ui.choices} role="group" aria-label="Quantity shown">{fields.map(row=><button key={row.id} aria-pressed={row.id===shown} onClick={()=>setShown(row.id)}>{row.nombre}</button>)}<button onClick={download}>Download CSV</button></div>
      {y&&<><FieldMap label={name} unit={unit} x={{label:`${x.id}, m`,edges:x.edges}} y={{label:`${y.id}, m`,edges:y.edges}} values={field.valores as number[][]} scale={shown==='temperature'?'sequential':'diverging'} cut={{along,at:centres[1-n][cell[1-n]]}} onPick={({i,j})=>setCell([i,j])}/><p>Each cell has one colour. The dark lines join equal values. Click the map to move the dashed line of the profile.</p></>}
    </section>
    <section className={styles.executionSelection} aria-label="Profile"><h2>Profile along {axis.id}{other!==undefined&&` at ${evidence.axes[other].id} = ${num(centres[other][cell[other]])} m`}</h2>
      {y&&<div className={ui.choices} role="group" aria-label="Direction of the profile">{(['x','y'] as const).map((id,k)=><button key={id} aria-pressed={along===id} onClick={()=>setAlong(id)}>Along {evidence.axes[k].id}</button>)}<label>{evidence.axes[other!].id} <input type="range" aria-label={`Position along ${evidence.axes[other!].id}`} min={0} max={evidence.axes[other!].cells-1} value={cell[other!]} onChange={e=>setCell(cell.map((v,k)=>k===other?Number(e.target.value):v))}/></label></div>}
      <LineChart label={`${name} along ${axis.id}`} x={{label:`${axis.id}, m`}} y={{label:`${name}, ${unit}`}} series={[{id:'profile',label:name,points}]}/>
    </section>
    <section className={styles.executionSelection} aria-label="Heat through each side"><h2>Heat through each side</h2><p>Positive heat leaves the body.{y?' The values are for one metre of depth.':' The values are for one square metre of wall.'}</p>
      <table className={ui.table}><thead><tr><th>Side</th><th>Condition</th><th className={ui.number}>Heat that leaves, {evidence.heatUnit}</th><th className={ui.number}>Estimated error, {evidence.heatUnit}</th></tr></thead><tbody>{evidence.sides.map(side=><tr key={side.id}><td>{side.id}</td><td>{SIDE_KIND[side.kind]}</td><td className={ui.number}>{num(of('heat:'+side.id) as number)}</td><td className={ui.number}>{side.meshDependent?'not reliable, see the note':num(estimate.sides[side.id])}</td></tr>)}<tr><td>Generated inside</td><td/><td className={ui.number}>{num(generation)}</td><td/></tr></tbody></table>
    </section>
    <section className={styles.executionSelection} aria-label="Error estimate"><h2>How good the mesh is</h2><p>The problem was solved again with every cell cut in three in each direction ({evidence.checkCells.toLocaleString('en')} cells), and the difference is multiplied by {estimate.factor}. The largest estimated error of the temperature is {num(estimate.maximum)} K, at {estimate.location.map((v,k)=>`${evidence.axes[k].id} = ${num(v)} m`).join(', ')}; the typical one is {num(estimate.rootMeanSquare)} K. It estimates the error of the mesh, not that of the data or the assumptions.</p></section>
  </>;
}
