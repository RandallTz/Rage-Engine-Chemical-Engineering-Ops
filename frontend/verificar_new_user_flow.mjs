// U1 usability regressions found by walking the product as a new user (roadmap U1, 27 December 2026).
// 1. A model authored before Solve has data keeps its equation graph: no reference to an absent datum.
// 2. Server requirements reach the reader in English and say what to do next.
// 3. A draft shows plain sentences; codes and original messages stay under Technical details.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
import {spawnSync} from 'node:child_process';
import ts from 'typescript';
const here=path.dirname(fileURLToPath(import.meta.url)),root=path.dirname(here),require=createRequire(import.meta.url),cache=new Map();
function load(file){
  if(!path.extname(file))file+=fs.existsSync(file+'.ts')?'.ts':'.tsx';
  if(file.endsWith('.css'))return {__esModule:true,default:new Proxy({},{get:(_,key)=>String(key)})};
  if(file.endsWith('.json'))return {default:JSON.parse(fs.readFileSync(file,'utf8'))};
  if(cache.has(file))return cache.get(file).exports;
  const loadedModule={exports:{}};cache.set(file,loadedModule);
  const code=ts.transpileModule(fs.readFileSync(file,'utf8'),{fileName:file,compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX,esModuleInterop:true}}).outputText;
  new Function('module','exports','require','process',code)(loadedModule,loadedModule.exports,id=>id.startsWith('.')?load(path.resolve(path.dirname(file),id)):require(id),process);
  return loadedModule.exports;
}
let checks=0;const ok=(value,message)=>{assert.ok(value,message);checks++;};
const app=name=>load(path.join(here,'app',name));
const {nuevaHoja}=app('motor/hojasMotor'),{recorridoMateria}=app('motor/recorridoMateria'),{equationSource,modelRequest}=app('models/modelRequest');
const {iniciarEnsamblaje,agregarVolumen}=app('motor/ensamblajeMateria');

// The states a blank model goes through in Model, before any value is typed in Solve.
const step=(model,titulo,cambios)=>({...model,historial:recorridoMateria(model.historial,{tipo:'cambiar',titulo,cambios})});
const blank={...nuevaHoja('New user'),id:'new-user'};
const water={id:1,nombre:'Water',simbolo:'A'},ethanol={id:2,nombre:'Ethanol',simbolo:'B'};
const component=step(blank,'Add component: Water',{componentes:[water]});
const total=step(component,'Use total form',{vista:'cantidad'});
const energy={...total,balances:{materia:true,energia:true,momento:false}};
const binary=step(total,'Add component: Ethanol',{componentes:[water,ethanol]});
const started=iniciarEnsamblaje(total.historial,total.config);
const coupled={...total,...started,ensamblaje:agregarVolumen(started.ensamblaje),volumenActivo:'v1'};
const stages={blank,component,total,energy,binary,coupled};
const sources=Object.fromEntries(Object.entries(stages).map(([name,model])=>[name,equationSource(model)]));
for(const [name,source] of Object.entries(sources))if(source.modelo){
  const data=new Set(Object.keys(source.modelo.datos));
  for(const volume of source.modelo.volumenes){
    const used=[...Object.values(volume.inicial.cantidades?.datoIds??{}),volume.inicial.energia?.datoId,...Object.values(volume.termodinamica.parametros??{})].filter(Boolean);
    ok(used.every(id=>data.has(id)),`${name}: ${volume.id} references a datum that does not exist`);
  }
}
// A value typed in Solve is referenced again.
const withData={...total,config:{...total.config,datos:{inicial_1:{texto:'10',unidad:'kg'}}}};
assert.deepEqual(modelRequest(withData).modelo.volumenes[0].inicial.cantidades.datoIds,{1:'inicial_1'});checks++;

const script=`
import json,sys
from core.modelo.lector import leer_modelo_comun
from core.modelo.equation_workbench import describe_for_authoring,fundamental_report
from core.compilador.assessment import assess_model
out={}
for name,source in json.load(sys.stdin).items():
    if 'draft' in source: out[name]={'equations':len(fundamental_report(source['draft'],None)['equations'])}
    else: out[name]={'equations':len(describe_for_authoring(leer_modelo_comun(source['modelo']))['equations']),'assessment':assess_model(source['modelo'],initialize=False)}
print(json.dumps(out))
`;
const python=spawnSync('python',['-c',script],{cwd:root,encoding:'utf8',input:JSON.stringify(sources),maxBuffer:64*1024*1024,env:{...process.env,PYTHONUTF8:'1'}});
assert.equal(python.status,0,python.stderr);
const live=JSON.parse(python.stdout);
for(const name of Object.keys(stages))ok(live[name].equations>0,`${name}: the workbench must publish its equations without Solve data`);

const {requirementText}=app('models/english');
const {createElement}=require('react'),{renderToStaticMarkup}=require('react-dom/server');
const {default:AssessmentText}=app('models/AssessmentText');
const SPANISH=/[áéíóúñ]|\b(volumen|corriente|dato|sus|supuestos|falta|faltan|componente)\b/i,INTERNAL=/[A-Z]+_[A-Z_]+|unsupported_scope|not_evaluated/;
for(const [name,{assessment}] of Object.entries(live))if(assessment){
  const html=renderToStaticMarkup(createElement(AssessmentText,{assessment,only:['structure']})),[plain,details]=html.split('<details>');
  ok(!SPANISH.test(plain)&&!INTERNAL.test(plain),`${name}: ${plain}`);
  ok(details?.includes(assessment.structure.code),`${name}: the code stays under Technical details`);
  ok(!plain.includes('Certification'),`${name}: a draft shows only its structure`);
}
// Every requirement of the balance generator reads as a region or stream, without its internal name.
const generator=fs.readFileSync(path.join(root,'core/balances/generador.py'),'utf8');
const messages=[...generator.matchAll(/NoGenerable\(f?["']((?:volume|stream) (?:\{[^}]*\}|[^"'{])+)["'](?:\s*\n\s*"([^"]+)")?/g)].map(m=>(m[1]+(m[2]??'')).replace(/\{(vid|v\['id'\])\}/g,'dominio').replace(/\{[^}]+\}/g,'x1'));
assert.ok(messages.length>40,`Only ${messages.length} requirements were found in the generator`);checks++;
for(const message of messages)if(!/: $/.test(message)){const text=requirementText(message);ok(!SPANISH.test(text)&&/^(This region|Region \S+|Stream \S+): /.test(text),`Unread requirement: ${message} -> ${text}`);}
// Requirements that ask the user for something say what to do, not only what is missing.
for(const [message,expected] of [
  ['Balance engine: volume dominio: its assumptions keep the term resto.1, which has no datum','This region: the assumptions keep the flow through the remaining boundary of component 1, and it has no value yet. Enter it in Solve, or remove the term with an assumption in Model.'],
  ['Balance engine: volume v2: its assumptions keep the energy term calor, which has no datum','Region v2: the assumptions keep the heat, and it has no value yet. Enter it in Solve, or remove the term with an assumption in Model.'],
  ['Balance engine: volume dominio: the initial amounts are missing','This region: the initial component masses are missing. Enter them in Solve.'],
  ['Balance engine: stream s1: the molar flow of component 2 has no declared molar mass','Stream s1: the molar flow of component 2 needs its molar mass. Declare it in the component data.'],
  ['Balance engine: corrientes.s1.materia.caudalIds.1: the flow of this component is missing; declare it, with the value 0 if nothing flows','Stream s1: the flow of component 1 is missing. Enter it in Solve, with the value 0 if nothing flows.'],
  ['Balance engine: datos.tf: value not declared yet','A value is missing (datos.tf). Enter it in Solve.'],
])assert.equal(requirementText(message),expected),checks++;
assert.equal(requirementText('The model changed.'),'The model changed.');checks++;
// Diagnostics name the missing value and are listed, never joined into one line with internal paths.
const {diagnosticText,problemText,datumLabel,englishLabel}=app('models/english');
const {ModelDiagnosticError}=load(path.join(here,'motores/modelo/assessment'));
const pending=['datos.estudio.tf','volumenes[0].inicial.cantidades.2'].map(route=>({codigo:'missing_data',code:'missing_data',path:route,message:'A numerical datum is pending.'}));
assert.equal(diagnosticText(pending[0]),'Missing value: final time. Enter it in Solve.');
assert.equal(diagnosticText(pending[1],{2:'Ethanol','region:0':''}),'Missing value: initial amount of Ethanol. Enter it in Solve.');checks+=2;
const rejected=new ModelDiagnosticError(pending.map(d=>d.message).join('; '),422,{code:'missing_data',diagnostics:pending});
const list=renderToStaticMarkup(createElement(AssessmentText,{error:rejected}));
ok(!problemText(rejected).includes(';')&&list.includes('final time')&&!list.split('<details>')[0].includes('datos.'),list);
assert.equal(requirementText('termodinamica.paquetes[0].modelo.id: Text required'),'Select a thermodynamic package under Physical system in Model.');
assert.equal(datumLabel('cell.maximumTemperature'),'Cell · maximum temperature');checks+=2;
// Every name the energy form shows in Solve has an English reading.
const energyForm=fs.readFileSync(path.join(here,'app/motor/modeloEnergia.ts'),'utf8');
for(const text of ['Energía · relación de estado','Energía · transferencias','Derivada du/dT declarada','Temperatura inicial','Límite térmico inferior','Calor hacia el volumen (+ entra, − sale)']){
  ok(energyForm.includes(text),`The form no longer uses ${text}; update this check.`);ok(!SPANISH.test(englishLabel(text)),text);
}
// Removing generation and consumption one by one is the same premise as "no reaction" for every reader.
const {withReactionFlag}=app('models/materialSources');
const field={sinReaccion:false,sinDifusion:false,sinConveccion:false,estacionario:false,difusion:'flujo'};
assert.equal(withReactionFlag({campo:{...field,sinGeneracion:true,sinConsumo:false}}).campo.sinReaccion,false);
assert.equal(withReactionFlag({campo:{...field,sinGeneracion:true,sinConsumo:true}}).campo.sinReaccion,true);checks+=2;
const both=withReactionFlag({campo:{...field,sinGeneracion:true,sinConsumo:true}}).campo;
const equivalence=spawnSync('python',['-c',`
import json,sys
from backend.motor_ensamblaje_v2 import _comprobar_formulacion
base=json.load(sys.stdin)
def codes(field):
    out=[];_comprobar_formulacion(lambda code,*rest,**kw:out.append(code),{'restoImpermeable':True,'vista':'cantidad','campo':field},{},None,'rigida',{},'','')
    return out
print(json.dumps(['MOTOR_ENS_FUENTES' in codes({**base,'sinReaccion':False}),'MOTOR_ENS_FUENTES' in codes(base)]))
`],{cwd:root,encoding:'utf8',input:JSON.stringify(both),env:{...process.env,PYTHONUTF8:'1'}});
assert.equal(equivalence.status,0,equivalence.stderr);
assert.equal(JSON.parse(equivalence.stdout)[1],false,'The equilibrium route must accept a model without generation and consumption.');checks++;
// A1. The same premise through the ordinary Matter editor, and in an equilibrium copy of a model saved before the rule.
{
  const {default:MateriaFundamental}=app('motor/MateriaFundamental'),{MaterialAssumptions}=app('motor/ModelAssumptions'),{copiarARed}=app('motor/redTermodinamica');
  const fixed=step(step(total,'Fixed boundary',{fija:true}),'No flow through the remainder',{restoImpermeable:true});
  // Send the change that the Generation or Consumption box of the panel sends, through the editor that receives it.
  const press=(history,role)=>{
    let next=history;
    const tree=callComponent(MateriaFundamental,{historialInicial:history,onHistorial:value=>{next=value;}});
    const panel=findElement(tree,item=>item.type===MaterialAssumptions);
    const field=history.pasos[history.activo].formulacion.campo;
    panel.props.cambiar(`Remove ${role}`,{campo:{...field,sinReaccion:false,[role==='generation'?'sinGeneracion':'sinConsumo']:true}});
    return next;
  };
  for(const order of [['generation','consumption'],['consumption','generation']]){
    const history=order.reduce(press,fixed.historial),model={...fixed,historial:history};
    ok(history.pasos[history.activo].formulacion.campo.sinReaccion===true,`${order}: the ordinary editor records no reaction`);
    ok(press(fixed.historial,order[0]).pasos.at(-1).formulacion.campo.sinReaccion===false,`${order[0]} alone keeps the other source`);
    checkCopy(copiarARed(model),model,order.join());
  }
  const old=step(step(fixed,'Remove generation',{campo:{...field,sinGeneracion:true,sinConsumo:false}}),'Remove consumption',{campo:{...field,sinGeneracion:true,sinConsumo:true}});
  const frozen=JSON.stringify(old),oldCopy=copiarARed(old);checkCopy(oldCopy,old,'saved before the rule');
  // One Undo in the copy restores the source that was removed last, instead of leaving both removed without the flag.
  const journal=structuredClone(oldCopy.redTermodinamica.solicitud.derivacion.materialDerivation),operations=journal.volumes[oldCopy.redTermodinamica.solicitud.volumenes[0].id].operations;
  operations.pop();const undone=operations.at(-1).changes.campo;
  ok(undone.sinGeneracion===true&&undone.sinConsumo===false&&undone.sinReaccion===false,`one Undo: ${JSON.stringify(undone)}`);
  assert.equal(JSON.stringify(old),frozen,'copying does not edit the source model');checks++;
  const one=step(fixed,'Remove generation',{campo:{...field,sinGeneracion:true,sinConsumo:false}});
  ok(copiarARed(one).redTermodinamica.solicitud.volumenes[0].formulacionMateria.campo.sinReaccion===false,'one remaining source is still a source');
  ok(!SPANISH.test(requirementText('Sin reacción ni fuentes de materia.'))&&/Generation and Consumption/.test(requirementText('Sin reacción ni fuentes de materia.')),'MOTOR_ENS_FUENTES in English');
  ok(!SPANISH.test(requirementText('El primer régimen no ejecuta intercambio restante ni fuentes materiales sin energía asociada.')),'first-regime sources in English');
  ok(!/[^(]d\.mensaje\}|[^(]diagnostico\.mensaje\}/.test(fs.readFileSync(path.join(here,'app/motor/EspacioRedTermodinamica.tsx'),'utf8')),'the network view translates its diagnostics');
}
function checkCopy(copy,source,label){
  const request=copy.redTermodinamica.solicitud,volume=request.volumenes[0];
  ok(volume.formulacionMateria.campo.sinReaccion===true,`${label}: the copy states no reaction`);
  const run=spawnSync('python',['-c',`
import json,sys
from backend.motor_ensamblaje_v2 import _comprobar_formulacion
from core.balances.material_derivation import describe_volume
value=json.load(sys.stdin)
volume=value['request']['volumenes'][0]
def codes(matter):
    # The formulation check itself: the full validation stops earlier, because this copy has no package or data yet.
    out=[];_comprobar_formulacion(lambda code,*rest,**kw:out.append(code),matter,volume['formulacionEnergia'],volume['politica'],volume['frontera']['tipo'],volume['frontera'],'','')
    return out
matter=volume['formulacionMateria']
print(json.dumps([codes(matter),codes({**matter,'campo':{**matter['campo'],'sinReaccion':False}}),describe_volume(value['request']['derivacion']['materialDerivation'],value['id'])['formulation']]))
`],{cwd:root,encoding:'utf8',input:JSON.stringify({request,id:volume.id}),env:{...process.env,PYTHONUTF8:'1'}});
  assert.equal(run.status,0,run.stderr);
  const [found,without,replayed]=JSON.parse(run.stdout);
  ok(!found.includes('MOTOR_ENS_FUENTES'),`${label}: ${found}`);
  ok(without.includes('MOTOR_ENS_FUENTES'),`${label}: the same copy without the flag must be rejected`);
  ok(replayed.campo.sinReaccion===true,`${label}: Python replays the journal of the copy`);
}
/** Evaluate one component with React's server renderer and keep the element tree that it returns. */
function callComponent(component,props){let tree;renderToStaticMarkup(createElement(function Probe(){tree=component(props);return null;}));return tree;}
function findElement(node,test){
  if(Array.isArray(node)){for(const item of node){const found=findElement(item,test);if(found)return found;}return;}
  if(!node||typeof node!=='object')return;
  if(node.props&&test(node))return node;
  for(const value of Object.values(node.props??{})){const found=findElement(value,test);if(found)return found;}
}
// A2. No client gives up on an assembly run before the common path does: one hour for runs, five minutes for checks.
{
  const timeout=AbortSignal.timeout,saved=globalThis.fetch,asked=[];
  AbortSignal.timeout=ms=>{asked.push(ms);return timeout.call(AbortSignal,ms);};globalThis.fetch=async()=>{throw new Error('offline');};
  try{
    const v2=app('motor/servicioEnsamblajeV2'),v1=app('motor/servicioEnsamblaje');
    for(const [call,limit] of [[()=>v2.resolverV2({},'x'),3600000],[()=>v2.validarV2({}),300000],[()=>v1.resolverEnsamblaje({},'x'),3600000],[()=>v1.validarEnsamblaje({}),300000]]){
      await assert.rejects(call(),/offline/);assert.equal(asked.pop(),limit);checks++;
    }
  }finally{AbortSignal.timeout=timeout;globalThis.fetch=saved;}
}
// A3. The same datum missing in two regions stays two located requirements.
{
  const {modelNames}=app('models/AssessmentText'),row=route=>({code:'missing_data',path:route,message:'A numerical datum is pending.'});
  for(const routes of [['volumenes[0].inicial.cantidades.1','volumenes[1].inicial.cantidades.1'],['datos.v1__inicial_1','datos.v2__inicial_1'],['datos.volumen.v1.n0.1','datos.volumen.v2.n0.1']]){
    const twice=new ModelDiagnosticError('x',422,{code:'missing_data',diagnostics:routes.map(row)}),html=renderToStaticMarkup(createElement(AssessmentText,{error:twice,names:modelNames(coupled)})).split('<details>')[0];
    ok((html.match(/<li>/g)??[]).length===2&&html.includes('Region 1: initial amount of Water')&&html.includes('Region 2: initial amount of Water'),html);
    ok(problemText(twice).startsWith('The model is not ready'),'two regions are two problems');
    ok(new Set(routes.map(route=>diagnosticText(row(route)))).size===2,'also without the names of the model');
  }
  const single=new ModelDiagnosticError('x',422,{code:'missing_data',diagnostics:[row('volumenes[0].inicial.cantidades.1')]});
  assert.equal(problemText(single,modelNames(total)),'Missing value: initial amount of Water. Enter it in Solve.','the headline uses the names of the model');checks++;
  ok(!renderToStaticMarkup(createElement(AssessmentText,{error:single,names:modelNames(total)})).split('<details>')[0].includes('<li>'),'the headline is not repeated in the list');
  ok(!/egion/.test(diagnosticText(row('volumenes[0].inicial.cantidades.1'),modelNames(total))),'a single region is not named');
}
// A4. The stale code and an original message sent as plain text stay under Technical details.
{
  const {staleFlowsheet,solveFlowsheet}=app('models/flowsheetLifecycle'),{responseError}=load(path.join(here,'motores/modelo/assessment'));
  const split=error=>renderToStaticMarkup(createElement(AssessmentText,{error})).split('<details>');
  const [plain,details]=split(staleFlowsheet());ok(!plain.includes('stale_')&&details.includes('stale_flowsheet_execution'),details);ok(!details.includes('HTTP'),'the interface found it, not the API');
  await assert.rejects(solveFlowsheet({commonModel:{flowsheet:{}}}),error=>error.code==='stale_flowsheet_execution');checks++;
  const text='volume v1: the initial energy or temperature is missing',error=responseError({detail:text},422,'fallback'),[shown,technical]=split(error);
  ok(!SPANISH.test(error.message)&&error.message==='Region v1: the initial energy or temperature is missing. Enter it in Solve.'&&!shown.includes('volume v1')&&technical.includes(text)&&technical.includes('HTTP 422'),technical);
  // A rejected attempt stores the sentence and the detail; the original is read back from the detail.
  ok(split(new ModelDiagnosticError(error.message,422,error.detail))[1].includes(text),'a stored attempt keeps the original');
  for(const file of ['FlowsheetWorkspace','CompilationPanel'])ok(/flowsheetStale&&(<>[\s\S]{0,260})?<AssessmentText error=\{staleFlowsheet\(\)\}/.test(fs.readFileSync(path.join(here,`app/models/${file}.tsx`),'utf8')),`${file} shows the stale code under Technical details`);
}
// A5. A newer file is named as such; a cancelled or abandoned import stores nothing.
{
  const {importModelFile,openModelFile}=app('models/modelImport'),valid={format:'rage.model-file',version:1,model:total};
  for(const value of [{...valid,version:2},{...valid,model:{...total,version:2}}])await assert.rejects(importModelFile(value),/newer version/),checks++;
  for(const value of [{format:'other',version:2},{...valid,version:0},null])await assert.rejects(importModelFile(value),/not a Rage model file/),checks++;
  const saved=globalThis.fetch,file={size:10,text:async()=>JSON.stringify(valid)},answer=()=>new Response(JSON.stringify({format:'rage.formulation-summary',version:1}));
  let stored=0;const store=model=>{stored++;return model;};
  try{
    globalThis.fetch=async()=>answer();await openModelFile(file,new AbortController().signal,store);assert.equal(stored,1);checks++;
    let leave=new AbortController();globalThis.fetch=(_,{signal})=>new Promise((_,reject)=>{signal.addEventListener('abort',()=>reject(signal.reason));leave.abort();});
    await assert.rejects(openModelFile(file,leave.signal,store));assert.equal(stored,1,'cancelling ends the request');checks++;
    leave=new AbortController();globalThis.fetch=async()=>{leave.abort();return answer();};// an answer that arrives after leaving
    await assert.rejects(openModelFile(file,leave.signal,store));assert.equal(stored,1,'a late answer stores nothing');checks++;
  }finally{globalThis.fetch=saved;}
}
console.log(JSON.stringify({checks,stages:Object.keys(stages),messages:messages.length,scope:'new-user authoring without data; plain English requirements'}));
