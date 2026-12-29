// Strict readers and rendering of the reversible source edit, from the publications of tests/test_source_edit.py.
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
const {readEquationWorkbench,readEquationWorkbenchReport,shownExpression,currentExpression,editableOperations}=load(path.join(directory,'app/models/equationWorkbench'));
const {SourceEditRows}=load(path.join(directory,'app/models/EquationWorkbenchPanel'));
const folder=path.join(directory,'../.tmp/source-edit');
const read=name=>{const file=path.join(folder,name+'.json');assert.ok(fs.existsSync(file),`Missing publication ${file}: run tests/test_source_edit.py first.`);return JSON.parse(fs.readFileSync(file,'utf8'));};
const [preview,recorded,undone,failing]=['preview','recorded','undone','failing'].map(name=>readEquationWorkbenchReport(read(name)));

// The record is additive: a history without it, and one with it, both read; only the record tells them apart.
assert.equal(preview.definition.edits,undefined);
assert.equal(recorded.definition.edits.cursor,2);
assert.equal(undone.definition.edits.cursor,0);
assert.equal(undone.sourceEdit,undefined);
assert.equal(JSON.stringify(undone.definition.operations),JSON.stringify(preview.definition.operations),'Undo restores the recorded operations byte for byte.');
assert.notEqual(JSON.stringify(recorded.definition.operations),JSON.stringify(preview.definition.operations));

let rejected=0;
const refuse=(value,change)=>{const copy=structuredClone(value);change(copy);assert.throws(()=>readEquationWorkbenchReport(copy));rejected++;};
for(const change of [e=>{e.cursor=3;},e=>{e.entries=[];},e=>{delete e.entries[0].reason;},e=>{e.entries[0].operation=9;},e=>{e.entries[0].changes[1].operation=10;},e=>{e.entries[0].changes[0].after.kind='formula';},e=>{e.entries[0].extra=1;}])
  refuse(recorded,report=>change(report.definition.edits));
for(const change of [e=>{e.rows.pop();},e=>{e.rows[1].status='edited';},e=>{e.rows[1].status='failing';},e=>{e.rows[1].after=null;},e=>{e.recordable=false;},e=>{e.rows[0].before.latex='';}])
  refuse(preview,report=>change(report.sourceEdit));
refuse(failing,report=>{report.sourceEdit.recordable=true;});
refuse(failing,report=>{report.sourceEdit.recorded=true;});

// The form shows a stored expression with the listed identifiers and gives the stored identities back.
const stored='pref*exp(x0123456789)+x0123456789^2+x',quantities=[{id:'pref',input:'q_2'},{id:'x0123456789',input:'q_1'}];
assert.equal(shownExpression(stored,quantities),'pref*exp(q_1)+q_1^2+x');
const renumbered=[{id:'other',input:'q_1'},{id:'x0123456789',input:'q_7'}];
assert.equal(currentExpression({text:shownExpression(stored,quantities),quantities},renumbered),'pref*exp(q_7)+q_7^2+x');
const definition=recorded.definition,offered=(kinds,cursor=definition.cursor)=>editableOperations({...definition,cursor},'thermodynamics',kinds).map(row=>row.position);
assert.deepEqual(offered(['declare_relation']),[8,10,14]);
assert.deepEqual(offered(['declare_relation'],9),[8],'An operation waiting for redo is not offered.');
assert.deepEqual(editableOperations(definition,'matter',['declare_relation']),[]);
const transport={kind:'reynolds',family:'matter',sources:['a'],symbol:'t'};
assert.deepEqual(editableOperations(readEquationWorkbench({format:'rage.equation-workbench',version:1,operations:[transport],cursor:1}),'matter',['reynolds']),[],'The form has no field for its coordinate.');

const text=edit=>renderToStaticMarkup(React.createElement(SourceEditRows,{edit}));
const shown=text(preview.sourceEdit),refused=text(failing.sourceEdit);
assert.match(shown,/3 later operations change\./);
assert.match(shown,/Unchanged: operation 14\./);
assert.match(shown,/Gubkov/);assert.match(shown,/No longer/);
assert.match(refused,/cannot be recorded: a later operation fails\. Nothing was changed\./);
assert.equal((refused.match(/data-status="failing"/g)??[]).length,2);
assert.equal((refused.match(/role="alert"/g)??[]).length,2);
console.log(`Source edit: 4 publications read, ${rejected} altered ones rejected, the affected operations rendered.`);
