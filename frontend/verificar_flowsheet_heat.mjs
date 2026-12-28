// Heat connections (optional `heat` key of a rage.flowsheet v1 connection): the TS readers give the verdicts, codes and
// paths of the Python readers and read the actual dynamic and steady publications.
// Producer: python -m pytest -q tests/test_flowsheet_heat.py (writes .tmp/flowsheet_heat/). A missing file is a failure.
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
const heatDir=path.join(root,'.tmp/flowsheet_heat'),heat={rejections:0,results:0};
const {leerModeloComun}=load(path.join(here,'motores/modelo/lector'));
const F=load(path.join(here,'motores/modelo/flowsheet'));
let checks=0;
const readHeat=name=>JSON.parse(fs.readFileSync(path.join(heatDir,name),'utf8'));
leerModeloComun(readHeat('accepted.json').base);checks++;
for(const row of readHeat('rejections.json')){
  let error;try{leerModeloComun(row.model);}catch(e){error=e;}
  assert.ok(error instanceof F.FlowsheetError,`heat ${row.name}: expected FlowsheetError, got ${error}`);
  assert.equal(error.code,row.code,'heat '+row.name);assert.equal(error.path,row.path,'heat '+row.name);checks++;heat.rejections++;
}
for(const name of ['dynamic-result.json','steady-result.json']){
  const live=readHeat(name);heat.results++;
  const {compilation}=F.readFlowsheetResult(live.result,live.selection);checks++;
  assert.equal(compilation.version,2);assert.equal(compilation.heatCouplings.length,1);checks++;
  for(const mutate of [r=>r.procedencia.flowsheetCompilation.heatCouplings[0].law.endpoint='from',
    r=>r.procedencia.flowsheetCompilation.heatCouplings[0].connectionId='other',r=>r.procedencia.flowsheetCompilation.heatCouplings[0].identity='approximate',
    r=>r.procedencia.flowsheetCompilation.heatCouplings=[],r=>delete r.procedencia.flowsheetCompilation.heatCouplings,r=>r.procedencia.flowsheetCompilation.connections[0].kind='material',r=>delete r.procedencia.flowsheetCompilation.connections[0].kind]){
    const bad=structuredClone(live.result);mutate(bad);assert.throws(()=>F.readFlowsheetResult(bad,live.selection));checks++;
  }
}
assert.ok(heat.rejections>0&&heat.results===2);
console.log(JSON.stringify({checks,...heat,scope:'rage.flowsheet v1 heat connections: Python/TS rejection parity and actual dynamic and steady publications'}));
