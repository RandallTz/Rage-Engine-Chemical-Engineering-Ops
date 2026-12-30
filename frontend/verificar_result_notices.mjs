// Notices beside a result: Python publishes them, the TypeScript reader accepts them and refuses altered ones (review M1 and M3).
// Producer: python -m pytest -q tests/test_result_notices.py (writes .tmp/result-notices/). A missing file is a failure.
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
const directory=path.join(root,'.tmp/result-notices'),read=name=>JSON.parse(fs.readFileSync(path.join(directory,name+'.json'),'utf8'));
const {leerResultados}=load(path.join(here,'motores/resultados/lector'));
let checks=0;
const check=(value,message)=>{assert.ok(value,message);checks++;};
for(const mode of ['steady','dynamic']){
  const boiling=leerResultados(read('boiling-'+mode)).procedencia.notices.rows,connected=leerResultados(read('connection-'+mode)).procedencia.notices.rows;
  check(boiling.length===1&&boiling[0].code==='liquid_above_bubble_point'&&boiling[0].value>boiling[0].limit&&boiling[0].temperature>boiling[0].bubbleTemperature,mode+': the liquid would boil');
  const range=connected.find(row=>row.code==='connection_outside_published_range');
  check(range.instanceId==='B'&&range.port==='feed'&&range.quantity==='temperature'&&range.limit===340&&range.message.includes('Instance B'),mode+': the connected feed names its instance, port and limit');
  check([...boiling,...connected].every(row=>Object.hasOwn(row,'time')===(mode==='dynamic')),mode+': only a dynamic notice has a time');
}
const plain=structuredClone(read('boiling-steady'));delete plain.procedencia.notices;
check(leerResultados(plain).procedencia.notices===undefined,'A result without notices still opens');
const alterations={version:d=>{d.version=2;},empty:d=>{d.rows=[];},extra:d=>{d.rows[0].extra=1;},time:d=>{delete d.rows[0].time;},order:d=>{d.rows[0].firstTime=1e9;},inside:d=>{d.rows[0].value=1;},
  code:d=>{d.rows[0].code='other';},text:d=>{d.rows[0].message='';},stage:d=>{d.rows[0].stage=2;},noStage:d=>{delete d.rows[0].stage;},quantity:d=>{d.rows[0].quantity='flow';},side:d=>{d.rows[0].side='left';}};
for(const [name,change] of Object.entries(alterations)){const value=structuredClone(read('boiling-dynamic'));change(value.procedencia.notices);assert.throws(()=>leerResultados(value),undefined,name);checks++;}
console.log(JSON.stringify({checks,scope:'Notices beside a result: Python publications and the strict TypeScript reader'}));
