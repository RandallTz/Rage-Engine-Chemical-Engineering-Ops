// Stream material modes of the common model: the TS reader gives the verdict and path of the Python reader on one case table.
// Producer: python -m pytest -q tests/test_stream_modes.py (writes .tmp/stream-modes/cases.json). A missing file is a failure.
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
const {leerModeloComun}=load(path.join(here,'motores/modelo/lector'));
const rows=JSON.parse(fs.readFileSync(path.join(root,'.tmp/stream-modes/cases.json'),'utf8'));
let accepted=0,rejected=0;
for(const row of rows){
  let error;try{leerModeloComun(row.model);}catch(e){error=e;}
  if(row.path===null){assert.equal(error,undefined,`${row.name}: ${error}`);accepted++;}
  else{assert.equal(error?.ruta,row.path,`${row.name}: ${error}`);rejected++;}
}
assert.ok(accepted&&rejected);
console.log(JSON.stringify({accepted,rejected,scope:'Python/TS parity of the three stream material modes'}));
