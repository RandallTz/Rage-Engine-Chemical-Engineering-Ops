'use client';
import {useEffect,useRef,useState} from 'react';
import type {ContextoMuestraEquilibrio} from './contextoMuestraEquilibrio';
import {VigenciaConsultaDiagrama} from './datosDiagramaEquilibrio';
import {lvCapabilities,lvCsv,lvPlot,lvUnit,prepareLvRequest,traceLvBranches} from './lvBranches';
import type {LvCapabilities,LvMark,LvOperation,LvRequest,LvResponse,LvResult} from './lvBranches';
import LvBranchChart from './LvBranchChart';
import {sampleFeed} from './multicomponentDiagrams';
import {formatearNumeroMotor as num} from './formatearNumeroMotor';
import styles from './equilibrioMotor.module.css';

type Panel={request?:LvRequest;response?:LvResponse;loading?:boolean;error?:string};
function download(name:string,content:string,type:string){const url=URL.createObjectURL(new Blob([content],{type})),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
const OPERATION:Record<LvOperation,string>={isobaric:'T–xy branch at fixed pressure',isothermal:'P–xy branch at fixed temperature',envelope:'Bubble and dew envelope in T and P'};
const KIND:Record<LvMark['kind'],string>={pure_end:'Pure component',start:'Trace start',interruption:'Interrupted',domain_limit:'Package limit',azeotrope:'Azeotrope',turning_point:'Turning point',stability_boundary:'Stability limit'};
const located=(m:LvMark)=>'turningPoint' in m?{located:'Located',bracketed:'Not located: between two points',below_resolution:'Below solver resolution: not an extremum'}[m.turningPoint.status]:m.kind==='stability_boundary'?'Between two points':'Located';

function Marks({r,names}:{r:LvResult;names:Record<string,string>}){
  const u=r.units.display,ids=r.condition.components.map(c=>String(c.id));
  // Sign changes of a flat branch are summarized once; every one of them stays in the JSON and CSV.
  const rows=r.marks.filter(m=>!('turningPoint' in m&&m.turningPoint.status==='below_resolution'));
  return <div style={{overflowX:'auto'}}><table className="lv-marks" style={{width:'100%',fontSize:12,borderCollapse:'collapse'}}>
    <thead><tr style={{textAlign:'left'}}><th>Mark</th><th>Position</th><th>T / {lvUnit(u.T)}</th><th>P / {lvUnit(u.P)}</th>{ids.map(id=><th key={id}>x, y · {names[id]}</th>)}</tr></thead>
    <tbody>{rows.flatMap(m=>m.pointIds.map((pid,k)=>{const b=r.branches.find(x=>x.id===m.branchId)!,p=b.points.find(x=>x.id===pid)!;return <tr key={`${m.id}/${k}`} title={m.description} style={{borderTop:'1px solid #d8ddcf'}}>
      <td>{k===0?`${KIND[m.kind]}${m.kind==='pure_end'?` · ${names[String(m.componentId)]}`:''}${r.operation==='envelope'?` (${b.kind})`:''}`:'… and'}</td><td>{located(m)}{p.certificate.state==='certified'?'':` · ${p.certificate.state}`}</td><td>{num(p.display.T)}</td><td>{num(p.display.P)}</td>{ids.map(id=><td key={id}>{num(p.liquid[id],5)}, {num(p.vapor[id],5)}</td>)}</tr>;}))}</tbody>
  </table></div>;
}

/** Results view of the liquid-vapour branches by arc length for the selected sample and its own package. */
export default function LvBranchView({muestra}:{muestra:ContextoMuestraEquilibrio}){
  const binary=muestra.componentes.length===2,ids=muestra.componentes.map(c=>String(c.id)),feed=sampleFeed(muestra);
  const [cap,setCap]=useState<LvCapabilities>(),[capError,setCapError]=useState(''),[attempt,setAttempt]=useState(0),[panel,setPanel]=useState<Panel>({});
  const [chosen,setOp]=useState<LvOperation>('isobaric'),op:LvOperation=binary?chosen:'envelope';
  const [units,setUnits]=useState({T:'degC',P:'bar'}),[axis,setAxis]=useState<number>();
  // Condition and composition start as the sample's published values; an empty field means exactly that value.
  const [P,setP]=useState({valor:'',unidad:'bar'}),[T,setT]=useState({valor:'',unidad:'degC'}),[start,setStart]=useState({valor:'',unidad:'degC'}),[z,setZ]=useState<Record<string,string>>({});
  const control=useRef(new VigenciaConsultaDiagrama());
  useEffect(()=>{const abort=new AbortController();lvCapabilities(abort.signal).then(setCap).catch(e=>{if(!abort.signal.aborted)setCapError((e as Error).message);});return()=>abort.abort();},[attempt]);
  useEffect(()=>{const c=control.current;return()=>c.cancelar();},[]);
  const supported=!!cap?.packages.some(p=>p.model.id===muestra.modelo.id&&p.model.version===muestra.modelo.version);
  const names=Object.fromEntries(muestra.componentes.map(c=>[String(c.id),c.nombre]));
  const axisId=muestra.componentes.some(c=>c.id===axis)?axis!:muestra.componentes[0]?.id;
  const change=<V,>(f:(v:V)=>void)=>(v:V)=>{control.current.cancelar();setPanel({});f(v);};
  const read=(v:{valor:string;unidad:string},what:string)=>{if(!Number.isFinite(Number(v.valor)))throw new Error(`Enter a numerical ${what}.`);return {valor:Number(v.valor),unidad:v.unidad};};
  async function run(){
    const c=control.current.iniciar();setPanel(p=>({...p,loading:true,error:undefined}));
    try{
      const composition=Object.fromEntries(ids.map(id=>[id,z[id]?.trim()?Number(z[id]):feed[id]]));
      if(Object.values(composition).some(v=>!Number.isFinite(v)))throw new Error('Enter one numerical mole fraction for every component.');
      const request=prepareLvRequest(muestra,op==='isobaric'?{operation:op,P:P.valor.trim()?read(P,'pressure'):{valor:muestra.P,unidad:'Pa'}}
        :op==='isothermal'?{operation:op,T:T.valor.trim()?read(T,'temperature'):{valor:muestra.T,unidad:'K'}}
        :{operation:op,composition,...(start.valor.trim()?{startTemperature:read(start,'start temperature')}:{})},units,crypto.randomUUID());
      const response=await traceLvBranches(request,c.signal,1000*((cap?.budget.seconds??60)+25));
      if(c.vigente())setPanel({request,response});
    }catch(e){if(c.vigente())setPanel(p=>({...p,loading:false,error:(e as Error).name==='TimeoutError'?'The branch service timed out.':(e as Error).message}));}
  }
  if(muestra.componentes.length<2)return null;
  const r=panel.response,out=r&&'branches' in r?r:undefined,plot=out?.branches.length?lvPlot(out,axisId,names):undefined;
  const quantity=(label:string,v:{valor:string;unidad:string},set:(v:{valor:string;unidad:string})=>void,list:string[],hint:string)=><label>{label}<div className={styles.quantity}><input aria-label={label} inputMode="decimal" placeholder={hint} value={v.valor} onChange={e=>change(set)({...v,valor:e.target.value})}/><select aria-label={`${label} unit`} value={v.unidad} onChange={e=>change(set)({...v,unidad:e.target.value})}>{list.map(u=><option key={u} value={u}>{lvUnit(u)}</option>)}</select></div></label>;
  return <section aria-label="Liquid-vapour branches by arc length" className={styles.workspace}>
    <details className={styles.options} open><summary>Liquid–vapour branches past turning points{binary?' and azeotropes':''}</summary>
      <p className={styles.notice}>Curves followed by arc length with the package of the selected sample, {muestra.modelo.id}. Stretches that are not an equilibrium are drawn dashed, and a turning point that was not located is shown as an interval.</p>
      {capError&&<div role="status" className={styles.notice}>{capError} <button onClick={()=>{setCapError('');setAttempt(x=>x+1);}}>Check service</button></div>}
      {!cap&&!capError&&<p role="status">Loading branch capabilities…</p>}
      {cap&&!supported&&<p className={styles.notice}>Package {muestra.modelo.id} does not publish liquid–vapour branches. It will not be replaced by another model.</p>}
      {cap&&supported&&<>
        <div className={styles.settings}>
          {binary&&<label>Curve<select aria-label="Branch type" value={op} onChange={e=>change(setOp)(e.target.value as LvOperation)}>{cap.operations.map(o=><option key={o.id} value={o.id}>{OPERATION[o.id]}</option>)}</select></label>}
          {op==='isobaric'&&quantity('Branch pressure',P,setP,cap.displayUnits.P,'Sample pressure')}
          {op==='isothermal'&&quantity('Branch temperature',T,setT,cap.displayUnits.T,'Sample temperature')}
          {op==='envelope'&&quantity('Start temperature',start,setStart,cap.displayUnits.T,'Lower package limit')}
          <label>Chart temperature unit<select aria-label="Branch chart temperature unit" value={units.T} onChange={e=>change(setUnits)({...units,T:e.target.value})}>{cap.displayUnits.T.map(u=><option key={u} value={u}>{lvUnit(u)}</option>)}</select></label>
          <label>Chart pressure unit<select aria-label="Branch chart pressure unit" value={units.P} onChange={e=>change(setUnits)({...units,P:e.target.value})}>{cap.displayUnits.P.map(u=><option key={u} value={u}>{u} abs.</option>)}</select></label>
          {op!=='envelope'&&<label>Axis component<select aria-label="Branch axis component" value={axisId} onChange={e=>setAxis(Number(e.target.value))}>{muestra.componentes.map(c=><option key={c.id} value={c.id}>{c.nombre}</option>)}</select></label>}
          {op==='envelope'&&muestra.componentes.map(c=><label key={c.id}>{c.nombre} mole fraction<input aria-label={`Envelope mole fraction of ${c.nombre}`} inputMode="decimal" placeholder={`Sample: ${num(feed[String(c.id)],5)}`} value={z[String(c.id)]??''} onChange={e=>change(setZ)({...z,[String(c.id)]:e.target.value})}/></label>)}
        </div>
        <button className={styles.primary} disabled={panel.loading} onClick={()=>void run()}>Trace branches</button>
        {panel.loading&&<p role="status" className={styles.loading}>Following and certifying each point…</p>}
        {panel.error&&<p role="alert" className={styles.notice}>{panel.error}</p>}
        {r&&!out&&<p role="alert" className={styles.notice}>{r.status} · {r.diagnostics.map(d=>`${d.code} (${d.path}): ${d.message}`).join(' ')}</p>}
        {out&&<article className={styles.panel} aria-label="Liquid-vapour branch result" style={{marginTop:18}}>
          <header><div><h2>{OPERATION[out.operation]}</h2><small>{out.condition.fixed?`${num(out.condition.fixed.display)} ${lvUnit(out.units.display[out.condition.fixed.variable])}${out.condition.fixed.variable==='P'?' abs.':''}`:ids.map(id=>`${names[id]} ${num(out.condition.composition![id],5)}`).join(' · ')}</small></div></header>
          {plot&&<LvBranchChart plot={plot}/>}
          {!!plot?.flat&&<p role="status" className={styles.notice}>{plot.flat} sign changes of the slope are smaller than the solver resolves. The branch is flat there; they are not extrema and are not drawn.</p>}
          {out.failures.map((f,k)=><p key={k} role="status" className={styles.notice}>{f.branch}: {f.cause.replaceAll('_',' ')} · {f.message}</p>)}
          <small className={styles.caption}>{out.status.replaceAll('_',' ')} · {out.branches.length} {out.branches.length===1?'branch':'branches'} · {out.branches.reduce((s,b)=>s+b.points.length,0)} points · {num(out.budget.seconds,3)} s of {num(out.budget.limitSeconds)} s</small>
          {plot&&<Marks r={out} names={names}/>}
          <details className={styles.options}><summary>Verification and method</summary>{out.branches.map(b=><p key={b.id}>{b.kind}: {b.segments.map(g=>`${g.pointIds.length} ${g.state}`).join(' → ')} · {b.end.message}</p>)}<p>{out.method}</p><pre>{JSON.stringify({identity:out.identity,budget:out.budget,diagnostics:out.diagnostics},null,2)}</pre></details>
          <button className={styles.download} onClick={()=>download('lv-branches.json',JSON.stringify({request:panel.request,response:out},null,2),'application/json')}>Download points and certificates JSON</button>
          {plot&&<button className={styles.download} onClick={()=>download('lv-branches.csv',lvCsv(out),'text/csv;charset=utf-8')}>Download points as CSV</button>}
        </article>}
      </>}
    </details>
  </section>;
}
