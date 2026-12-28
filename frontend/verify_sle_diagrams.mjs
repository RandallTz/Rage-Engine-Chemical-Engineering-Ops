// F8: binary solid-liquid diagrams. Real service publications go through the strict reader and a server render of the
// real SVG chart. Every drawn mark, line, region label and limit is compared with the published value placed by this
// script's own scale; the request reader is compared path by path with the Python one; tampered publications must fail.
// No browser. Run: node frontend/verify_sle_diagrams.mjs (about 5 s; starts no server).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
import ts from 'typescript';
const directory=path.dirname(fileURLToPath(import.meta.url)),root=path.dirname(directory),require=createRequire(import.meta.url),cache=new Map();
const React=require('react'),{renderToStaticMarkup}=require('react-dom/server');
function load(file){
  if(!path.extname(file))file=fs.existsSync(file+'.tsx')?file+'.tsx':file+'.ts';
  if(file.endsWith('.css'))return new Proxy({},{get:(_,k)=>String(k)});
  if(cache.has(file))return cache.get(file).exports;
  const loaded={exports:{}};cache.set(file,loaded);
  const js=ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,esModuleInterop:true,jsx:ts.JsxEmit.ReactJSX}}).outputText;
  new Function('exports','module','require',js)(loaded.exports,loaded,id=>id.startsWith('.')?load(path.resolve(path.dirname(file),id)):require(id));
  return loaded.exports;
}
const BZ='71-43-2',CY='110-82-7',ETOH='64-17-5';
const request=(model='ideal-solution',cas=[BZ,CY],extra={})=>({revision:1,requestId:'v',operation:'binary_liquidus',liquidModel:{id:model,version:'1'},components:cas.map((c,k)=>({id:k+1,identidadQuimica:{cas:c}})),condition:{P:{valor:101325,unidad:'Pa'}},temperatureUnit:'K',points:9,...extra});
const diagrams=[{label:'ideal',request:request()},{label:'benzene + cyclohexane, Dortmund, °C',request:request('unifac-dortmund',[BZ,CY],{temperatureUnit:'degC'})},{label:'cyclohexane + benzene, original, °F',request:request('unifac-original',[CY,BZ],{temperatureUnit:'degF'})},
  {label:'liquid-liquid gap',request:request('ideal-solution',[BZ,CY],{points:21}),system:'gap'},{label:'record limit above the eutectic',request:request('ideal-solution',[BZ,CY],{points:17}),system:'limit'},{label:'gap below the liquidus',request:request('ideal-solution',[BZ,CY],{points:25}),system:'submerged'},{label:'exhausted budget',request:request(),system:'budget'},{label:'no melting data',request:request('ideal-solution',[BZ,ETOH])}];
const P=(valor,unidad='Pa')=>({condition:{P:{valor,unidad}}}),base=request(),omit=k=>Object.fromEntries(Object.entries(base).filter(([a])=>a!==k));
const requests=[base,[1],null,{},...Object.keys(base).map(omit),...[{extra:1},{revision:2},{revision:true},{revision:'1'},{requestId:''},{requestId:3},{requestId:'\ud800'},{'\udfff':1},{operation:'ternary'},{liquidModel:{id:'nrtl',version:'1'}},{liquidModel:{id:'ideal-solution',version:'2'}},{liquidModel:{id:['ideal-solution'],version:'1'}},{liquidModel:{id:'ideal-solution'}},{liquidModel:null},
  P(null),P(-1),P(0),P(true),P('1'),P(1,'K'),P(1,null),{condition:{}},{condition:{P:3}},{condition:{P:{valor:1}}},{condition:{P:{valor:1,unidad:'Pa'},T:1}},{temperatureUnit:'F'},{temperatureUnit:null},{temperatureUnit:['K']},{points:1},{points:61},{points:5.5},{points:true},{points:'9'},
  {components:base.components.slice(0,1)},{components:[...base.components,{id:3,identidadQuimica:{cas:ETOH}}]},{components:3},{components:[]},{components:[1,2]},{components:[{id:0,identidadQuimica:{cas:BZ}},base.components[1]]},{components:[{id:1,identidadQuimica:{}},base.components[1]]},{components:[{id:1,identidadQuimica:{cas:BZ},x:1},base.components[1]]},
  {components:[base.components[0],{id:1,identidadQuimica:{cas:CY}}]},{components:[base.components[0],{id:2,identidadQuimica:{cas:BZ}}]},{components:[base.components[0],{id:2,identidadQuimica:{cas:'71-43-3'}}]},{components:[base.components[0],{id:2,identidadQuimica:{cas:'benzene'}}]},{components:[base.components[0],{id:2,identidadQuimica:{cas:CY+'\n'}}]},{components:[{id:1,identidadQuimica:{cas:'\u0667\u0661-43-2'}},base.components[1]]}].map(x=>({...base,...x}))];
const python=spawnSync('python',['-c',`
import dataclasses, json, sys
from unittest import mock
sys.path[:0]=['.','tests']
from backend import sle_diagrams as s
from core import mezclas as mz
from core.termodinamica import solid_data as sd
from core.termodinamica.solid_liquid import SolidLiquidSystem
from test_solid_liquid_reliability import Margules2
from test_sle_diagram_route import Regular
d=json.load(sys.stdin); CY='110-82-7'
def system(liquid,**limit):
    return mock.patch.object(s,'build_system',lambda m,cas: SolidLiquidSystem(cas,liquid,{c:dataclasses.replace(sd.REGISTRY[c],**(limit if c==CY else {})) for c in cas}))
def run(c):
    k=c.get('system')
    ctx={'gap':lambda:system(Margules2(2.5)),'submerged':lambda:system(Regular(266.0)),'limit':lambda:system(mz.LiquidoIdeal(2),T_min=240.0),'budget':lambda:mock.patch.object(s,'BUDGET_SECONDS',-1.0)}
    if not k: return s.compute(c['request'])
    with ctx[k](): return s.compute(c['request'])
def paths(b):
    rd=s._Reader(); s._read(b,rd); return [{'status':x['status'],'path':x['path']} for x in rd.diagnostics]
print(json.dumps({'cap':s.capabilities(),'responses':[run(c) for c in d['diagrams']],'issues':[paths(b) for b in d['requests']]},allow_nan=False))
`],{cwd:root,encoding:'utf8',maxBuffer:64<<20,input:JSON.stringify({diagrams,requests})});
assert.equal(python.status,0,python.stderr);
const service=JSON.parse(python.stdout),motor=path.join(directory,'app/motor');
const lib=load(path.join(motor,'sleDiagrams')),view=load(path.join(motor,'SleDiagramView'));
let checks=0;const check=(v,m)=>{assert.ok(v,m);checks++;};

// 1. Both request readers give the same statuses at the same paths, and the closed lists agree.
requests.forEach((q,k)=>{assert.deepEqual(lib.sleRequestIssues(q),service.issues[k],`request ${k}: ${JSON.stringify(q)}`);checks++;});
check(service.issues[0].length===0&&service.issues.slice(1).every(x=>x.length>0),'only the base request is valid');
const cap=lib.readSleCapabilities(service.cap);
assert.deepEqual([cap.liquidModels.map(m=>m.id),cap.temperatureUnits,cap.pressureUnits,[cap.operations[0].minPoints,cap.operations[0].maxPoints]],[[...lib.SLE_MODELS],[...lib.SLE_TEMPERATURE_UNITS],[...lib.SLE_PRESSURE_UNITS],[lib.SLE_POINTS.min,lib.SLE_POINTS.max]]);checks++;

// 2. Every drawn mark is a published value on this script's own scale.
const attrs=t=>Object.fromEntries([...t.matchAll(/([\w-]+)="([^"]*)"/g)].map(m=>[m[1],m[2]]));
const near=(a,b,m)=>check(Math.abs(Number(a)-b)<1e-6,`${m}: ${a} against ${b}`);
diagrams.forEach((c,n)=>{
  const raw=service.responses[n],r=lib.readSleResponse(structuredClone(raw),c.request);
  assert.deepEqual(r,raw,`${c.label}: the reader does not alter the publication`);checks++;
  if(!lib.isDiagram(r)){check(c.label==='no melting data'&&r.diagnostics[0].code==='SLE_DIAG_NO_SOLID_DATA'&&r.diagnostics[0].message.includes(ETOH),'missing data name the species');
    const notice=renderToStaticMarkup(React.createElement(view.SleRejected,{r,request:c.request,names:{[ETOH]:'ethanol'}}));check(notice.includes('<strong>ethanol: </strong>No melting data are registered')&&!notice.includes('<svg'),'the notice names the species and draws nothing');return;}
  for(const W of [560,300]){
    const plot=lib.slePlot(r),html=renderToStaticMarkup(React.createElement(view.SleChart,{plot,width:W})),{H,M}=view.SLE_CHART;
    const ys=[...r.branches.flatMap(b=>b.points.map(p=>p.TDisplay)),...r.solids.flatMap(s=>[s.meltingPoint.TDisplay,s.lowerLimit.TDisplay])],lo=Math.min(...ys),hi=Math.max(...ys),pad=(hi-lo)*0.06;
    const X=v=>M.l+v*(W-M.l-M.r),Y=v=>H-M.b-(v-lo+pad)/(hi-lo+2*pad)*(H-M.t-M.b);
    const groups=[...html.matchAll(/<g data-series="([^"]+)">(.*?)<\/g>/g)];check(groups.length===2,`${c.label}: two branches`);
    groups.forEach((g,k)=>{
      const b=r.branches[k],marks=[...g[2].matchAll(/<(circle|rect) data-mark="(\d+)"[^>]*>/g)];
      check(g[1]===`liquidus-${b.componentId}`&&marks.length===b.points.length,`${c.label}: one mark per certified point`);
      marks.forEach((m,j)=>{const a=attrs(m[0]),p=b.points[j];check(Number(m[2])===p.index,`${c.label}: mark index`);
        near(m[1]==='circle'?a.cx:Number(a.x)+Number(a.width)/2,X(p.liquid['1']),`${c.label} x`);near(m[1]==='circle'?a.cy:Number(a.y)+Number(a.height)/2,Y(p.TDisplay),`${c.label} y`);});
      // joined pairs: exactly the consecutive certified indices without a break
      const joined=[...g[2].matchAll(/<polyline[^>]*points="([^"]+)"/g)].flatMap(m=>{const q=m[1].split(' ').map(s=>s.split(',').map(Number)),at=v=>b.points.find(p=>Math.abs(X(p.liquid['1'])-v[0])<1e-6&&Math.abs(Y(p.TDisplay)-v[1])<1e-6).index;return q.slice(1).map((v,j)=>[at(q[j]),at(v)]);});
      const expected=b.points.slice(1).flatMap((p,j)=>p.index===b.points[j].index+1&&!b.breaks.some(x=>x.after===b.points[j].index)?[[b.points[j].index,p.index]]:[]);
      assert.deepEqual(joined,expected,`${c.label}: gaps and breaks are not joined`);checks++;
    });
    const kind=k=>[...html.matchAll(new RegExp(`<(?:circle|line|text|g) data-kind="${k}"[^>]*>(?:<line[^>]*>|<circle[^>]*>)?`,'g'))].map(m=>attrs(m[0]));
    kind('melting-point').forEach((a,k)=>{near(a.cx,X(k?0:1),'melting x');near(a.cy,Y(r.solids[k].meltingPoint.TDisplay),'melting T');});check(kind('melting-point').length===2,'two melting points');
    kind('limit').forEach((a,k)=>near(a.y1,Y(r.solids[k].lowerLimit.TDisplay),'record limit'));check(kind('limit').length===2,'two limits');
    const E=kind('eutectic'),I=kind('invariant'),R=kind('region');
    check(E.length===(r.eutectic?1:0)&&I.length===E.length&&R.length===r.regions.length,`${c.label}: eutectic and regions only when published`);
    if(r.eutectic){near(E[0].cx,X(r.eutectic.liquid['1']),'eutectic x');near(E[0].cy,Y(r.eutectic.TDisplay),'eutectic T');near(I[0].y1,Y(r.eutectic.TDisplay),'invariant T');}
    R.forEach((a,k)=>{check(a['data-id']===r.regions[k].id,'region id');near(a.x,X(r.regions[k].anchor.x),'region x');near(a.y,Y(r.regions[k].anchor.TDisplay),'region T');});
  }
  const html=renderToStaticMarkup(React.createElement(view.SleResult,{r})),unescape=html.replaceAll('&#x27;',"'").replaceAll('&quot;','"').replaceAll('&lt;','<').replaceAll('&gt;','>').replaceAll('&amp;','&');
  for(const s of r.solids)for(const v of Object.values(s.sources))check(unescape.includes(v),`${c.label}: source shown: ${v}`);
  for(const b of r.branches)for(const x of [...b.rejected,...b.breaks])check(unescape.includes(x.cause)&&unescape.includes(x.message),`${c.label}: cause shown`);
  const csv=lib.sleCsv(r).split('\n');
  check(csv.length===1+2+r.branches.reduce((s,b)=>s+b.requested,0)+(r.eutectic?1:0),`${c.label}: one CSV row per published row`);
  check(r.branches.every(b=>b.points.every(p=>csv.some(l=>l.startsWith(`"liquidus",`)&&l.includes(`,${p.index},${p.T},${p.TDisplay},${p.liquid['1']},${p.liquid['2']},`)))),`${c.label}: CSV keeps the published digits`);
});
const by=l=>service.responses[diagrams.findIndex(d=>d.label===l)];
check(by('ideal').status==='ok'&&by('liquid-liquid gap').branches.some(b=>b.breaks.length)&&by('record limit above the eutectic').branches.some(b=>b.rejected.length)&&by('exhausted budget').status==='no_points'&&by('gap below the liquidus').status==='ok','the cases exercise complete, broken, gapped and empty diagrams');

// 3. Tampering must fail the reader.
const q=diagrams[1].request,good=service.responses[1];
const cases={'request id':r=>{r.requestId='x';},'liquid model':r=>{r.identity.liquidModel.id='ideal-solution';},'component':r=>{r.identity.components[0].cas=CY;},'extra field':r=>{r.extra=1;},'display unit':r=>{r.units.TDisplay='K';},'pressure':r=>{r.condition.P=2e5;},
  'saturation residual':r=>{r.branches[0].points[2].certificate.tmSolid['1']=1e-3;},'other solid supersaturated':r=>{r.branches[0].points[2].certificate.tmSolid['2']=-0.1;},'unstable liquid':r=>{r.branches[0].points[2].certificate.tpdMin=-0.1;},'failed certificate':r=>{r.branches[0].points[2].certificate.status='fail';},
  'composition':r=>{r.branches[1].points[3].liquid['1']+=0.01;},'lost point':r=>{r.branches[0].points.splice(3,1);},'order':r=>{r.branches[0].points.reverse();},'display temperature':r=>{r.branches[0].points[3].TDisplay+=30;},'NaN':r=>{r.branches[0].points[3].T=NaN;},'null temperature':r=>{r.branches[0].points[3].T=null;},
  'missing source':r=>{r.solids[0].sources={};},'melting point':r=>{r.solids[0].meltingPoint.T+=1;},'polymorph limit':r=>{r.solids[1].lowerLimit.T=150;},'eutectic lost':r=>{r.eutectic=null;},'eutectic moved':r=>{r.eutectic.T+=1;},'region phases':r=>{r.regions[1].phases=['liquid'];},'region side':r=>{r.regions[3].anchor.T=r.eutectic.T+1;},'region lost':r=>{r.regions.pop();},
  'status':r=>{r.status='partial';},'break beside a gap':r=>{r.branches[0].breaks.push({after:8,cause:'c',message:'m'});},'swapped branches':r=>{r.branches.reverse();},
  'eutectic liquid apart from the branch ends':r=>{r.eutectic.liquid={'1':0.9,'2':0.1};},'one branch end moved':r=>{const p=r.branches[1].points.at(-1);p.liquid={'1':p.liquid['1']+1e-3,'2':p.liquid['2']-1e-3};},
  'swapped solid + liquid anchors':r=>{[r.regions[1].anchor,r.regions[2].anchor]=[r.regions[2].anchor,r.regions[1].anchor];},'liquid anchor in S1 + L':r=>{r.regions[1].anchor=r.regions[0].anchor;},'liquid above a melting point':r=>{r.regions[0].anchor={...r.solids[1].meltingPoint,x:0.5};},
  'solid name':r=>{r.solids[0].name='toluene';},'unit of the data':r=>{r.units.dh_m='kJ/mol';}};
// One unknown field in every published object is a different contract.
for(const [name,at] of Object.entries({point:r=>r.branches[0].points[1],certificate:r=>r.branches[0].points[1].certificate,branch:r=>r.branches[0],eutectic:r=>r.eutectic,identity:r=>r.identity,'liquid model':r=>r.identity.liquidModel,component:r=>r.identity.components[0],units:r=>r.units,condition:r=>r.condition,budget:r=>r.budget,
  solid:r=>r.solids[0],'melting data':r=>r.solids[0].data,'melting point':r=>r.solids[0].meltingPoint,'lower limit':r=>r.solids[0].lowerLimit,'upper limit':r=>r.solids[0].upperLimit,region:r=>r.regions[0],anchor:r=>r.regions[0].anchor}))cases[`extra field in ${name}`]=r=>{at(r).extra=1;};
for(const [name,f] of Object.entries(cases)){const r=structuredClone(good);f(r);assert.throws(()=>lib.readSleResponse(r,q),/Incompatible solid-liquid diagram/,name);checks++;}
const gap=structuredClone(by('liquid-liquid gap'));gap.branches.forEach(b=>{b.breaks=[];});assert.throws(()=>lib.readSleResponse(gap,diagrams[3].request),/status contradicts/);checks++;
for(const [label,at] of [['liquid-liquid gap',r=>r.branches.find(b=>b.breaks.length).breaks[0]],['liquid-liquid gap',r=>r.diagnostics[0]],['record limit above the eutectic',r=>r.branches.find(b=>b.rejected.length).rejected[0]],['record limit above the eutectic',r=>r.eutecticRejection],['no melting data',r=>r],['no melting data',r=>r.identity],['no melting data',r=>r.diagnostics[0]]]){
  const n=diagrams.findIndex(d=>d.label===label),r=structuredClone(service.responses[n]);at(r).extra=1;assert.throws(()=>lib.readSleResponse(r,diagrams[n].request),/Incompatible/,label);checks++;}
const rejected=structuredClone(by('no melting data'));rejected.diagnostics=[];assert.throws(()=>lib.readSleResponse(rejected,diagrams[6].request),/rejection/);checks++;

// 4. The real view, run with a minimal hook host: after any input changes, no diagram or request of the old inputs stays.
{
  const slots=[],done=new Set();let n=0;
  const hooks={...React,useState:i=>{const k=n++;if(!(k in slots))slots[k]=typeof i==='function'?i():i;return [slots[k],v=>{slots[k]=typeof v==='function'?v(slots[k]):v;}];},useRef:i=>{const k=n++;if(!(k in slots))slots[k]={current:i};return slots[k];},useEffect:f=>{const k=n++;if(!done.has(k)){done.add(k);f();}}};
  const file=path.join(motor,'SleDiagramView.tsx'),m={exports:{}},js=ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,esModuleInterop:true,jsx:ts.JsxEmit.ReactJSX}}).outputText;
  new Function('exports','module','require',js)(m.exports,m,id=>id==='react'?hooks:id.startsWith('.')?load(path.resolve(motor,id)):require(id));
  let hold,aborted=0;const before=globalThis.fetch;
  globalThis.fetch=async(u,o)=>{if(!u.endsWith('capabilities')){o.signal.addEventListener('abort',()=>{aborted++;});if(hold)await hold;}
    return {ok:true,status:200,headers:{get:()=>'application/json'},json:async()=>u.endsWith('capabilities')?service.cap:{...service.responses[0],requestId:JSON.parse(o.body).requestId,condition:{P:JSON.parse(o.body).condition.P.valor*1e5}}};};
  const all=(e,out=[])=>{if(Array.isArray(e))e.forEach(x=>all(x,out));else if(e&&typeof e==='object'){out.push(e);all(e.props?.children,out);}return out;};
  const find=f=>{n=0;return all(m.exports.default({})).find(f);},ctl=l=>find(e=>e.props?.['aria-label']===l),set=(l,value)=>ctl(l).props.onChange({target:{value}});
  const shown=()=>!!find(e=>e.type===m.exports.SleResult),alert=()=>find(e=>e.props?.role==='alert')?.props.children,button=()=>find(e=>e.type==='button'&&e.props.children==='Calculate'),settle=()=>new Promise(f=>setTimeout(f,30));
  const run=async()=>{button().props.onClick();await settle();};
  find(()=>false);await settle();set('Points per branch','9');
  for(const [label,value,back] of [['Pressure (absolute)','500','1.01325'],['Pressure unit','kPa','bar'],['Points per branch','12','9'],['Temperature unit','degC','K'],['Liquid model','ideal-solution','unifac-dortmund'],['Second species',ETOH,CY]]){
    set('Liquid model','ideal-solution');await run();check(shown(),`calculated before editing ${label}: ${alert()}`);
    if(label==='Liquid model')set(label,'unifac-original');else set(label,value);check(!shown()&&!alert(),`editing ${label} clears the old diagram`);
    if(label!=='Liquid model')set(label,back);
  }
  set('Liquid model','ideal-solution');await run();set('Pressure (absolute)','abc');await run();check(!shown()&&alert()==='Enter a positive absolute pressure.','an invalid pressure shows its error alone');
  set('Pressure (absolute)','1');let free;hold=new Promise(f=>{free=f;});const count=aborted;await run();check(button().props.disabled,'loading');
  set('Points per branch','10');check(aborted===count+1&&!button().props.disabled,'editing the points cancels the request');free();await settle();check(!shown(),'a cancelled answer is not drawn');
  globalThis.fetch=before;
  // Each control's accessible name is its visible label.
  for(const l of ['First species (axis)','Second species','Liquid model','Pressure (absolute)','Pressure unit','Temperature unit','Points per branch'])check(!!ctl(l),`control ${l}`);
  const r=lib.readSleResponse(structuredClone(service.responses[0]),diagrams[0].request),chart=renderToStaticMarkup(React.createElement(view.SleChart,{plot:lib.slePlot(r),onSelect:()=>{}}));
  check(chart.startsWith('<svg role="img"')&&!/role="button"|tabindex/i.test(chart),'the chart is one image without focusable parts');
  check(renderToStaticMarkup(React.createElement(view.SleResult,{r})).includes(`Absolute pressure ${load(path.join(motor,'formatearNumeroMotor')).formatearNumeroMotor(r.condition.P)} Pa`),'the result shows its pressure');
}

// 5. The client holds no thermodynamics and no unit conversion.
for(const f of ['sleDiagrams.ts','SleDiagramView.tsx'])check(!/273\.15|8\.314|Math\.exp|459\.67/.test(fs.readFileSync(path.join(motor,f),'utf8')),`${f}: no physical constant`);
console.log(`verify_sle_diagrams: ${checks} checks passed`);
