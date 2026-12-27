// Work connections (optional `work` key of a rage.flowsheet v1 connection) and the common-reader findings of the same item:
// the TS readers give the verdicts, codes and paths of the Python readers and read the actual publications.
// Producer: python -m pytest -q tests/test_flowsheet_work.py (writes .tmp/flowsheet_work/). A missing file is a failure.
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
const workDir=path.join(root,'.tmp/flowsheet_work'),work={rejections:0,templates:0,results:0};
const {leerModeloComun}=load(path.join(here,'motores/modelo/lector'));
const F=load(path.join(here,'motores/modelo/flowsheet'));
let checks=0;
const readWork=name=>JSON.parse(fs.readFileSync(path.join(workDir,name),'utf8'));
leerModeloComun(readWork('accepted.json').base);checks++;
for(const row of readWork('rejections.json')){
  let error;try{leerModeloComun(row.model);}catch(e){error=e;}
  assert.ok(error instanceof F.FlowsheetError,`work ${row.name}: expected FlowsheetError, got ${error}`);
  assert.equal(error.code,row.code,'work '+row.name);assert.equal(error.path,row.path,'work '+row.name);checks++;work.rejections++;
}
// Boolean balance flags and prescribed-flow coverage on standalone templates: same verdict, same place.
for(const row of readWork('template-cases.json')){
  let error;try{leerModeloComun(row.model);}catch(e){error=e;}
  if(row.path===null)assert.equal(error,undefined,`template ${row.name}: ${error}`);
  else assert.ok(error&&String(error.message).startsWith(row.path+':'),`template ${row.name}: expected ${row.path}, got ${error}`);
  checks++;work.templates++;
}
for(const name of ['dynamic-result.json','steady-result.json']){
  const live=readWork(name);work.results++;
  const {compilation}=F.readFlowsheetResult(live.result,live.selection);checks++;
  assert.equal(compilation.version,2);assert.equal(compilation.workCouplings.length,1);assert.deepEqual(compilation.heatCouplings,[]);checks++;
  // The client does not recompute the fingerprint, so each mutation is refused by its structural rule.
  for(const mutate of [r=>delete r.workCouplings,r=>r.workCouplings=[],r=>r.workCouplings=null,r=>r.connections[0].kind='material',r=>r.connections[0].kind='heat',
    r=>r.connections[0].recycle=true,r=>r.workCouplings[0].connectionId=['coupling'],r=>r.workCouplings.push(structuredClone(r.workCouplings[0])),
    r=>r.workCouplings[0].identity='approximate',r=>r.workCouplings[0].law.endpoint='from',r=>delete r.workCouplings[0].prescribed.replacedDatum]){
    const bad=structuredClone(live.result.procedencia.flowsheetCompilation);mutate(bad);
    assert.throws(()=>F.readFlowsheetCompilation(bad),F.FlowsheetError,String(mutate));checks++;
  }
}
assert.ok(work.rejections&&work.templates&&work.results===2,'Empty producer file');
console.log(JSON.stringify({checks,...work,scope:'flowsheet work connections and prescribed-flow coverage: Python/TS reader parity and actual publications'}));
