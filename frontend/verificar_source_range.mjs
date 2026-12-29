// The numeric range of a source is read strictly, and Model tells when no recorded domain keeps it (finding RE-2).
// Producer: python -m pytest -q tests/test_source_range.py (writes .tmp/source-range/). A missing file is a failure.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
import assert from 'node:assert/strict';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
const directory=path.dirname(fileURLToPath(import.meta.url)),require=createRequire(import.meta.url),cache=new Map();
function load(file){
  if(!path.extname(file))file+=fs.existsSync(file+'.ts')?'.ts':'.tsx';
  if(file.endsWith('.css'))return {default:{}};
  if(cache.has(file))return cache.get(file).exports;
  const loaded={exports:{}};cache.set(file,loaded);
  const code=ts.transpileModule(fs.readFileSync(file,'utf8'),{fileName:file,compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX,esModuleInterop:true}}).outputText;
  new Function('exports','module','require','process',code)(loaded.exports,loaded,id=>id.startsWith('.')?load(path.resolve(path.dirname(file),id)):require(id),process);
  return loaded.exports;
}
const {readEquationWorkbench,readEquationWorkbenchReport}=load(path.join(directory,'app/models/equationWorkbench'));
const folder=path.join(directory,'../.tmp/source-range');
const read=name=>{const file=path.join(folder,name+'.json');assert.ok(fs.existsSync(file),`Missing publication ${file}: run tests/test_source_range.py first.`);return JSON.parse(fs.readFileSync(file,'utf8'));};
const [text,kept,missing]=['text','kept','missing'].map(name=>readEquationWorkbenchReport(read(name)));
const notices=report=>report.findings.filter(row=>row.ownerId==='operation.10');
assert.equal(text.definition.operations[9].source.ranges,undefined,'Earlier sources read unchanged.');
assert.match(notices(text)[0].message,/recorded only as text/);
assert.equal(notices(kept).length,0);
assert.deepEqual(Object.keys(kept.definition.operations[9].source.ranges[0]).sort(),['lower','symbol','unit','upper']);
assert.match(notices(missing)[0].message,/no limit on this quantity is recorded/);
let rejected=0;
for(const change of [r=>{r.length=0;},r=>{r.push({...r[0]});},r=>{r[0].extra='1';},r=>{delete r[0].unit;},r=>{r[0].lower=273;},r=>{r[0].upper=' ';},r=>{r[0].symbol='x'.repeat(161);}]){
  const copy=structuredClone(kept.definition);change(copy.operations[9].source.ranges);
  assert.throws(()=>readEquationWorkbench(copy),/source field: ranges/);rejected++;
}
const panel=fs.readFileSync(path.join(directory,'app/models/EquationWorkbenchPanel.tsx'),'utf8');
for(const label of ['Add numeric range','Source range ${index+1} quantity','Remove source range ${index+1}'])assert.ok(panel.includes(label),label);
console.log(JSON.stringify({publications:3,rejected,scope:'Numeric validity ranges of a source: Python notices, TypeScript reader and the existing panel'}));
