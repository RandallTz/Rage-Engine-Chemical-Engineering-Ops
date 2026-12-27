'use client';
import {useEffect,useRef,useState} from 'react';
import type {LvPlot,LvPlotMark,LvPlotPoint} from './lvBranches';
import {formatearNumeroMotor as num} from './formatearNumeroMotor';
import styles from './equilibrioMotor.module.css';

/** Plain SVG chart of published liquid-vapour branches. Each segment is its own line; a stretch that is not an
 * equilibrium is dashed, a failed point is a cross, and nothing joins two segments. */
export const LV_CHART={H:360,M:{l:62,r:18,t:22,b:44}};
const {H,M}=LV_CHART;
const COLOR={liquid:'#536844',vapor:'#9b7048'},INK='#293222',MUTED='#5e6955',SURFACE='#fcfbf8',GRID='#e4e6dc',ALERT='#8b4550';
/** Round tick values of an axis (geometry of the drawing, not a published quantity). */
export function axisTicks(lo:number,hi:number,want:number):number[]{
  const raw=(hi-lo)/want,power=10**Math.floor(Math.log10(raw)),step=[1,2,5,10].map(k=>k*power).find(k=>k>=raw)!;
  const out:number[]=[];for(let k=Math.ceil(lo/step-1e-9);k*step<=hi+1e-9*step;k++)out.push(Number((k*step).toPrecision(12)));
  return out;
}
export function lvScale(plot:LvPlot,width:number){
  const all=[...plot.lines.flatMap(l=>l.points),...plot.marks.flatMap(m=>m.points)];
  const range=(v:number[],margin:number)=>{const a=Math.min(...v),b=Math.max(...v);return a===b?[a-Math.max(1,Math.abs(a))*0.01,b+Math.max(1,Math.abs(b))*0.01]:[a-(b-a)*margin,b+(b-a)*margin];};
  const [x0,x1]=plot.unitInterval?[0,1]:range(all.map(p=>p.x),0.04),[y0,y1]=range(all.map(p=>p.y),0.09);
  return {x0,x1,y0,y1,X:(v:number)=>M.l+(v-x0)/(x1-x0)*(width-M.l-M.r),Y:(v:number)=>H-M.b-(v-y0)/(y1-y0)*(H-M.t-M.b)};
}
type Label={id:string;text:string;x:number;y:number;anchor:'start'|'middle'|'end'};
const overlaps=(a:number[],b:number[])=>a[0]<b[2]&&a[2]>b[0]&&a[1]<b[3]&&a[3]>b[1];
/** First free position around each mark, off the curves when there is one; a label that fits nowhere stays in the marks
 * table and the tooltip. The liquid and vapour marks of one state share a label when they are drawn at the same place. */
function placeLabels(plot:LvPlot,X:(v:number)=>number,Y:(v:number)=>number,width:number):Label[]{
  const taken:number[][]=[],out:Label[]=[],seen:{text:string;x:number;y:number}[]=[];
  const curves=plot.lines.flatMap(l=>l.points.slice(1).flatMap((q,i)=>{const p=l.points[i],a=[X(p.x),Y(p.y)],b=[X(q.x),Y(q.y)],n=Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/4)||1;return Array.from({length:n+1},(_,k)=>[a[0]+(b[0]-a[0])*k/n,a[1]+(b[1]-a[1])*k/n]);}));
  for(const m of plot.marks){
    const p=m.points[0],w=m.label.length*5.7,cx=X(p.x),cy=Y(p.y);
    if(seen.some(s=>s.text===m.label&&Math.hypot(s.x-cx,s.y-cy)<4))continue;seen.push({text:m.label,x:cx,y:cy});
    const close=plot.marks.map(o=>o.points[0]).find(o=>Math.abs(Y(o.y)-cy)>=1&&Math.hypot(X(o.x)-cx,Y(o.y)-cy)<16);
    let fallback:{label:Label;box:number[]}|undefined;
    for(const [dx,dy,anchor] of [[0,-11,'middle'],[0,20,'middle'],[-9,-10,'end'],[9,-10,'start'],[-9,19,'end'],[9,19,'start'],[-9,33,'end'],[0,34,'middle'],[9,33,'start'],[-9,-25,'end'],[0,-26,'middle'],[0,-42,'middle'],[-9,-42,'end']] as const){
      if(close&&(dy<0)!==(Y(close.y)>cy))continue; // two close marks are labelled on opposite sides
      const x=cx+dx,y=cy+dy,left=anchor==='middle'?x-w/2:anchor==='end'?x-w:x,box=[left,y-10,left+w,y+3];
      if(box[0]<M.l+2||box[2]>width-M.r-2||box[1]<2||box[3]>H-M.b-2||taken.some(t=>overlaps(box,t)))continue;
      const label:Label={id:m.id,text:m.label,x,y,anchor};
      if(curves.some(([a,b])=>a>box[0]&&a<box[2]&&b>box[1]&&b<box[3])){fallback??={label,box};continue;}
      fallback={label,box};break;
    }
    if(fallback){taken.push(fallback.box);out.push(fallback.label);}
  }
  return out;
}
function Mark({m,X,Y}:{m:LvPlotMark;X:(v:number)=>number;Y:(v:number)=>number}){
  const [p,q]=m.points,x=X(p.x),y=Y(p.y),ring={stroke:SURFACE,strokeWidth:2};
  if(m.kind==='azeotrope')return <path d={`M${x},${y-7}l7,7l-7,7l-7,-7z`} fill={INK} {...ring}/>;
  if(m.kind==='turning_point')return <path d={`M${x},${y-6}l6,10h-12z`} fill={MUTED} {...ring}/>;
  if(m.kind==='bracketed_turning_point')return <><line x1={x} y1={y} x2={X(q.x)} y2={Y(q.y)} stroke={ALERT} strokeWidth={7} strokeOpacity={0.35} strokeLinecap="round"/>{[p,q].map(v=><circle key={v.id} cx={X(v.x)} cy={Y(v.y)} r={4} fill={SURFACE} stroke={ALERT} strokeWidth={1.6}/>)}</>;
  if(m.kind==='pure_end')return <circle cx={x} cy={y} r={4.5} fill={INK} {...ring}/>;
  if(m.kind==='stability_boundary')return <circle cx={x} cy={y} r={4.5} fill={SURFACE} stroke={ALERT} strokeWidth={2}/>;
  if(m.kind==='start')return <circle cx={x} cy={y} r={4} fill={SURFACE} stroke={INK} strokeWidth={1.6}/>;
  return <rect x={x-4.5} y={y-4.5} width={9} height={9} fill={m.kind==='interruption'?ALERT:INK} {...ring}/>;
}
const LEGEND:[LvPlotMark['kind'],string][]=[['pure_end','● Pure component'],['azeotrope','◆ Certified azeotrope'],['turning_point','▲ Turning point (located)'],['bracketed_turning_point','○─○ Turning point not located: it lies in this interval'],['stability_boundary','○ End of the equilibrium stretch'],['start','○ Trace start'],['domain_limit','■ Package limit'],['interruption','■ Interrupted']];

export default function LvBranchChart({plot,width}:{plot:LvPlot;width?:number}){
  const host=useRef<HTMLDivElement>(null),[measured,setMeasured]=useState(width??560),[near,setNear]=useState<{p:LvPlotPoint;text:string}>();
  useEffect(()=>{if(width||!host.current)return;const o=new ResizeObserver(([e])=>{if(e.contentRect.width>0)setMeasured(e.contentRect.width);});o.observe(host.current);return()=>o.disconnect();},[width]);
  const W=measured,{x0,x1,y0,y1,X,Y}=lvScale(plot,W),labels=placeLabels(plot,X,Y,W);
  const kinds=new Set(plot.marks.map(m=>m.kind)),phases=[...new Set(plot.lines.map(l=>l.phase))],states=new Set(plot.lines.map(l=>l.state));
  const phaseLabel=(p:'liquid'|'vapor')=>plot.unitInterval?(p==='liquid'?'Liquid · x':'Vapor · y'):(p==='liquid'?'Bubble (liquid feed)':'Dew (vapor feed)');
  const hits=[...plot.marks.flatMap(m=>m.points.map(p=>({p,text:m.label}))),...plot.lines.flatMap(l=>l.points.map(p=>({p,text:`${phaseLabel(l.phase)}${l.state==='certified'?'':` · ${l.state}, not an equilibrium`}`})))];
  function move(e:React.PointerEvent<SVGSVGElement>){
    const r=e.currentTarget.getBoundingClientRect(),mx=(e.clientX-r.left)*W/r.width,my=(e.clientY-r.top)*H/r.height;
    let best:typeof near,distance=24;for(const h of hits){const d=Math.hypot(X(h.p.x)-mx,Y(h.p.y)-my);if(d<distance){best=h;distance=d;}}
    setNear(best);
  }
  return <figure style={{margin:0}} aria-label="Liquid-vapour branches">
    <div ref={host} style={{minWidth:0}}><svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${plot.yLabel} against ${plot.xLabel}`} width="100%" style={{display:'block'}} data-chart="lv-branches" onPointerMove={move} onPointerLeave={()=>setNear(undefined)}>
      <rect width={W} height={H} fill={SURFACE}/>
      {axisTicks(x0,x1,W<420?4:6).map(t=><g key={`x${t}`}><line x1={X(t)} x2={X(t)} y1={M.t} y2={H-M.b} stroke={GRID}/><text x={X(t)} y={H-M.b+16} fontSize={11} textAnchor="middle" fill={MUTED}>{num(t,5)}</text></g>)}
      {axisTicks(y0,y1,6).map(t=><g key={`y${t}`}><line x1={M.l} x2={W-M.r} y1={Y(t)} y2={Y(t)} stroke={GRID}/><text x={M.l-7} y={Y(t)+4} fontSize={11} textAnchor="end" fill={MUTED}>{num(t,5)}</text></g>)}
      <path d={`M${M.l},${M.t}V${H-M.b}H${W-M.r}`} fill="none" stroke="#8c957f"/>
      <text x={(M.l+W-M.r)/2} y={H-8} fontSize={12} textAnchor="middle" fill={INK}>{plot.xLabel}</text>
      <text transform={`translate(14 ${(M.t+H-M.b)/2}) rotate(-90)`} fontSize={12} textAnchor="middle" fill={INK}>{plot.yLabel}</text>
      {plot.lines.map(l=>l.state==='failed'
        ?<g key={l.id} data-line={l.id} data-state={l.state}>{l.points.map(p=><path key={p.id} data-point={p.id} d={`M${X(p.x)-3},${Y(p.y)-3}l6,6m0,-6l-6,6`} stroke={ALERT} strokeWidth={1.4}/>)}</g>
        :<polyline key={l.id} data-line={l.id} data-state={l.state} points={l.points.map(p=>`${X(p.x)},${Y(p.y)}`).join(' ')} fill="none" stroke={COLOR[l.phase]} strokeWidth={l.state==='certified'?2:1.5} strokeDasharray={l.state==='certified'?undefined:'3 4'} strokeLinejoin="round"/>)}
      {plot.marks.map(m=><g key={m.id} data-mark={m.id} data-kind={m.kind}><title>{m.label}</title><Mark m={m} X={X} Y={Y}/></g>)}
      {labels.map(l=><text key={l.id} data-label={l.id} x={l.x} y={l.y} fontSize={11} textAnchor={l.anchor} fill={INK} stroke={SURFACE} strokeWidth={3} paintOrder="stroke">{l.text}</text>)}
      {near&&<circle cx={X(near.p.x)} cy={Y(near.p.y)} r={7} fill="none" stroke={INK} strokeWidth={1.4}/>}
    </svg></div>
    <p className={styles.caption} aria-live="polite" style={{minHeight:18,fontSize:12,margin:'6px 0'}}>{near?`${near.text} · ${plot.xLabel}: ${num(near.p.x)} · ${plot.yLabel}: ${num(near.p.y)}`:'Point at a curve to read its published values.'}</p>
    <figcaption className={styles.legend}>
      {phases.map(p=><span key={p}><i style={{background:COLOR[p]}}/>{phaseLabel(p)}</span>)}
      {states.has('unstable')&&<span>┄ Unstable: not an equilibrium</span>}{states.has('failed')&&<span>× Certificate failed</span>}
      {LEGEND.filter(([k])=>kinds.has(k)).map(([k,t])=><span key={k}>{t}</span>)}
    </figcaption>
  </figure>;
}
