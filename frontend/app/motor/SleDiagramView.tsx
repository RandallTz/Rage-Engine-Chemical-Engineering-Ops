'use client';
import {useEffect,useRef,useState} from 'react';
import type {ContextoMuestraEquilibrio} from './contextoMuestraEquilibrio';
import {VigenciaConsultaDiagrama} from './datosDiagramaEquilibrio';
import {SLE_PRESSURE_UNITS,SLE_TEMPERATURE_UNITS,SLE_UNIT_LABEL,isDiagram,prepareSleRequest,sleCapabilities,sleCsv,slePlot,traceSle} from './sleDiagrams';
import type {SleCapabilities,SleDiagram,SleMark,SleModelId,SlePlot,SleRejection,SleRequest,SleResponse,SleTemperatureUnit} from './sleDiagrams';
import {formatearNumeroMotor as num} from './formatearNumeroMotor';
import styles from './equilibrioMotor.module.css';
import own from './sleDiagram.module.css';

/** The two liquids' house colors of the ternary chart; shape and direct labels repeat the identity. */
const COLORS=['#3d6580','#9b7048'],INK='#293222',MUTED='#626b59',GRID='#dfe3d7',EUTECTIC='#524373',SURFACE='#fafbf6';
export const SLE_CHART={H:380,M:{l:58,r:16,t:16,b:46}};
const {H,M}=SLE_CHART;
/** Axis range and round tick values; the only arithmetic on published values is their position on the axis. */
export function sleScale(plot:SlePlot,W:number){
  const ys=[...plot.series.flatMap(s=>s.marks.map(m=>m.y)),...plot.melting.map(m=>m.y),...plot.limits.map(l=>l.y)];
  const lo=Math.min(...ys),hi=Math.max(...ys),pad=(hi-lo||1)*0.06,y0=lo-pad,y1=hi+pad;
  const raw=(y1-y0)/6,base=10**Math.floor(Math.log10(raw)),step=base*([1,2,5,10].find(k=>k*base>=raw)??10);
  const ticks:number[]=[];for(let k=Math.ceil(y0/step);k*step<=y1;k++)ticks.push(k*step);
  return {X:(v:number)=>M.l+v*(W-M.l-M.r),Y:(v:number)=>H-M.b-(v-y0)/(y1-y0)*(H-M.t-M.b),ticks};
}
/** Plain SVG at its real pixel width, so text keeps its size on a narrow screen. It is one image for assistive
 * technology: the hover targets are for the pointer only, and the table of points gives the same values as text. */
export function SleChart({plot,width=560,onSelect}:{plot:SlePlot;width?:number;onSelect?:(m:{x:number;y:number;series:string;mark:SleMark}|undefined)=>void}){
  const W=Math.max(260,width),{X,Y,ticks}=sleScale(plot,W),halo={stroke:SURFACE,strokeWidth:4,paintOrder:'stroke' as const};
  return <svg role="img" aria-label={`Solid-liquid diagram: ${plot.yLabel} against ${plot.xLabel}`} data-chart="solid-liquid" width={W} height={H} viewBox={`0 0 ${W} ${H}`} style={{display:'block'}}>
    <rect width={W} height={H} fill={SURFACE}/>
    {ticks.map(t=><g key={t}><line x1={M.l} x2={W-M.r} y1={Y(t)} y2={Y(t)} stroke={GRID}/><text x={M.l-7} y={Y(t)+4} fontSize={11} textAnchor="end" fill={MUTED}>{num(t)}</text></g>)}
    {[0,0.25,0.5,0.75,1].map(t=><g key={t}><line x1={X(t)} x2={X(t)} y1={M.t} y2={H-M.b} stroke={GRID}/><text x={X(t)} y={H-M.b+16} fontSize={11} textAnchor="middle" fill={MUTED}>{num(t)}</text></g>)}
    <rect x={M.l} y={M.t} width={W-M.l-M.r} height={H-M.t-M.b} fill="none" stroke="#8c957f"/>
    {plot.limits.map((l,k)=><g key={l.id} data-kind="limit" data-id={l.id}><line x1={X(0)} x2={X(1)} y1={Y(l.y)} y2={Y(l.y)} stroke={MUTED} strokeWidth={1.5} strokeDasharray="6 4"/>
      <text x={k?X(0)+6:X(1)-6} y={Y(l.y)-5} fontSize={11} textAnchor={k?'start':'end'} fill={MUTED} {...halo}>{l.label} · {num(l.y,5)} {plot.unit}</text></g>)}
    {plot.eutectic&&<line data-kind="invariant" x1={X(0)} x2={X(1)} y1={Y(plot.eutectic.y)} y2={Y(plot.eutectic.y)} stroke={EUTECTIC} strokeWidth={1.5}/>}
    {plot.series.map((s,k)=><g key={s.id} data-series={s.id}>
      {s.segments.filter(g=>g.length>1).map((g,j)=><polyline key={j} fill="none" stroke={COLORS[k]} strokeWidth={2} strokeLinejoin="round" points={g.map(m=>`${X(m.x)},${Y(m.y)}`).join(' ')}/>)}
      {s.marks.map(m=>k===0?<circle key={m.index} data-mark={m.index} cx={X(m.x)} cy={Y(m.y)} r={2.6} fill={COLORS[k]}/>:<rect key={m.index} data-mark={m.index} x={X(m.x)-2.4} y={Y(m.y)-2.4} width={4.8} height={4.8} fill={COLORS[k]}/>)}
    </g>)}
    {plot.melting.map((m,k)=><circle key={m.label} data-kind="melting-point" cx={X(m.x)} cy={Y(m.y)} r={5} fill={SURFACE} stroke={COLORS[k]} strokeWidth={2.4}><title>{`${m.label}: ${num(m.y)} ${plot.unit}`}</title></circle>)}
    {plot.eutectic&&<g data-kind="eutectic"><circle cx={X(plot.eutectic.x)} cy={Y(plot.eutectic.y)} r={5} fill={EUTECTIC} stroke={SURFACE} strokeWidth={2}/>
      <text x={X(plot.eutectic.x)} y={Y(plot.eutectic.y)+18} fontSize={11} textAnchor="middle" fill={INK} {...halo}>E · {num(plot.eutectic.y,5)} {plot.unit}</text></g>}
    {plot.regions.map(r=><text key={r.id} data-kind="region" data-id={r.id} x={X(r.x)} y={Y(r.y)} dominantBaseline="central" textAnchor="middle" fontSize={13} fontWeight={600} fill={INK} {...halo}>{r.label}</text>)}
    {onSelect&&plot.series.flatMap(s=>s.marks.map(m=><circle key={`${s.id}/${m.index}`} className={own.hit} cx={X(m.x)} cy={Y(m.y)} r={12} fill="transparent"
      onPointerEnter={()=>onSelect({x:X(m.x),y:Y(m.y),series:s.label,mark:m})} onPointerLeave={()=>onSelect(undefined)}/>))}
    <text x={(M.l+W-M.r)/2} y={H-8} fontSize={12} textAnchor="middle" fill={INK}>{plot.xLabel}</text>
    <text transform={`translate(14 ${(M.t+H-M.b)/2}) rotate(-90)`} fontSize={12} textAnchor="middle" fill={INK}>{plot.yLabel}</text>
  </svg>;
}

export function SleResult({r}:{r:SleDiagram}){
  const host=useRef<HTMLDivElement>(null),[width,setWidth]=useState(560),[active,setActive]=useState<{x:number;y:number;series:string;mark:SleMark}>();
  useEffect(()=>{if(!host.current)return;const o=new ResizeObserver(([x])=>{setWidth(Math.min(760,Math.floor(x.contentRect.width)));setActive(undefined);});o.observe(host.current);return()=>o.disconnect();},[]);
  const plot=slePlot(r),names=r.identity.components.map(c=>c.name),first=String(r.identity.components[0].id),unit=plot.unit;
  const rejected=r.branches.flatMap((b,k)=>b.rejected.map(x=>({...x,name:names[k]}))),breaks=r.branches.flatMap((b,k)=>b.breaks.map(x=>({...x,name:names[k]})));
  return <>
    <div ref={host} className={own.host}><SleChart plot={plot} width={width} onSelect={setActive}/>
      {active&&<div aria-hidden="true" className={own.tooltip} style={{left:Math.max(4,Math.min(active.x+14,width-200)),top:active.y>SLE_CHART.H/2?active.y-92:active.y+14}}>
        <strong>{num(active.mark.y)} {unit}</strong><span>{names[0]} {num(active.mark.x)} mol/mol</span><span>{active.series}</span><span>Certified · point {active.mark.index+1}</span></div>}
    </div>
    <div className={`${styles.legend} ${own.legend}`}>
      {plot.series.map((s,k)=><span key={s.id}><i style={{background:COLORS[k]}}/>{s.label} ({k?'squares':'circles'})</span>)}
      <span>○ Pure melting points</span>{plot.eutectic&&<span><i style={{background:EUTECTIC}}/>Eutectic temperature, E</span>}<span>- - Lower limit of the data</span>
      <span>L liquid</span><span>S₁ solid {names[0]}</span><span>S₂ solid {names[1]}</span>
    </div>
    <p className={own.summary}>{r.eutectic?<>Eutectic at <strong>{num(r.eutectic.TDisplay)} {unit}</strong>, {names[0]} fraction <strong>{num(r.eutectic.liquid[first])}</strong> mol/mol.</>:<>No certified eutectic: {r.eutecticRejection!.message}</>}</p>
    <small className={styles.caption}>Absolute pressure {num(r.condition.P)} {r.units.P} · {r.status} · {r.branches.reduce((s,b)=>s+b.points.length,0)} certified points · {rejected.length} rejected points · {breaks.length} breaks · {r.budget.seconds} s</small>
    {r.diagnostics.map((d,k)=><p key={k} role="status" className={styles.notice}>{d.message}</p>)}
    {(rejected.length>0||breaks.length>0)&&<details className={styles.options}><summary>Gaps and their causes</summary>
      {breaks.map((x,k)=><p key={`b${k}`}>{x.name} liquidus, after point {x.after+1} · {x.cause} · {x.message}</p>)}
      {rejected.map((x,k)=><p key={`r${k}`}>{x.name} liquidus, {num(x.TDisplay)} {unit} · {x.cause} · {x.message}</p>)}</details>}
    <h3 className={own.heading}>Melting data and sources</h3>
    <div className={own.scroll}><table className={own.table}><thead><tr><th>Solid</th><th>Melting point [{unit}]</th><th>Enthalpy of fusion [{r.units.dh_m}]</th><th>Δcp [{r.units.dcp}]</th><th>ΔV [{r.units.dv}]</th><th>Valid down to [{unit}]</th></tr></thead>
      <tbody>{r.solids.map((s,k)=><tr key={s.cas}><th scope="row">{k?'S₂':'S₁'} {s.name}<br/><small>{s.polymorph}</small></th><td>{num(s.meltingPoint.TDisplay)}</td><td>{num(s.data.dh_m)}</td><td>{num(s.data.dcp)}</td><td>{num(s.data.dv)}</td><td>{num(s.lowerLimit.TDisplay)}</td></tr>)}</tbody></table></div>
    {r.solids.map(s=><ul key={s.cas} className={own.sources} aria-label={`Sources of ${s.name}`}>{Object.entries(s.sources).map(([k,v])=><li key={k}><strong>{s.name}, {k}:</strong> {v}</li>)}</ul>)}
    {r.notes.map(n=><p key={n} className={own.note}>{n}</p>)}
    <details className={styles.options}><summary>Table of points and certificates</summary><div className={own.scroll}><table className={own.table}>
      <thead><tr><th>Curve</th><th>T [{unit}]</th><th>{names[0]} [mol/mol]</th><th>Saturation residual</th><th>Liquid stability (tpd)</th><th>Latent heat [{r.units.latentHeat}]</th></tr></thead>
      <tbody>{r.branches.flatMap((b,k)=>b.points.map(p=><tr key={`${k}/${p.index}`}><td>{names[k]}</td><td>{num(p.TDisplay)}</td><td>{num(p.liquid[first])}</td><td>{num(p.certificate.tmSolid[String(b.componentId)]!,3)}</td><td>{num(p.certificate.tpdMin,3)}</td><td>{num(p.latentHeat[String(b.componentId)])}</td></tr>))}</tbody></table></div>
      {r.regions.map(x=><p key={x.id}>{plot.regions.find(y=>y.id===x.id)!.label} · {x.evidence}</p>)}
      {r.regionsOmitted.map(x=><p key={x.id}>{x.id} not labelled · {x.cause} · {x.message}</p>)}<p>{r.identity.querySignature}</p></details>
  </>;
}

/** A rejected request: every diagnostic, naming the species it concerns. */
export function SleRejected({r,request,names}:{r:SleRejection;request:SleRequest;names:Record<string,string>}){
  const species=(ids:number[])=>request.components.filter(c=>ids.includes(c.id)).map(c=>names[c.identidadQuimica.cas]??c.identidadQuimica.cas).join(', ');
  return <div role="alert">{r.diagnostics.map((d,k)=><p key={k} className={styles.notice}>{d.componentIds.length>0&&<strong>{species(d.componentIds)}: </strong>}{d.message} <small>({d.code})</small></p>)}</div>;
}

type Panel={request?:SleRequest;response?:SleResponse;loading?:boolean;error?:string};
function download(name:string,body:string,type:string){const url=URL.createObjectURL(new Blob([body],{type})),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}

/** Results view of the binary solid-liquid diagrams. The two species are chosen here: few species have melting data,
 * so the sample's own species are offered but the registered solids are the default. */
export default function SleDiagramView({muestra}:{muestra?:ContextoMuestraEquilibrio}){
  const [cap,setCap]=useState<SleCapabilities>(),[capError,setCapError]=useState(''),[attempt,setAttempt]=useState(0);
  const [pair,setPair]=useState<[string,string]>(),[model,setModel]=useState<SleModelId>('unifac-dortmund'),[unit,setUnit]=useState<SleTemperatureUnit>('K'),[P,setP]=useState({valor:'1.01325',unidad:'bar'}),[points,setPoints]=useState('25');
  const [panel,setPanel]=useState<Panel>({});
  const control=useRef(new VigenciaConsultaDiagrama());
  useEffect(()=>{const abort=new AbortController();sleCapabilities(abort.signal).then(setCap).catch(e=>{if(!abort.signal.aborted)setCapError((e as Error).message);});return()=>abort.abort();},[attempt]);
  useEffect(()=>{const c=control.current;return()=>c.cancelar();},[]);
  const solids=cap?.solids??[],sample=(muestra?.componentes??[]).flatMap(c=>c.identidadQuimica?.cas?[{cas:c.identidadQuimica.cas,name:c.nombre}]:[]);
  const options=[...solids.map(s=>({cas:s.cas,name:s.name,label:s.name})),...sample.filter(c=>!solids.some(s=>s.cas===c.cas)).map(c=>({cas:c.cas,name:c.name,label:`${c.name} (sample; no melting data)`}))];
  const chosen:[string,string]=pair??[options[0]?.cas??'',options[1]?.cas??''];
  /** Every input goes through here: a diagram or request of other inputs is never left on screen. */
  function change(f:()=>void){control.current.cancelar();f();setPanel({});}
  async function run(){
    const c=control.current.iniciar();setPanel({loading:true});
    try{
      if(!P.valor.trim()||!points.trim())throw new Error('Enter the pressure and the number of points.');
      const request=prepareSleRequest(model,chosen,{valor:Number(P.valor),unidad:P.unidad},unit,Number(points),crypto.randomUUID());
      const response=await traceSle(request,c.signal,(cap?.budgetSeconds??60)+20);
      if(c.vigente())setPanel({request,response});
    }catch(e){if(c.vigente())setPanel({error:(e as Error).name==='TimeoutError'?'The diagram service timed out.':(e as Error).message});}
  }
  const r=panel.response;
  return <section aria-label="Binary solid-liquid diagrams" className={styles.workspace}>
    <details className={styles.options} open><summary>Solid–liquid diagram (binary eutectic)</summary>
      <p className={styles.notice}>Liquidus of two pure solids with a liquid mixture. The species and the liquid model are chosen here and do not come from the run. A species without registered melting data is rejected, never estimated.</p>
      {capError&&<div role="status" className={styles.notice}>{capError} <button onClick={()=>{setCapError('');setAttempt(x=>x+1);}}>Check service</button></div>}
      {!cap&&!capError&&<p role="status">Loading solid–liquid capabilities…</p>}
      {cap&&<>
        <div className={styles.settings}>
          {([0,1] as const).map(k=><label key={k}>{k?'Second species':'First species (axis)'}<select aria-label={k?'Second species':'First species (axis)'} value={chosen[k]} onChange={e=>change(()=>setPair(k?[chosen[0],e.target.value]:[e.target.value,chosen[1]]))}>{options.map(o=><option key={o.cas} value={o.cas}>{o.label}</option>)}</select></label>)}
          <label>Liquid model<select aria-label="Liquid model" value={model} onChange={e=>change(()=>setModel(e.target.value as SleModelId))}>{cap.liquidModels.map(m=><option key={m.id} value={m.id}>{m.label}</option>)}</select></label>
          <label>Pressure (absolute)<span className={styles.quantity}><input aria-label="Pressure (absolute)" inputMode="decimal" value={P.valor} onChange={e=>change(()=>setP({...P,valor:e.target.value}))}/><select aria-label="Pressure unit" value={P.unidad} onChange={e=>change(()=>setP({...P,unidad:e.target.value}))}>{SLE_PRESSURE_UNITS.map(u=><option key={u}>{u}</option>)}</select></span></label>
          <label>Temperature unit<select aria-label="Temperature unit" value={unit} onChange={e=>change(()=>setUnit(e.target.value as SleTemperatureUnit))}>{SLE_TEMPERATURE_UNITS.map(u=><option key={u} value={u}>{SLE_UNIT_LABEL[u]}</option>)}</select></label>
          <label>Points per branch<input aria-label="Points per branch" inputMode="numeric" value={points} onChange={e=>change(()=>setPoints(e.target.value))}/></label>
          <button className={styles.primary} disabled={panel.loading} onClick={()=>void run()}>Calculate</button>
        </div>
        {panel.loading&&<p role="status" className={styles.loading}>Solving and certifying each point…</p>}
        {panel.error&&<p role="alert" className={styles.notice}>{panel.error}</p>}
        {!r&&!panel.loading&&!panel.error&&<div className={styles.empty}>Calculate to obtain both liquidus branches and the eutectic.</div>}
        {r&&panel.request&&!isDiagram(r)&&<SleRejected r={r} request={panel.request} names={Object.fromEntries(options.map(o=>[o.cas,o.name]))}/>}
        {r&&isDiagram(r)&&<><SleResult r={r}/>
          <button className={styles.download} onClick={()=>download('solid-liquid-diagram.json',JSON.stringify({request:panel.request,response:r},null,2),'application/json')}>Download diagram and certificates JSON</button>{' '}
          <button className={styles.download} onClick={()=>download('solid-liquid-diagram.csv',sleCsv(r),'text/csv;charset=utf-8')}>Download points as CSV</button></>}
      </>}
    </details>
  </section>;
}
