// Shaft connections (a work connection between two ports that exchange speed and torque): the TS readers give the
// verdicts, codes and paths of the Python readers and read the actual publications.
// Producer: python -m pytest -q tests/test_shaft_connections.py (writes .tmp/shaft_connections/). A missing file is a failure.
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
const {leerModeloComun}=load(path.join(here,'motores/modelo/lector')),F=load(path.join(here,'motores/modelo/flowsheet')),{readCompilationReport}=load(path.join(here,'motores/modelo/compilation'));
const read=name=>JSON.parse(fs.readFileSync(path.join(root,'.tmp/shaft_connections',name),'utf8'));
let checks=0,rejections=0,results=0,torques=0;
for(const model of read('accepted.json')){leerModeloComun(model);checks++;}
for(const row of read('rejections.json')){
  let error;try{leerModeloComun(row.model);}catch(e){error=e;}
  assert.ok(error instanceof F.FlowsheetError,`shaft ${row.name}: expected FlowsheetError, got ${error}`);
  assert.deepEqual([error.code,error.path],[row.code,row.path],'shaft '+row.name);checks++;rejections++;
}
for(const [name,shafts] of [['dynamic-result.json',1],['steady-result.json',1],['brake-result.json',3],['exposed-result.json',0],['unstable-result.json',1]]){
  const live=read(name),{compilation}=F.readFlowsheetResult(live.result,live.selection);results++;checks++;
  assert.equal((compilation.shaftCouplings??[]).length,shafts,name);assert.ok(!('workCouplings' in compilation));
  // Each stage report is a real compilation: the workspace reader admits it with its shaft-torque notices.
  for(const {dynamicReport,steadyReport} of live.result.procedencia.flowsheetCompilation.stages){
    readCompilationReport(dynamicReport);if(steadyReport)readCompilationReport(steadyReport);checks++;
    const rows=dynamicReport.derivedExecution.shaftTorques;if(!rows)continue;torques+=rows.length;
    for(const mutate of [r=>r.factor=2,r=>r.torque=null,r=>r.code='flow_law_range',r=>delete r.message]){
      const bad=structuredClone(dynamicReport);mutate(bad.derivedExecution.shaftTorques[0]);
      assert.throws(()=>readCompilationReport(bad),/derived execution report/,String(mutate));checks++;
    }
  }
  if(name==='exposed-result.json'){
    const ports=live.result.indexedNetwork.endPorts.filter(p=>p.kind==='work');
    assert.deepEqual(ports.map(p=>Object.keys(p.variables).sort()),[['power','speed','torque'],['power','speed','torque']]);checks++;
    const bad=structuredClone(live.result);delete bad.indexedNetwork.endPorts.find(p=>p.kind==='work').variables.torque;
    assert.throws(()=>F.readFlowsheetResult(bad,live.selection));checks++;
  }
  if(!shafts)continue;
  // The client does not recompute the fingerprint, so each mutation is refused by its structural rule.
  for(const mutate of [r=>delete r.shaftCouplings,r=>r.shaftCouplings=[],r=>r.shaftCouplings=null,r=>r.workCouplings=[],r=>{r.workCouplings=r.shaftCouplings;delete r.shaftCouplings;},
    r=>r.shaftCouplings.push(structuredClone(r.shaftCouplings[0])),r=>r.shaftCouplings[0].identity='equal_and_opposite',r=>r.shaftCouplings[0].law.endpoint=r.shaftCouplings[0].rotor.endpoint,
    r=>delete r.shaftCouplings[0].rotor.speed,r=>r.shaftCouplings[0].powerDeclared='1']){
    const bad=structuredClone(live.result.procedencia.flowsheetCompilation);mutate(bad);
    assert.throws(()=>F.readFlowsheetCompilation(bad),F.FlowsheetError,String(mutate));checks++;
  }
}
assert.ok(rejections&&results===5&&torques===6,'Empty producer file');
console.log(JSON.stringify({checks,rejections,results,scope:'flowsheet shaft connections: Python/TS reader parity and actual publications'}));
