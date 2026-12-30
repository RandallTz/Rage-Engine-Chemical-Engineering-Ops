/** Which quantities a recorded workbench history determines. Apart from the model reader, so that the flowsheet reader
 *  can use it without an import cycle. */
import type {ModeloComun} from './contrato';
import {sha256Hex} from './steadyContract';

type Obj=Record<string,unknown>;
// Python str.strip: U+001C-U+001F and U+0085 are whitespace, U+FEFF is not.
const EDGE = "[\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]+";
export const strip = (v: string): string => v.replace(new RegExp(`^${EDGE}`), "").replace(new RegExp(`${EDGE}$`), "");
/** Mirrors recorded_relations: workbench identities that an active operation declares a relation for or isolates. */
export function recordedRelations(model:ModeloComun):Set<string>{
  const workbench=(model.motores as Obj).equationWorkbench,w=workbench&&typeof workbench==='object'&&!Array.isArray(workbench)?workbench as Obj:{};
  const active=Array.isArray(w.operations)&&Number.isSafeInteger(w.cursor)&&(w.cursor as number)>=0?w.operations.slice(0,w.cursor as number):[];
  const given=new Set<string>();
  for(const operation of active)if(operation&&typeof operation==='object'){
    const o=operation as Obj,target=o.kind==='declare_relation'?o.left:o.kind==='isolate'?o.symbol:undefined;
    if(typeof target==='string')given.add(strip(target));
  }
  return given;
}
/** Workbench identity of <name>(t), as Python's catalog computes it (the name in Python repr form).
 *  Recorded operations hold only this hash, so the name cannot be compared directly. Limit: a code point assigned
 *  in only one of the two Unicode tables (Python, JavaScript engine) may be escaped by one reader and not the other. */
export function timeQuantityIdentity(name:string){
  const quote=name.includes("'")&&!name.includes('"')?'"':"'";
  const text=name.replace(/\\/g,'\\\\').replace(quote==="'"?/'/g:/$^/g,"\\'").replace(/[\p{C}\p{Z}]/gu,c=>{
    const named={'\n':'\\n','\r':'\\r','\t':'\\t',' ':' '}[c],code=c.codePointAt(0)!,hex=code.toString(16);
    return named??(code<0x100?'\\x'+hex.padStart(2,'0'):code<0x10000?'\\u'+hex.padStart(4,'0'):'\\U'+hex.padStart(8,'0'));
  });
  return 'x'+sha256Hex(`Function(${quote}${text}${quote})(Symbol('t', real=True))`).slice(0,10);
}
