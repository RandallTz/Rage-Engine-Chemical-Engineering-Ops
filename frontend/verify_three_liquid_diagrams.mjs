// F8b: ternary diagram with three-liquid regions. Service publications (an analytic Margules liquid and a real package)
// go through the strict reader and a server render of the real chart; every vertex is compared with the published
// composition under this script's own barycentric map. Run: node frontend/verify_three_liquid_diagrams.mjs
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
const output=path.join(root,'.tmp/f8b-three-liquid.json');
const python=spawnSync('python',['-c',`
import json,sys
sys.path[:0]=['.','tests']
from pathlib import Path
import test_three_liquid_route as t
from core.termodinamica import three_liquid
from backend import three_liquid_diagrams as service
a=840.0;b=t.ternary_body(T=300.0,cas=(t.BZ,t.TO,t.E),model=t.IDEAL)
with t.margules(a,a,a): analytic=service.compute(b)
region=three_liquid.region
def apart(*q,**k):
    out=region(*q,**k);tri=out['triangles'].pop();c=tri['certificate']
    c['estado']='no_cumple';c['estabilidad'].update(estado='inestable',tmMinimo=-1e-3,competidora={'tipo':'vapor','composicion':[.2,.3,.5],'tm':-1e-3})
    out['uncertified']=[tri];return out
three_liquid.region=apart
with t.margules(a,a,a): uncertified=service.compute(b)
three_liquid.region=region
r=t.ternary_body(T=298.15,cas=(t.W,t.BZ,t.TO),model=t.LLE);bad=t.ternary_body(cas=(t.BZ,t.TO),model=t.IDEAL)
Path(sys.argv[1]).write_text(json.dumps([{'label':'analytic','request':b,'response':analytic},{'label':'uncertified','request':b,'response':uncertified},{'label':'real','request':r,'response':service.compute(r)},{'label':'rejected','request':bad,'response':service.compute(bad)}],allow_nan=False),encoding='utf8')
`,output],{cwd:root,encoding:'utf8',maxBuffer:64<<20});
assert.equal(python.status,0,python.stderr);
const cases=JSON.parse(fs.readFileSync(output,'utf8')),find=l=>cases.find(c=>c.label===l),motor=path.join(directory,'app/motor');
const lib=load(path.join(motor,'threeLiquidDiagrams')),two=load(path.join(motor,'multicomponentDiagrams')),charts=load(path.join(motor,'TernaryLiquidLiquidChart'));
let checks=0;const check=(v,m)=>{assert.ok(v,m);checks++;};
const G=charts.TERNARY_GEOMETRY,bary=x=>[G.margin+G.side*(x[1]+x[2]/2),G.margin+G.height*(1-x[2])];
for(const c of cases){
  const r=lib.readTernaryThreeLiquid(structuredClone(c.response),c.request);
  check(JSON.stringify(r)===JSON.stringify(c.response),`${c.label}: the reader does not alter the publication`);
  if(!('tieLines' in r))continue;
  for(const order of [[1,2,3],[3,1,2]]){
    const html=renderToStaticMarkup(React.createElement(charts.default,{plot:two.ternaryPlot(r,order),names:['A','B','C'],threeLiquid:lib.threeLiquidPlot(r,order)}));
    check((html.match(/data-kind="tie-line"/g)??[]).length===r.tieLines.length,`${c.label}: every tie line is drawn`);
    check((html.match(/data-kind="three-liquid"/g)??[]).length===r.triangles.length&&(html.match(/data-kind="three-liquid-uncertified"/g)??[]).length===r.uncertifiedTriangles.length,`${c.label}: triangles drawn by certificate`);
    for(const t of [...r.triangles,...r.uncertifiedTriangles]){
      const at=html.indexOf(`data-id="${t.id}"`),drawn=html.slice(at).match(/points="([^"]+)"/)[1].split(' ').map(p=>p.split(',').map(Number));
      t.phases.forEach((p,k)=>{const w=bary(order.map(id=>p.composition[id]));check(Math.hypot(w[0]-drawn[k][0],w[1]-drawn[k][1])<2e-3,`${c.label}: vertex ${k+1} at its published composition`);});
    }
    if(r.uncertifiedTriangles.length)check(/data-kind="three-liquid-uncertified"[^>]*stroke-dasharray/.test(html)&&html.includes('not an equilibrium'),'an uncertified triangle is dashed and named');
  }
  const rows=lib.ternaryCsv(r).trimEnd().split('\r\n');
  check(rows.length===1+2*r.tieLines.length+3*(r.triangles.length+r.uncertifiedTriangles.length)+r.specialPoints.reduce((s,p)=>s+(p.phases?.length??1),0),`${c.label}: one CSV row per phase`);
}
check(find('analytic').response.triangles.length===1&&find('analytic').response.status==='complete','the analytic region is published');
check(find('uncertified').response.status==='partial'&&find('uncertified').response.incidences.length>0,'branches that stop at an uncertified region stay incidences');
check(find('rejected').response.status==='unsupported','two components are rejected');
const reject=(label,message,f)=>{const c=find(label),r=structuredClone(c.response);f(r);assert.throws(()=>lib.readTernaryThreeLiquid(r,c.request),/Incompatible multicomponent diagram/,message);checks++;};
reject('analytic','operation',r=>{r.operation='ternary_liquid_liquid';});
reject('analytic','request id',r=>{r.requestId='x';});
reject('analytic','vertex normalization',r=>{r.triangles[0].phases[0].composition['1']+=.01;});
reject('analytic','two vertices',r=>{r.triangles[0].phases.pop();});
reject('analytic','failed certificate',r=>{r.triangles[0].certificate.status='fail';});
reject('analytic','residual',r=>{r.triangles[0].certificate.residuals[0].value=1;});
reject('analytic','unnamed branch end',r=>{r.triangles[0].sides[0].branchEnds=[];});
reject('analytic','end on another side',r=>{const s=r.triangles[0].sides;[s[0].branchEnds,s[1].branchEnds]=[s[1].branchEnds,s[0].branchEnds];});
reject('analytic','missing triangle',r=>{r.triangles=[];});
reject('analytic','duplicate triangle',r=>{r.triangles.push(r.triangles[0]);});
for(const o of [[0,2,1],[1,2,0]])reject('uncertified','the same triangle in another order',r=>{const t=structuredClone(r.uncertifiedTriangles[0]);t.id='lll-u2';t.phases=o.map((k,i)=>({...t.phases[k],id:`liquid-${i+1}`}));r.uncertifiedTriangles.push(t);});
reject('analytic','a branch end beyond the contract distance',r=>{r.triangles[0].sides[0].branchEnds[0].distance=1e-3;});
reject('analytic','a false distance within the contract',r=>{r.triangles[0].sides[0].branchEnds[0].distance+=1e-6;});
reject('analytic','status',r=>{r.status='no_coexistence';});
reject('uncertified','uncertified as equilibrium',r=>{r.triangles=r.uncertifiedTriangles;r.uncertifiedTriangles=[];});
reject('uncertified','certificate relabelled',r=>{r.uncertifiedTriangles[0].certificate.status='pass';});
reject('real','missing list',r=>{delete r.uncertifiedTriangles;});
reject('rejected','no diagnostic',r=>{r.diagnostics=[];});
// The two-liquid reader does not accept a branch that ends on a triangle.
{const c=find('analytic'),r={...structuredClone(c.response),operation:'ternary_liquid_liquid'};assert.throws(()=>two.readTernaryLiquidLiquid(r,c.request),/end reference/);checks++;}
console.log(`verify_three_liquid_diagrams: ${checks} checks passed`);
