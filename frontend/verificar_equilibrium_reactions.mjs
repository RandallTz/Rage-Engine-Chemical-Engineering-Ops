// Headless production readers and existing Model presentation, no science here.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
import ts from 'typescript';
const here=path.dirname(fileURLToPath(import.meta.url)),require=createRequire(import.meta.url),cache=new Map();
function load(file){
  if(!path.extname(file))file+=fs.existsSync(file+'.ts')?'.ts':'.tsx';
  if(file.endsWith('.css'))return {default:{}};
  if(cache.has(file))return cache.get(file).exports;
  const module={exports:{}};cache.set(file,module);
  const code=ts.transpileModule(fs.readFileSync(file,'utf8'),{fileName:file,compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX,esModuleInterop:true}}).outputText;
  new Function('module','exports','require','process',code)(module,module.exports,id=>id.startsWith('.')?load(path.resolve(path.dirname(file),id)):require(id),process);
  return module.exports;
}
const model=JSON.parse(fs.readFileSync(path.join(here,'../.tmp/f5-equilibrium-model.json'),'utf8'));
const result=JSON.parse(fs.readFileSync(path.join(here,'../.tmp/f5-equilibrium-result.json'),'utf8'));
const {leerModeloComun}=load(path.join(here,'motores/modelo/lector'));
const {leerResultados}=load(path.join(here,'motores/resultados/lector'));
const {readCompilationReport}=load(path.join(here,'motores/modelo/compilation'));
const {readEquationWorkbench}=load(path.join(here,'app/models/equationWorkbench'));
let checks=0;
assert.deepEqual(leerModeloComun(model),model);checks++;
assert.deepEqual(leerResultados(result),result);checks++;
readCompilationReport(result.procedencia.compilation);checks++;
readEquationWorkbench(model.motores.equationWorkbench);checks++;
// F1 repair: one recorded thermodynamic constitutive mu_i relation per species,
// placed in the existing Thermodynamics panel by its family.
const {panelDeEcuacion}=load(path.join(here,'app/motor/ubicacionEcuaciones'));
const potentials=model.motores.equationWorkbench.operations.filter(op=>op.kind==='declare_relation'&&op.relationKind==='constitutive'&&op.family==='thermodynamics');
assert.equal(potentials.length,model.motores.equilibriumReactions.volumes.gas.species.length);checks++;
for(const op of potentials){assert.equal(panelDeEcuacion({id:'operation',familia:op.family}),'termodinamica');assert.ok(op.right.includes('log('));checks++;}
const mutations=[
  r=>r.extra=true,r=>r.version=2,r=>r.volumes.gas.extra=true,
  r=>r.volumes.gas.species.reverse(),r=>r.volumes.gas.phaseId='solid',
  r=>r.volumes.gas.anchor='none',r=>r.volumes.gas.standardState='custom',
  r=>r.volumes.gas.amountIds.pop(),r=>r.volumes.gas.extentIds=[],
  ...['1/0','01','-01','1/01','-0','1٣','1/٣','１'].map(value=>r=>r.volumes.gas.reactions[0].stoichiometry[0]=value),
  r=>r.volumes.gas.reactions.push(structuredClone(r.volumes.gas.reactions[0])),
];
for(const mutate of mutations){const bad=structuredClone(model);mutate(bad.motores.equilibriumReactions);assert.throws(()=>leerModeloComun(bad));checks++;}
// F5 item 3: optional feed temperatures of coupled regions, version 4 only, bound to existing data.
{const {readDerivedExecution}=load(path.join(here,'motores/modelo/derivedExecution')),selection=model.motores.derivedExecution,datum=Object.keys(model.datos)[0];
  const read=change=>{const next=structuredClone(selection);change(next);return readDerivedExecution(next,model.datos);};
  assert.deepEqual(read(s=>s.feedTemperatures={gas:datum}).feedTemperatures,{gas:datum});checks++;
  for(const value of [{},{gas:'unknownDatum'},{gas:340},[datum]]){assert.throws(()=>read(s=>s.feedTemperatures=value));checks++;}
  assert.throws(()=>read(s=>{s.version=3;delete s.dae;s.feedTemperatures={gas:datum};}),/version 4 only/);checks++;}
// The coupled run of tests/test_f5_feed_temperature.py: thermal DAE evidence and the disclosed feed inventory.
{const run=JSON.parse(fs.readFileSync(path.join(here,'../.tmp/f5-feed-temperature-result.json'),'utf8')),report=run.procedencia.compilation;
  assert.deepEqual(leerResultados(run),run);checks++;
  assert.deepEqual(readCompilationReport(structuredClone(report)),report);checks++;
  for(const mutate of [d=>delete d.feedInitialization,d=>d.feedInitialization=[],d=>d.feedInitialization.push(d.feedInitialization[0]),d=>d.feedInitialization[0].extra=1,
    d=>d.feedInitialization[0].volumeId='other',d=>d.feedInitialization[0].temperatureDataId='other',d=>d.feedInitialization[0].premise='',d=>d.feedInitialization[0].initialEnergySI=null,
    d=>d.feedInitialization[0].referenceInventory=[],d=>d.feedInitialization[0].referenceInventory[0].amountSI=-1,d=>delete d.selection.feedTemperatures,
    d=>delete d.dae.temperatureBox,d=>{delete d.dae.temperatureBox;delete d.dae.heatCapacityBounds;},d=>d.feedInitialization[0].rigidVolumeSI=1,d=>d.dae.heatCapacityBounds=[0,1],d=>d.dae.temperatureBox=[2,1],d=>d.dae.extra=1]){
    const bad=structuredClone(report);mutate(bad.derivedExecution);assert.throws(()=>readCompilationReport(bad));checks++;}}
// The feed premise is visible in the existing summary, not inside its closed provenance section.
{const run=JSON.parse(fs.readFileSync(path.join(here,'../.tmp/f5-feed-temperature-result.json'),'utf8')),React=require('react'),{renderToStaticMarkup}=require('react-dom/server');
  const Summary=load(path.join(here,'app/models/CompilationSummary')).default,html=renderToStaticMarkup(React.createElement(Summary,{report:run.procedencia.compilation}));
  const at=html.indexOf('taken as the actual feed'),before=html.slice(0,at);
  assert.ok(at>0&&before.split('<details').length===before.split('</details>').length);checks++;
  assert.ok(html.includes('64-19-7: 1 mol'));checks++;}
// Solve panel: leaving version 4 drops the keys that only version 4 admits.
{const {readDerivedExecution}=load(path.join(here,'motores/modelo/derivedExecution')),text=fs.readFileSync(path.join(here,'app/models/DerivedExecution.tsx'),'utf8');
  const body=/aria-label="Algebraic method" value=\{draft\.version\} onChange=\{event=>\{const version=[^;]*;(.*?)setDraft\(next\);/.exec(text)[1];
  const change=(draft,version)=>new Function('draft','version',ts.transpileModule(body,{compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText+';return next;')(draft,version);
  const draft={...structuredClone(model.motores.derivedExecution),feedTemperatures:{gas:Object.keys(model.datos)[0]}};
  for(const version of [1,2,3,5]){const next=change(structuredClone(draft),version);assert.ok(!('feedTemperatures' in next)&&!('dae' in next));checks++;}
  assert.deepEqual(change(structuredClone(draft),4).feedTemperatures,draft.feedTemperatures);checks++;
  assert.equal(readDerivedExecution(change(structuredClone(draft),3),model.datos).version,3);checks++;}
// F5 item 4: the rigid run of tests/test_f5_rigid_region.py (U(0) at fixed volume, pressure interval of the certificate).
{const run=JSON.parse(fs.readFileSync(path.join(here,'../.tmp/f5-rigid-region-result.json'),'utf8')),report=run.procedencia.compilation,React=require('react'),{renderToStaticMarkup}=require('react-dom/server');
  assert.deepEqual(leerResultados(run),run);checks++;
  assert.deepEqual(readCompilationReport(structuredClone(report)),report);checks++;
  for(const mutate of [d=>delete d.dae.pressureBox,d=>d.dae.pressureBox=[2,1],d=>d.dae.pressureBox=[0,1],d=>d.feedInitialization[0].rigidVolumeSI=0,d=>d.feedInitialization[0].rigidVolumeSI=null,
    d=>delete d.feedInitialization[0].rigidVolumeSI,d=>{for(const k of ['pressureBox','temperatureBox','heatCapacityBounds'])delete d.dae[k];},d=>delete d.dae.temperatureBox,
    d=>d.thermodynamicClosures[0].specification='PH']){const bad=structuredClone(report);mutate(bad.derivedExecution);assert.throws(()=>readCompilationReport(bad));checks++;}
  const Summary=load(path.join(here,'app/models/CompilationSummary')).default,html=renderToStaticMarkup(React.createElement(Summary,{report}));
  assert.ok(html.includes('U(0) = ')&&html.includes('rigid volume 4 m³')&&!html.includes('H(0) = '));checks++;
  // The Solve field binds and clears the selection key; only coupled package regions are offered.
  const {feedRegions,bindFeedTemperature}=load(path.join(here,'app/models/derivedSelection')),draft=report.derivedExecution.selection;
  const cleared=bindFeedTemperature(draft,'gas','');assert.ok(!('feedTemperatures' in cleared)&&draft.feedTemperatures.gas);checks++;
  assert.deepEqual(bindFeedTemperature(cleared,'gas',draft.feedTemperatures.gas),draft);checks++;
  const volumes=['gas','other'].map(id=>({id,termodinamica:{tipo:'equilibrio'}})),motores={equilibriumReactions:{volumes:{gas:{}}}};
  assert.deepEqual(feedRegions({volumenes:volumes,motores},{}),['gas']);checks++;
  assert.deepEqual(feedRegions({volumenes:[{id:'gas',termodinamica:{tipo:'supuesto'}}],motores},{}),[]);checks++;
  assert.deepEqual(feedRegions({volumenes:volumes,motores:{}},{other:'datum'}),['other']);checks++;
  assert.ok(fs.readFileSync(path.join(here,'app/models/DerivedExecution.tsx'),'utf8').includes('draft.version===4&&feedTemperatures()'));checks++;
  // The field shows the located cause, not the placeholder of a lowering without draft inspection.
  const {rejectedAssessment}=load(path.join(here,'motores/modelo/assessment')),sourceSignature='a'.repeat(64),placeholder={code:'STRUCTURE_NOT_EVALUATED',path:'motores',message:'placeholder'},cause={code:'reaction_feed_temperature_competing',path:'motores.derivedExecution.feedTemperatures.gas',message:'cause'};
  const verdict=(kind,status,diagnostics)=>({kind,status,code:kind.toUpperCase()+'_'+status.toUpperCase(),sourceSignature,scope:{},diagnostics});
  const assessed=initialization=>({format:'rage.model-assessment',version:1,modelId:'m',sourceSignature,inspection:{variables:[],equations:[],scope:'not inspected'},
    structure:verdict('structure','not_evaluated',[placeholder]),initialization,certification:verdict('certification','not_evaluated',[])});
  assert.equal(rejectedAssessment(assessed(verdict('initialization','unsupported',[cause]))).message,'cause');checks++;
  assert.equal(rejectedAssessment(assessed(verdict('initialization','not_evaluated',[]))).message,'placeholder');checks++;}
// Rigid Peng-Robinson regions, vapour and liquid, of tests/test_f5_rigid_eos.py: the same readers and evidence.
for(const kind of ['vapor','liquido']){const run=JSON.parse(fs.readFileSync(path.join(here,'../.tmp/f5-rigid-eos-'+kind+'-result.json'),'utf8')),report=run.procedencia.compilation;
  assert.deepEqual(leerResultados(run),run);checks++;
  assert.deepEqual(readCompilationReport(structuredClone(report)),report);checks++;
  assert.ok(report.derivedExecution.dae.pressureBox[0]>0&&/^operation\.\d+$/.test(report.derivedExecution.thermodynamicClosures[0].pressureRelationId));checks++;}
// The same region with P = n R T/V deduced by recorded operations (state_derivative with an explicit held set).
{const run=JSON.parse(fs.readFileSync(path.join(here,'../.tmp/f5-rigid-pressure-result.json'),'utf8')),report=run.procedencia.compilation,React=require('react'),{renderToStaticMarkup}=require('react-dom/server');
  assert.deepEqual(leerResultados(run),run);checks++;
  assert.ok(/^operation\.\d+$/.test(report.derivedExecution.thermodynamicClosures[0].pressureRelationId));checks++;
  const Summary=load(path.join(here,'app/models/CompilationSummary')).default,html=renderToStaticMarkup(React.createElement(Summary,{report}));
  assert.ok(html.includes('pressure deduced in '+report.derivedExecution.thermodynamicClosures[0].pressureRelationId));checks++;
  const {readThermodynamicClosures}=load(path.join(here,'motores/modelo/thermodynamicClosureContract'));
  for(const mutate of [c=>c.pressureRelationId='',c=>c.pressureRelationId=1,c=>c.pressureRelationId=null,c=>c.specification='PH',c=>c.mode='equilibrium',c=>delete c.source]){const bad=structuredClone(report.derivedExecution.thermodynamicClosures);mutate(bad[0]);assert.throws(()=>readThermodynamicClosures(bad));checks++;}
  const history=op=>({format:'rage.equation-workbench',version:1,operations:[op],cursor:1}),row={kind:'state_derivative',family:'thermodynamics',sources:['a'],symbol:'x1',held:['x2'],reason:'r'};
  for(const good of [row,{...row,held:[]}]){readEquationWorkbench(history(good));checks++;}
  const {held,reason,...bare}=row;
  for(const bad of [{...bare,reason},{...bare,held},{...row,held:['x2','x2']},{...row,held:[1]},{...row,held:'x2'},{...row,sources:['a','b']},{...row,kind:'differentiate'}]){assert.throws(()=>readEquationWorkbench(history(bad)));checks++;}
  // The premise is an identity in the state coordinates; a result without its proof intervals says what to do.
  assert.ok(report.derivedExecution.proofConditions.some(row=>row.kind==='state_identity'&&row.latex.includes('HoldsForState')));checks++;
  {const bad=structuredClone(report);bad.derivedExecution.proofConditions[0].kind='identity';assert.throws(()=>readCompilationReport(bad));checks++;}
  for(const key of ['pressureBox','temperatureBox','heatCapacityBounds']){const old=structuredClone(report);delete old.derivedExecution.dae[key];assert.throws(()=>readCompilationReport(old),/This saved result lacks its proof intervals\. Run the model again\./);checks++;}
  const controls=fs.readFileSync(path.join(here,'app/models/EquationWorkbenchPanel.tsx'),'utf8');
  // Held quantities come from the selected equation, as Python names them, and a new operation or variable clears them.
  assert.ok(controls.includes('stateQuantityIds')&&controls.includes('setKind(value);setHeld([])')&&controls.includes('setSymbol(e.target.value);setHeld([])'));checks++;
  assert.ok(controls.includes('Partial derivative at held quantities')&&controls.includes('they are not constant in time'));checks++;}
const malformed=structuredClone(model.motores.equationWorkbench);
delete malformed.operations.find(op=>op.kind==='state_variation').reason;
assert.throws(()=>readEquationWorkbench(malformed));checks++;
const React=require('react'),{renderToStaticMarkup}=require('react-dom/server');
const Controls=load(path.join(here,'app/models/ReactionControls')).default;
const html=renderToStaticMarkup(React.createElement(Controls,{model:{commonModel:model}}));
for(const label of ['Equilibrium reaction constraints','Formation anchor:','ideal_gas_P0','no additional reaction heat','Whole-domain certification']){assert.ok(html.includes(label));checks++;}
const panel=fs.readFileSync(path.join(here,'app/models/EquationWorkbenchPanel.tsx'),'utf8');
assert.ok(panel.includes('Impose a virtual state variation'));checks++;
console.log(`F5-C1: ${checks} production-reader and shared-presentation checks passed.`);
