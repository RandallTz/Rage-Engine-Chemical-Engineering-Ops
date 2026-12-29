// Results lists the smallest margin to each recorded limit; a steady rejection names its limit and its equipment (finding RE-2).
// Producer: python -m pytest -q tests/test_domain_margins.py (writes .tmp/domain-margins/). A missing file is a failure.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
import ts from 'typescript';
const here=path.dirname(fileURLToPath(import.meta.url)),root=path.dirname(here),require=createRequire(import.meta.url),cache=new Map();
function load(file){
  if(!path.extname(file))file+=fs.existsSync(file+'.ts')?'.ts':'.tsx';
  if(file.endsWith('.json'))return {default:JSON.parse(fs.readFileSync(file,'utf8'))};
  if(file.endsWith('.css'))return {default:{}};
  if(cache.has(file))return cache.get(file).exports;
  const loadedModule={exports:{}};cache.set(file,loadedModule);
  const code=ts.transpileModule(fs.readFileSync(file,'utf8'),{fileName:file,compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX,esModuleInterop:true}}).outputText;
  new Function('module','exports','require',code)(loadedModule,loadedModule.exports,id=>id.startsWith('.')?load(path.resolve(path.dirname(file),id)):require(id));return loadedModule.exports;
}
const directory=path.join(root,'.tmp/domain-margins'),read=name=>JSON.parse(fs.readFileSync(path.join(directory,name+'.json'),'utf8'));
const {leerResultados}=load(path.join(here,'motores/resultados/lector'));
const F=load(path.join(here,'motores/modelo/flowsheet'));
const React=require('react'),{renderToStaticMarkup}=require('react-dom/server');
const Margins=load(path.join(here,'app/motor/ResultDomainMargins')).default;
let checks=0;
const check=(value,message)=>{assert.ok(value,message);checks++;};
const render=result=>renderToStaticMarkup(React.createElement(Margins,{result}));
const dynamic=leerResultados(read('dynamic')),stopped=leerResultados(read('stopped')),steady=leerResultados(read('steady'));
for(const [name,result] of Object.entries({dynamic,stopped,steady})){
  const {rows,notEnforced}=result.procedencia.domainMargins,html=render(result);
  check(html.includes(`${rows.length} enforced`)&&rows.every(row=>html.includes(row.equationId)),name+': every enforced limit is listed');
  check((html.match(/<tr>/g)??[]).length===rows.length+new Set(rows.map(row=>row.dependsOn)).size,name+': one row per limit');
  check(html.includes('Not enforced')===(notEnforced.length>0),name+': premises outside the calculation are separate');
}
check(render(dynamic).includes('4 kg/m^3')&&render(dynamic).includes('At time'),'A dynamic margin shows its limit, unit and time');
check(!render(steady).includes('At time')&&render(steady).includes('370 K')&&render(steady).includes('Limits on input data'),'A steady margin has no time');
const stored=structuredClone(read('dynamic'));delete stored.procedencia.domainMargins;
check(render(leerResultados(stored))==='','A result stored before the margins existed still opens and shows no table');
for(const mode of ['steady','dynamic']){
  const live=read('flowsheet-'+mode),{result}=F.readFlowsheetResult(live.result,live.selection),html=render(result);
  check(html.includes('<td>B</td>')&&html.includes('<td>M</td>')&&html.includes('373 K')&&html.includes('Not enforced'),mode+': the table names each equipment');
}
const {ModelDiagnosticError}=load(path.join(here,'motores/modelo/assessment')),detail=read('rejection');
const Text=load(path.join(here,'app/models/AssessmentText')).default;
const rejection=renderToStaticMarkup(React.createElement(Text,{error:new ModelDiagnosticError(detail.message,422,detail)}));
check(rejection.includes('Instance B: Recorded domain limit violated')&&rejection.includes(detail.diagnostics[0].equationId),'Solve names the instance, the limit and the equation of a steady rejection');
const alterations={
  version:d=>{d.version=2;},scope:d=>{delete d.scope;},negative:d=>{d.rows[0].margin=-1;},extra:d=>{d.rows[0].extra=1;},time:d=>{d.rows[0].time=.123;},
  noTime:d=>{delete d.rows[0].time;},stage:d=>{d.rows[0].stage=1;},side:d=>{d.rows[0].side='left';},text:d=>{d.rows[0].quantity='';},depends:d=>{d.rows[0].dependsOn='maybe';},
  reason:d=>{d.notEnforced.push({equationId:'a',condition:'b',reason:'other'});}};
for(const [name,change] of Object.entries(alterations)){const value=structuredClone(read('dynamic'));change(value.procedencia.domainMargins);assert.throws(()=>leerResultados(value),undefined,name);checks++;}
const missing=structuredClone(read('stopped')),{stop}=missing.procedencia;
missing.procedencia.domainMargins.rows=missing.procedencia.domainMargins.rows.filter(row=>row.equationId!==stop.equationId||row.side!==stop.side);
assert.throws(()=>leerResultados(missing));checks++;
console.log(JSON.stringify({checks,scope:'Margins to recorded limits and steady rejections: Python publications, TypeScript readers and Results text'}));
