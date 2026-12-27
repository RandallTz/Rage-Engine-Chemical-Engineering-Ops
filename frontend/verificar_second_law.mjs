// Second-law histories (F5): the strict reader accepts a real Python publication and rejects malformed records.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
import {spawnSync} from 'node:child_process';
import assert from 'node:assert/strict';
import ts from 'typescript';
import katex from 'katex';
const directory=path.dirname(fileURLToPath(import.meta.url)),root=path.resolve(directory,'..'),require=createRequire(import.meta.url);
const cache=new Map(),contexts=[],react=require('react');
const spied={...react,createContext:value=>{const context=react.createContext(value);contexts.push(context);return context;}};
function load(file){
  if(!path.extname(file))file+=fs.existsSync(file+'.ts')?'.ts':'.tsx';
  if(file.endsWith('.css'))return {default:{}};
  if(cache.has(file))return cache.get(file).exports;
  const loaded={exports:{}};cache.set(file,loaded);
  const code=ts.transpileModule(fs.readFileSync(file,'utf8'),{fileName:file,compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX,esModuleInterop:true}}).outputText;
  new Function('exports','module','require','process',code)(loaded.exports,loaded,id=>id.startsWith('.')?load(path.resolve(path.dirname(file),id)):id==='react'?spied:require(id),process);
  return loaded.exports;
}
const {equationSections,readEquationWorkbench,readEquationWorkbenchReport,secondLawRequired}=load(path.join(directory,'app/models/equationWorkbench'));
const script=`
import sys,json
sys.path[:0]=['tests','.']
import second_law_inputs as author
from core.mathematics import second_law
from core.modelo.equation_workbench import describe
d,out=author.heat_through_wall()
model=d.author.model;model['motores']['equationWorkbench']=d.author.definition
print(json.dumps({'report':describe(model),'required':second_law.REQUIRED,'out':out}))`;
const python=spawnSync('python',['-c',script],{cwd:root,encoding:'utf8',maxBuffer:1<<28});
assert.equal(python.status,0,python.stderr);
const {report,required,out}=JSON.parse(python.stdout);
assert.deepEqual(secondLawRequired,required,'The interface and Python require the same inputs');
const read=readEquationWorkbenchReport(report),{operations}=read.definition;
const row=id=>read.equations.find(item=>item.id===id);
for(const item of read.equations)katex.renderToString(item.latex,{throwOnError:true});
const sections=equationSections(read,'thermodynamics','wall');
assert.ok(sections.roots.some(item=>item.id===out.law.wall),'The entropy balance is a fundamental law of its region');
assert.ok(sections.steps.some(item=>item.id===out.condition));
assert.equal(row(out.inequality).derivation.rule,'inequality_substitution');
assert.match(row(out.inequality).latex,/\\ge/);
assert.equal(row(out.sign.wall).derivation.rule,'integral_of_nonnegative');
assert.equal(read.execution.supported,false);
const history=change=>{const copy=structuredClone(read.definition);change(copy.operations);return copy;};
const at=kind=>operations.findIndex(op=>op.kind===kind);
const rejected=(name,change)=>assert.throws(()=>readEquationWorkbench(history(change)),Error,name);
rejected('surface without temperature',ops=>{delete ops[at('partition_boundary')].surfaces[0].temperature;});
rejected('repeated surface rate',ops=>{const s=ops[at('partition_boundary')].surfaces;s[1].rate=s[0].rate;});
rejected('surfaces elsewhere',ops=>{ops[at('gauss')].surfaces=[{rate:'a',temperature:'b'}];});
rejected('condition without premises',ops=>{delete ops[at('equilibrium_condition')].domains;});
rejected('condition without a reason',ops=>{delete ops[at('equilibrium_condition')].reason;});
rejected('two premises for one inequality',ops=>{const op=ops[at('apply_inequality')];op.domains.push('x');op.sourceSignatures.x='0'.repeat(64);});
rejected('unsigned relation',ops=>{const op=ops[at('declare_entropy_balance')];delete op.sourceSignatures[op.relation];});
// The existing operations panel asks for the inputs of each rule, and offers the law only in its family.
const {EquationOperationControls}=load(path.join(directory,'app/models/EquationWorkbenchPanel'));
const {renderToStaticMarkup}=require('react-dom/server');
const noop=()=>{},marks={relation:'aria-label="Substitution relation"',symbol:'aria-label="Equation quantity"',reason:'aria-label="Equation assumption reason"',surfaces:'Add surface',domains:'Recorded sign premises',sources:'Select input equations on the left'};
function panel(kind,family='thermodynamics'){
  const value={model:{},family,report:read,error:'',pending:false,selected:[],operationKind:kind,setOperationKind:noop,toolsOpen:true,setToolsOpen:noop,retry:noop,select:noop,edit:async()=>true};
  const outer=contexts.reduce((children,context)=>react.createElement(context.Provider,{value},children),react.createElement(EquationOperationControls));
  return renderToStaticMarkup(outer);
}
for(const [kind,fields] of Object.entries(required)){
  const html=panel(kind);
  for(const [field,mark] of Object.entries(marks))assert.equal(html.includes(mark),fields.includes(field),`${kind}: ${field}`);
}
assert.ok(panel('').includes('Entropy balance')&&!panel('','energy').includes('Entropy balance'));
console.log(`second law: ${operations.length} operations read, ${read.equations.length} equations rendered, 7 malformed histories rejected, ${Object.keys(required).length} operations shown in the panel`);
