// A stop at a recorded domain limit names its premise; depletion and stored results keep their reason (finding RE-1).
// Producer: python -m pytest -q tests/test_domain_stops.py (writes .tmp/domain-stops/). A missing file is a failure.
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
const directory=path.join(root,'.tmp/domain-stops'),read=name=>JSON.parse(fs.readFileSync(path.join(directory,name+'.json'),'utf8'));
const {leerResultados}=load(path.join(here,'motores/resultados/lector'));
const F=load(path.join(here,'motores/modelo/flowsheet'));
const React=require('react'),{renderToStaticMarkup}=require('react-dom/server');
const {ResultEvents}=load(path.join(here,'app/motor/ResultEvents'));
let checks=0;
const check=(value,message)=>{assert.ok(value,message);checks++;};
const render=result=>renderToStaticMarkup(React.createElement(ResultEvents,{result}));
const limit=leerResultados(read('limit')),depletion=leerResultados(read('depletion'));
check(render(limit).includes('Recorded domain limit reached · ')&&render(limit).includes(limit.procedencia.stop.equationId),'Results names the limit and its equation');
check(!render(limit).includes('Depletion'),'A limit is not labelled depletion');
check(depletion.procedencia.stop===undefined&&render(depletion).includes('Depletion · ')&&!render(depletion).includes('Recorded domain limit'),'Depletion stays depletion');
// Results stored before 27 December 2026 carry the depletion code and no stop record: they still open unchanged.
const stored=structuredClone(read('limit'));delete stored.procedencia.stop;stored.eventos[0].codigo='agotamiento';
check(render(leerResultados(stored)).includes('Depletion · '),'A stored result keeps its published reason');
const live=read('connected'),{result,instanceOwners}=F.readFlowsheetResult(live.result,live.selection),{stop}=result.procedencia;
check(stop.instanceId==='B'&&result.eventos[0].propietarioId===instanceOwners.B,'The stop belongs to its instance');
check(render(result).includes('Instance B: Recorded domain limit reached')&&render(result).includes(stop.equationId),'Results names the instance and its equation');
console.log(JSON.stringify({checks,scope:'Recorded domain limits and depletion: Python publications, TypeScript readers and Results text'}));
