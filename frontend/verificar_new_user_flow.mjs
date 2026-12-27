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
// Every requirement written in Spanish by the balance generator at this revision has an English reading.
const generator=fs.readFileSync(path.join(root,'core/balances/generador.py'),'utf8');
const messages=[...generator.matchAll(/NoGenerable\(f?"((?:volumen|corriente) [^"]+)"(?:\s*\n\s*"([^"]+)")?/g)].map(m=>(m[1]+(m[2]??'')).replace(/\{(vid|v\['id'\])\}/g,'dominio').replace(/\{[^}]+\}/g,'x1'));
for(const message of messages)if(!/: $/.test(message))ok(!SPANISH.test(requirementText(message)),`Untranslated requirement: ${message} -> ${requirementText(message)}`);
assert.equal(requirementText('The model changed.'),'The model changed.');checks++;
// Diagnostics name the missing value and are listed, never joined into one line with internal paths.
const {diagnosticText,problemText,datumLabel,englishLabel}=app('models/english');
const {ModelDiagnosticError}=load(path.join(here,'motores/modelo/assessment'));
const pending=['datos.estudio.tf','volumenes[0].inicial.cantidades.2'].map(route=>({codigo:'missing_data',code:'missing_data',path:route,message:'A numerical datum is pending.'}));
assert.equal(diagnosticText(pending[0]),'Missing value: final time. Enter it in Solve.');
assert.equal(diagnosticText(pending[1],{2:'Ethanol'}),'Missing value: initial amount of Ethanol. Enter it in Solve.');checks+=2;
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
const {withReactionFlag}=app('models/MaterialJournalEditor');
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
console.log(JSON.stringify({checks,stages:Object.keys(stages),messages:messages.length,scope:'new-user authoring without data; plain English requirements'}));
