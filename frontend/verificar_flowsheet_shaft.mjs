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
  if(fs.existsSync(file)&&fs.statSync(file).isDirectory())file=path.join(file,'index');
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
// The pages of the product, rendered from the published results. Only the list of stored models is replaced.
globalThis.localStorage={getItem:()=>null,setItem(){}};globalThis.window={dispatchEvent:()=>true};
const stored={models:[]},hook=path.join(here,'app/motor/useHojasMotor.ts');cache.set(hook,{exports:{useHojasMotor:()=>stored.models}});
const React=require('react'),{renderToStaticMarkup}=require('react-dom/server');
const {nuevaHoja}=load(path.join(here,'app/motor/hojasMotor')),{firmaHoja}=load(path.join(here,'app/motor/modeloHojaMotor')),life=load(path.join(here,'app/models/flowsheetLifecycle'));
const Results=load(path.join(here,'app/motor/ResultadosHoja')).default,Panel=load(path.join(here,'app/models/CompilationPanel')).default,{SteadyRoot}=load(path.join(here,'app/motor/PublishedNotice'));
const text=element=>renderToStaticMarkup(element).replaceAll('&#x27;',"'").replaceAll('&quot;','"').replaceAll('&gt;','>').replaceAll('&lt;','<').replaceAll('&amp;','&');
const FIXED='global uniqueness and dynamic stability are not proved',pages={};
for(const name of ['steady-result.json','unstable-result.json','brake-result.json']){
  const live=read(name),sheet={...nuevaHoja(live.model.nombre),id:live.model.id,commonModel:live.model};
  const model=life.applyFlowsheet(sheet,live.result.procedencia.flowsheetCompilation),signature=firmaHoja(model);
  stored.models=[{...model,resultado:life.flowsheetResult(model,live.result,signature),resultadoRef:undefined}];
  const page=text(React.createElement(Results,{id:model.id})),panel=text(React.createElement(Panel,{id:model.id}));pages[name]=page;
  let notices=0;
  for(const {instanceId,dynamicReport:{derivedExecution:d}} of live.result.procedencia.flowsheetCompilation.stages)for(const row of [...d.contactPowers??[],...d.shaftTorques??[],...d.flowLaws??[]]){
    for(const html of [page,panel])assert.ok(html.includes(`<strong>Notice for ${instanceId}</strong> · ${row.message}`),`${name}: ${row.message}`);
    notices++;checks++;
  }
  assert.ok(notices,name);
  // A selection saved without its notices says so; a damaged one is refused.
  const old=structuredClone(model);delete old.flowsheetSelection.notices;stored.models=[old];
  assert.ok(text(React.createElement(Panel,{id:model.id})).includes('prepared before its notices were stored'));
  old.flowsheetSelection.notices=[{instanceId:'M'}];assert.throws(()=>life.currentFlowsheet(old),/Invalid saved flowsheet selection/);checks+=2;
}
const drive=read('brake-result.json').result.procedencia.flowsheetCompilation.stages.find(stage=>stage.dynamicReport.derivedExecution.shaftTorques?.[0].factor===-1);
assert.ok(drive&&pages['brake-result.json'].includes(`Notice for ${drive.instanceId}</strong> · ${drive.dynamicReport.derivedExecution.shaftTorques[0].message}`));checks++;
const stable=pages['steady-result.json'],unstable=pages['unstable-result.json'];
assert.match(stable,/role="note"><span><strong>Linearly stable steady point<\/strong> · Instance P, [^·]+ · Largest growth rate: -0\.155/);
assert.match(unstable,/role="alert"><span><strong>Unstable steady point<\/strong> · Instance M, Omega · Largest growth rate: 0\.111/);
assert.ok(unstable.includes('mainly of Omega in M, grows at the rate 0.111111 1/s'));
for(const page of [stable,unstable])assert.ok(!page.includes(FIXED)&&page.includes('global uniqueness is not proved'));
assert.ok(!pages['brake-result.json'].includes('steady root'));checks+=5;
// One document publishes only the sentence; without any verdict the fixed text stays.
const single=read('unstable-document-result.json').result,rendered=result=>text(React.createElement(SteadyRoot,{result}));
assert.match(rendered(single),/role="alert"><span><strong>Unstable steady point<\/strong> · This steady point is unstable: .* 1\/s, so a dynamic run leaves it\. Another initial speed can lead to a stable steady point\.<\/span>/);
const scoped=scope=>{const copy=structuredClone(single);copy.procedencia.steadyDiagnostics.scope=scope;return rendered(copy);};
assert.ok(scoped('x. This steady point is linearly stable: the slowest. Other steady points are not excluded. No physical certificate.').includes('role="note"><span><strong>Linearly stable'));
assert.ok(scoped('x. The linear stability of this steady point is not decided: the largest. No physical certificate.').includes('role="alert"><span><strong>Stability not decided'));
assert.ok(scoped('x. No dynamic stability or physical certificate.').includes(FIXED));
const without=read('steady-result.json').result;delete without.procedencia.networkEvidence.numerical.solver.stability;assert.ok(rendered(without).includes(FIXED));checks+=5;
assert.ok(rejections&&results===5&&torques===6,'Empty producer file');
console.log(JSON.stringify({checks,rejections,results,scope:'flowsheet shaft connections: Python/TS reader parity, actual publications and rendered pages'}));
