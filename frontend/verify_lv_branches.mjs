// F8b: liquid-vapour branches by arc length. Real service publications go through the strict reader and a server
// render of the real SVG chart; every drawn vertex and mark is compared with the published value placed by this
// script's own scale. Run: node frontend/verify_lv_branches.mjs (about 40 s; starts no server, no browser).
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
fs.mkdirSync(path.join(root,'.tmp'),{recursive:true});
const output=path.join(root,'.tmp/f8b-lv-branches.json');
const python=spawnSync('python',['-c',`
import json,sys
sys.path[:0]=['.','tests']
from pathlib import Path
from unittest.mock import patch
from backend import lv_branch_diagrams as service
from test_lv_branch_route import isobaric,request,Prescribed,E,W,BU,AC,ME,P_ATM
from core.termodinamica import lv_continuation as lc
K=lambda v:{'valor':v,'unidad':'K'}
cases=[]
def add(label,body): cases.append({'label':label,'request':body,'response':service.compute(body)})
add('ethanol-water T-xy',isobaric([E,W],displayUnits={'T':'K','P':'Pa'}))
add('ethanol-water P-xy',request('isothermal',[E,W],condition={'T':K(350.0)}))
add('water-butanol T-xy',isobaric([W,BU]))
add('700 Pa slice',isobaric([E,W],P=700.0))
add('ternary envelope',request('envelope',[AC,ME,W],composition={'1':0.3,'2':0.3,'3':0.4},startTemperature=K(330.0)))
with patch.dict(service.BUDGET,pointsPerBranch=5): add('budget',request('envelope',[E,W],composition={'1':0.5,'2':0.5}))
with patch.dict(service.BUDGET,seconds=0.0): add('no time',isobaric([E,W]))
add('outside the domain',isobaric([E,W],P=9e5))
good={'state':'certified','residuals':[{'id':k,'value':1.0 if k=='phase_distinction' else 0.0,'tolerance':1e-3,'scale':'1','passes':True} for k in ('common_support','equal_mu','normalization','phase_distinction')],'stability':{'state':'stable','tmMinimum':0.0,'tolerance':1e-9,'trials':1}}
for label,curve in (('bracketed',lambda x:350+20*(x-1e-4)**2),('flat',lambda x:350.0)):
    q={'op':'isobaric','ids':[1,2],'cas':['a','b'],'model':{'id':'m','version':'1'},'fixed':P_ATM,'z':None,'start':None,'fingerprint':'f','display':{'T':'K','P':'Pa'}}
    with patch.object(lc,'certify',return_value=good): r=service.publish(Prescribed(curve),q,'t')
    b=isobaric(['a','b'],displayUnits={'T':'K','P':'Pa'},model='m')
    cases.append({'label':label,'request':b,'response':r})
Path(sys.argv[1]).write_text(json.dumps({'cases':cases,'capabilities':service.capabilities()},allow_nan=False),encoding='utf8')
`,output],{cwd:root,encoding:'utf8',maxBuffer:64<<20});
assert.equal(python.status,0,python.stderr);
const {cases,capabilities}=JSON.parse(fs.readFileSync(output,'utf8'));
const motor=path.join(directory,'app/motor'),lib=load(path.join(motor,'lvBranches')),chart=load(path.join(motor,'LvBranchChart'));
let checks=0;const check=(v,m)=>{assert.ok(v,m);checks++;};
const names={'1':'A','2':'B','3':'C'},WIDTH=560,{H,M}=chart.LV_CHART,find=label=>cases.find(c=>c.label===label);
const drawn={};
for(const c of cases){
  const read=lib.readLvBranches(structuredClone(c.response),c.request);
  check(JSON.stringify(read)===JSON.stringify(c.response),`${c.label}: the reader does not alter the publication`);
  if(!('branches' in read)||!read.branches.length)continue;
  for(const axis of read.operation==='envelope'?[1]:[1,2]){
    const plot=lib.lvPlot(read,axis,names),html=renderToStaticMarkup(React.createElement(chart.default,{plot,width:WIDTH}));
    if(axis===1)drawn[c.label]={plot,html};
    // This script's own reading of the publication: (x, y) of a point on each curve, and its own scale.
    const coordinates=(p,phase)=>read.operation==='envelope'?[p.display.T,p.display.P]:[p[phase][axis],read.operation==='isobaric'?p.display.T:p.display.P];
    const phases=b=>({bubble:['liquid'],dew:['vapor']})[b.kind]??['liquid','vapor'];
    const all=read.branches.flatMap(b=>b.points.flatMap(p=>phases(b).map(f=>coordinates(p,f)))),range=(k,m)=>{const v=all.map(p=>p[k]),a=Math.min(...v),b=Math.max(...v);return a===b?[a-Math.max(1,a)*.01,b+Math.max(1,b)*.01]:[a-(b-a)*m,b+(b-a)*m];};
    const [x0,x1]=read.operation==='envelope'?range(0,.04):[0,1],[y0,y1]=range(1,.09);
    const pixel=([x,y])=>[M.l+(x-x0)/(x1-x0)*(WIDTH-M.l-M.r),H-M.b-(y-y0)/(y1-y0)*(H-M.t-M.b)];
    const lines=new Map([...html.matchAll(/<polyline data-line="([^"]+)" data-state="([^"]+)" points="([^"]+)"[^>]*?(stroke-dasharray="[^"]+")?[^>]*>/g)].map(m=>[m[1],{state:m[2],points:m[3].split(' ').map(q=>q.split(',').map(Number)),dashed:/stroke-dasharray/.test(m[0])}]));
    let count=0;
    for(const b of read.branches)for(const g of b.segments)for(const f of phases(b)){
      const l=lines.get(`${g.id}/${f}`);count++;
      check(l&&l.state===g.state&&l.points.length===g.pointIds.length,`${c.label}: one line per segment and phase, no bridge`);
      check(l.dashed===(g.state!=='certified'),`${c.label}: only an equilibrium stretch is solid`);
      check(g.pointIds.every((id,k)=>{const w=pixel(coordinates(b.points.find(p=>p.id===id),f));return Math.hypot(w[0]-l.points[k][0],w[1]-l.points[k][1])<1e-6;}),`${c.label}: every vertex is a published point`);
    }
    check(count===lines.size,`${c.label}: no other line is drawn`);
    const marks=[...html.matchAll(/data-mark="([^"]+)" data-kind="([^"]+)"/g)].map(m=>[m[1].split('/')[0],m[2]]);
    for(const m of read.marks){
      const mine=marks.filter(q=>q[0]===m.id),t=m.turningPoint;
      const want=t?.status==='below_resolution'?null:t&&!t.located?'bracketed_turning_point':m.kind;
      check(want===null?mine.length===0:mine.length>0&&mine.every(q=>q[1]===want),`${c.label}: ${m.kind} ${t?.status??''} drawn as ${want}`);
    }
  }
  const rows=lib.lvCsv(read).trimEnd().split('\r\n');
  check(rows.length===1+read.branches.reduce((s,b)=>s+b.points.length,0),`${c.label}: one CSV row per point`);
  check(rows[1].split(',')[5]===String(read.branches[0].points[0].T),`${c.label}: CSV numbers verbatim`);
}
check(find('ethanol-water T-xy').response.marks.some(m=>m.kind==='azeotrope')&&drawn['ethanol-water T-xy'].html.includes('Azeotrope · minimum temperature'),'the azeotrope is labelled');
check(drawn['ethanol-water T-xy'].html.includes('Pure A')&&drawn['ethanol-water T-xy'].html.includes('Pure B'),'pure ends are labelled');
check(drawn['water-butanol T-xy'].html.includes('Unstable: not an equilibrium')&&!drawn['water-butanol T-xy'].html.includes('◆'),'the unstable stretch is named and has no azeotrope');
check(drawn.bracketed.html.includes('Turning point not located'),'a bracketed turning point says so');
check(drawn.flat.plot.flat>0&&!/data-kind="(azeotrope|turning_point|bracketed_turning_point)"/.test(drawn.flat.html),'a flat branch draws no extremum');
check(drawn['700 Pa slice'].html.includes('Package limit'),'the domain limit is labelled');
check(find('outside the domain').response.status==='unsupported'&&find('no time').response.status==='no_branch','rejection and empty result');
check(lib.readLvCapabilities(structuredClone(capabilities)).operations.length===3,'capabilities');

// A malformed or contradictory publication must fail the reader.
const reject=(label,message,f)=>{const c=find(label),r=structuredClone(c.response);f(r);assert.throws(()=>lib.readLvBranches(r,c.request),/Incompatible liquid-vapour branch/,message);checks++;};
const EW='ethanol-water T-xy',WB='water-butanol T-xy',EN='ternary envelope',mark=(r,k)=>r.marks.find(m=>m.kind===k);
reject(EW,'request id',r=>{r.requestId='x';});
reject(EW,'revision',r=>{r.revision=2;});
reject(EW,'package',r=>{r.identity.model.id='nrtl-chemsep';});
reject(EW,'component',r=>{r.condition.components[0].cas='71-43-2';});
reject(EW,'fixed condition',r=>{r.condition.fixed.value*=1.01;});
reject(EW,'point off the slice',r=>{r.branches[0].points[3].P*=1.01;r.branches[0].points[3].display.P=r.branches[0].points[3].P;});
reject(EW,'display value',r=>{r.branches[0].points[3].display.T+=1;});
reject(EW,'normalization',r=>{r.branches[0].points[3].liquid['1']+=.01;});
reject(EW,'missing species',r=>{delete r.branches[0].points[3].vapor['2'];});
reject(EW,'residual against tolerance',r=>{r.branches[0].points[3].certificate.residuals[1].value=1;});
reject(EW,'state against stability',r=>{r.branches[0].points[3].certificate.stability.tmMinimum=-1;});
reject(EW,'order',r=>{r.branches[0].points.reverse();});
reject(EW,'point outside its segment',r=>{r.branches[0].segments[0].pointIds.pop();});
reject(EW,'located flag',r=>{mark(r,'azeotrope').turningPoint.located=false;});
reject(EW,'resolution flag',r=>{mark(r,'azeotrope').turningPoint.excursion=0;});
reject(EW,'azeotrope with different compositions',r=>{mark(r,'azeotrope').pointIds=[r.branches[0].points[10].id];});
reject(EW,'pure end of another component',r=>{mark(r,'pure_end').componentId=2;});
reject(EW,'unmarked end',r=>{r.marks=r.marks.filter(m=>m.kind!=='pure_end');});
reject(EW,'unknown mark',r=>{r.marks[0].kind='critical';});
reject(EW,'status',r=>{r.status='partial';});
reject(EW,'units',r=>{r.units.display.T='degC';});
reject(EW,'missing diagnostics',r=>{delete r.diagnostics;});
reject(WB,'unstable stretch relabelled',r=>{r.branches[0].segments[1].state='certified';});
reject(WB,'segments bridged',r=>{const s=r.branches[0].segments;s[0].pointIds.push(...s.splice(1,1)[0].pointIds);});
reject(WB,'unmarked stability change',r=>{r.marks=r.marks.filter(m=>m.kind!=='stability_boundary');});
reject(WB,'unstable turning point as azeotrope',r=>{mark(r,'turning_point').kind='azeotrope';});
reject(WB,'unstable without competitor',r=>{const p=r.branches[0].points.find(q=>q.certificate.state==='unstable');delete p.certificate.stability.competitor;});
reject(EN,'another feed',r=>{r.condition.composition['1']=.31;r.condition.composition['2']=.29;});
reject(EN,'point of another feed',r=>{const z=r.branches[0].points[2].liquid;z['1']+=.01;z['2']-=.01;});
reject('bracketed','bracket with one point',r=>{r.marks.find(m=>m.turningPoint).pointIds.pop();});
const EP='ethanol-water P-xy',turning=r=>r.marks.find(m=>m.turningPoint);
reject('bracketed','bracket relabelled located',r=>{const m=turning(r);m.pointIds.pop();m.turningPoint.status='located';m.turningPoint.located=true;});
reject('bracketed','bracket over other points',r=>{const m=turning(r),p=r.branches[0].points;m.pointIds=[p[0].id,p[p.length-1].id];});
reject(EW,'pressure on an isobaric slice',r=>{turning(r).turningPoint.variable='pressure';});
reject(EP,'temperature on an isothermal slice',r=>{turning(r).turningPoint.variable='temperature';});
for(const c of [EW,EP])reject(c,'minimum and maximum exchanged',r=>{const t=turning(r).turningPoint;t.extremum=t.extremum==='minimum'?'maximum':'minimum';});
for(const c of [EW,EP])reject(c,'exchanged with its slopes',r=>{const t=turning(r).turningPoint;t.extremum=t.extremum==='minimum'?'maximum':'minimum';t.slopes=t.slopes.map(v=>-v);});
reject(EW,'false composition gap',r=>{turning(r).turningPoint.compositionGap=1e-7;});
reject(EW,'azeotrope downgraded',r=>{turning(r).kind='turning_point';});
reject(EW,'slopes missing',r=>{delete turning(r).turningPoint.slopes;});
reject('budget','interruption hidden',r=>{r.status='complete';});
reject('no time','empty without a cause',r=>{r.failures=[];});
reject('outside the domain','rejection without its diagnostic',r=>{r.diagnostics=[];});
for(const file of ['lvBranches.ts','LvBranchChart.tsx','LvBranchView.tsx'])check(!/273\.15|1e5\b|Math\.(exp|log)\(/.test(fs.readFileSync(path.join(motor,file),'utf8')),`${file} converts no unit and evaluates no property`);
console.log(`verify_lv_branches: ${checks} checks passed`);
