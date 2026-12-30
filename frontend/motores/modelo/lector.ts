import {readEquilibriumReactions} from './equilibriumReactions';
import {readIndexSet} from './indexSetContract';
import {readFlowsheet, readFlowsheetLayout} from './flowsheet';
import {sha256Hex} from './steadyContract';
import {readKineticReactions} from '../../app/models/kineticReactions';
import {readReverseRates} from '../../app/models/reverseRates';
import {readEquationWorkbench} from '../../app/models/equationWorkbench';
import {readDerivedExecution} from './derivedExecution';
import { readThermodynamicJournal, thermodynamicJournalMatches } from '../../app/motor/physicalDerivation';
import { readEnergyJournal, energyJournalMatches } from '../../app/motor/physicalDerivation';
/** Lector estricto del modelo común en el cliente: las reglas estructurales de
 * core/modelo/lector.py (claves, identidades, referencias y cierre
 * termodinámico obligatorio). La validación matemática completa y la de la
 * configuración de cada motor las hace el servidor. */
import type { ModeloComun } from "./contrato";
import { VERSION_MODELO, retainsBoundaryWork } from "./contrato";
import { readMaterialJournal, journalMatches } from '../../app/motor/materialDerivation';
import { readDynamicDefinition } from '../../app/models/dynamicDefinition';
import { readMomentumJournal } from '../../app/models/momentumDerivation';
import { readHydraulicNetwork } from '../../app/models/hydraulicDefinition';

const CLAVES = ["formato", "version", "id", "nombre", "componentes", "termodinamica", "volumenes", "corrientes",
  "intercambios", "datos", "matematico", "estudio", "motores", "procedencia"];

export class ErrorModelo extends Error {
  constructor(public ruta: string, public motivo: string) { super(`${ruta}: ${motivo}`); }
}
// Python str.strip: U+001C-U+001F and U+0085 are whitespace, U+FEFF is not.
const EDGE = "[\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]+";
const strip = (v: string): string => v.replace(new RegExp(`^${EDGE}`), "").replace(new RegExp(`${EDGE}$`), "");
/** True for empty or whitespace-only text as Python `str.strip` sees it. */
const blank = (v: string): boolean => !strip(v);
const fallo = (ruta: string, motivo: string): never => { throw new ErrorModelo(ruta, motivo); };
type Obj = Record<string, unknown>;
/** Locate a plain Error from a delegated reader at `ruta` (or at the `indexSet.<path>:` prefix it carries). */
function located<T>(ruta: string, read: () => T): T {
  try { return read(); } catch (error) {
    if (error instanceof ErrorModelo || !(error instanceof Error)) throw error;
    const prefixed = /^(indexSet\.[^:\s]*): ([\s\S]*)$/.exec(error.message);
    throw new ErrorModelo(prefixed ? prefixed[1] : ruta, prefixed ? prefixed[2] : error.message);
  }
}
const obj = (v: unknown, ruta: string): Obj => (v && typeof v === "object" && !Array.isArray(v) ? v as Obj : fallo(ruta, "se esperaba un objeto"));
const lista = (v: unknown, ruta: string): unknown[] => (Array.isArray(v) ? v : fallo(ruta, "se esperaba una lista"));
function claves(v: unknown, ruta: string, obligatorias: string[], opcionales: string[] = []): Obj {
  const o = obj(v, ruta);
  const faltan = obligatorias.filter(k => !(k in o));
  if (faltan.length) fallo(ruta, "faltan " + faltan.join(", "));
  const sobran = Object.keys(o).filter(k => !obligatorias.includes(k) && !opcionales.includes(k));
  if (sobran.length) fallo(ruta, "campos desconocidos: " + sobran.join(", "));
  return o;
}
function unicos(items: unknown[], ruta: string): Set<unknown> {
  const vistos = new Set<unknown>();
  items.forEach((x, i) => { const k = obj(x, `${ruta}[${i}]`).id; if (vistos.has(k)) fallo(`${ruta}[${i}].id`, `identidad repetida: ${String(k)}`); vistos.add(k); });
  return vistos;
}
const ref = (v: unknown, conjunto: Set<unknown>, ruta: string, que: string) => { if (!conjunto.has(v)) fallo(ruta, `referencia inexistente (${que} ${String(v)})`); };

export function leerModeloComun(dato: unknown): ModeloComun {
  const m = claves(dato, "modelo", CLAVES, ["restricciones", "observables", "verificaciones", "template", "indexSet", "flowsheet", "flowsheetLayout"]);
  if (m.formato !== "rage.modelo") fallo("formato", "valor no admitido");
  if (m.version !== VERSION_MODELO) fallo("version", "valor no admitido");
  const datos = new Set(Object.keys(obj(m.datos, "datos")));
  for (const [k, d] of Object.entries(m.datos as Obj)) {
    const o = claves(d, `datos.${k}`, ["magnitud", "funcion", "declaracion", "origen"]);
    if (!["inicial", "frontera", "geometria", "estudio", "parametro"].includes(o.funcion as string)) fallo(`datos.${k}.funcion`, "valor no admitido");
    claves(o.declaracion, `datos.${k}.declaracion`, ["texto", "unidad"]);
    claves(o.origen, `datos.${k}.origen`, ["propietarioId", "ruta"]);
  }
  const dato_ = (v: unknown, ruta: string) => ref(v, datos, ruta, "dato");
  const comps = unicos(lista(m.componentes, "componentes"), "componentes");
  const paqs = unicos(lista(claves(m.termodinamica, "termodinamica", ["paquetes"]).paquetes, "termodinamica.paquetes"), "termodinamica.paquetes");
  const volsL = lista(m.volumenes, "volumenes"), vols = unicos(volsL, "volumenes");
  volsL.forEach((v, i) => {
    const r = `volumenes[${i}]`, o = claves(v, r, ["id", "componenteIds", "balances", "supuestos", "frontera", "inicial", "termodinamica"], ["terminos", "volumenDatoId", "densidadDatoId"]);
    if ("densidadDatoId" in o) dato_(o.densidadDatoId, r + ".densidadDatoId");
    lista(o.componenteIds, r + ".componenteIds").forEach((c, j) => ref(c, comps, `${r}.componenteIds[${j}]`, "componente"));
    const flags = claves(o.balances, r + ".balances", ["materia", "energia", "momento"]);
    for (const k of ["materia", "energia", "momento"]) if (typeof flags[k] !== "boolean") fallo(`${r}.balances.${k}`, "Expected true or false");
    const f = obj(o.frontera, r + ".frontera");
    if (f.tipo === "rigida") dato_(f.datoId, r + ".frontera.datoId");
    else if (f.tipo === "presion_prescrita") dato_(f.presionId, r + ".frontera.presionId");
    else if (f.tipo !== "sin_relacion" && f.tipo !== "malla_1d") fallo(r + ".frontera.tipo", "valor no admitido");
    const t = o.termodinamica as Obj | null;
    if (!t || typeof t !== "object" || !("tipo" in t)) fallo(r + ".termodinamica", "todo volumen declara su cierre termodinámico (equilibrio con un paquete, o un supuesto explícito con su motivo)");
    if (t!.tipo === "equilibrio") { claves(t, r + ".termodinamica", ["tipo", "paqueteId", "politica"]); ref(t!.paqueteId, paqs, r + ".termodinamica.paqueteId", "paquete"); }
    else if (t!.tipo === "supuesto") { const s = claves(t, r + ".termodinamica", ["tipo", "supuesto", "motivo"], ["parametros"]); if (typeof s.motivo !== "string" || blank(s.motivo)) fallo(r + ".termodinamica.motivo", "texto requerido"); }
    else fallo(r + ".termodinamica.tipo", "valor no admitido");
  });
  lista(m.corrientes, "corrientes").forEach((c, i) => {
    const r = `corrientes[${i}]`, o = claves(c, r, ["id", "desde", "hasta", "componenteIds", "mecanismo", "materia"], ["estadoExterior", "extraccion", "constante"]);
    for (const k of ["desde", "hasta"] as const) if (o[k] !== null) ref(o[k], vols, `${r}.${k}`, "volumen");
    if (o.desde === null && o.hasta === null) fallo(r, "una corriente necesita al menos un extremo en un volumen");
    const mat = obj(o.materia, r + ".materia");
    // The three stream modes of docs/contracts/common-model.md, with the rules and paths of core/modelo/lector.py.
    const at = r + ".materia", component = (k: string, where: string) => ref(/^-?\d+$/.test(k) ? Number(k) : k, comps, where, "component");
    if (mat.modo === "total_y_composicion") {
      claves(mat, at, ["modo", "base", "caudalId", "fracciones"]);
      dato_(mat.caudalId, at + ".caudalId");
      const fractions = Object.entries(obj(mat.fracciones, at + ".fracciones"));
      for (const [k, x] of fractions) {
        component(k, `${at}.fracciones.${k}`);
        if (typeof x !== "number" || !Number.isFinite(x)) fallo(`${at}.fracciones.${k}`, "Finite number required");
      }
      const values = fractions.map(([, x]) => x as number);
      if (Math.abs(values.reduce((a, b) => a + b, 0) - 1) > 1e-12 || values.some(x => x < 0)) fallo(at + ".fracciones", "Fractions must be nonnegative and sum to one");
    } else if (mat.modo === "por_componente") {
      claves(mat, at, ["modo", "base", "caudalIds"]);
      for (const [k, d] of Object.entries(obj(mat.caudalIds, at + ".caudalIds"))) { component(k, `${at}.caudalIds.${k}`); dato_(d, `${at}.caudalIds.${k}`); }
    } else if (mat.modo === "total_desde_donante") {
      claves(mat, at, ["modo", "base", "caudalId"]);
      dato_(mat.caudalId, at + ".caudalId");
    } else fallo(at + ".modo", "valor no admitido");
    if (!["masica", "molar", "volumetrica"].includes(mat.base as string)) fallo(r + ".materia.base", "valor no admitido");
    if ('extraccion' in o) for (const key of Object.keys(obj(o.extraccion,r+'.extraccion'))) ref(key,vols,r+'.extraccion.'+key,'volume');
    if ('estadoExterior' in o) dato_(obj(o.estadoExterior,r+'.estadoExterior').temperaturaId,r+'.estadoExterior.temperaturaId');
  });
  unicos(lista(m.intercambios, "intercambios"), "intercambios");
  if (m.estudio !== null) {
    const study=obj(m.estudio,'estudio');
    if(study.tipo==='steady') {
      claves(study,'estudio',['tipo','version','metodoSolicitado']);
      if(study.version!==1||study.metodoSolicitado!=='damped_newton')fallo('estudio','Invalid steady study.');
    }else dato_(study.tiempoId,'estudio.tiempoId');
  }
  if (m.matematico !== null) obj(m.matematico, "matematico");
  if ("restricciones" in m) {
    if (m.matematico === null) fallo("restricciones", "las restricciones se declaran sobre variables del modelo matemático");
    const campos = new Set((m.matematico as { simbolos: { id: string; rol: string }[] }).simbolos.filter(s => s.rol === "campo").map(s => s.id));
    const vistos = new Set<string>();
    lista(m.restricciones, "restricciones").forEach((x, i) => {
      if ("simboloId" in obj(x, `restricciones[${i}]`)) {
        const o = claves(x, `restricciones[${i}]`, ["simboloId", "tipo"]);
        ref(o.simboloId, campos, `restricciones[${i}].simboloId`, "variable del modelo matemático");
        if (vistos.has(o.simboloId as string)) fallo(`restricciones[${i}].simboloId`, "identidad repetida");
        vistos.add(o.simboloId as string);
        if (o.tipo !== "no_negativo") fallo(`restricciones[${i}].tipo`, "valor no admitido");
      } else {
        const o = claves(x, `restricciones[${i}]`, ["expresion", "tipo", "descripcion"]);
        obj(o.expresion, `restricciones[${i}].expresion`);
        if (o.tipo !== "no_negativo") fallo(`restricciones[${i}].tipo`, "valor no admitido");
      }
    });
  }
  obj(m.motores, "motores");
  if ('template' in m) readTemplate(m as unknown as ModeloComun);
  if ('indexSet' in m) located('indexSet',()=>readIndexSet(m as unknown as ModeloComun,leerModeloComun));
  if ('flowsheet' in m) readFlowsheet(m as unknown as ModeloComun,leerModeloComun);
  if ('flowsheetLayout' in m) readFlowsheetLayout(m as unknown as ModeloComun);
  for (const k of Object.keys(obj(m.motores, "motores"))) if (!['adimensionalizacion', 'materialDerivation', 'energyDerivation', 'thermodynamicDerivation', 'dynamicDefinition', 'momentumDerivation','hydraulicNetwork','equationWorkbench','derivedExecution','kineticReactions','equilibriumReactions','reverseRates'].includes(k)) fallo(`motores.${k}`, "motor desconocido");
  if((m.motores as Obj).equilibriumReactions!==undefined)located('motores.equilibriumReactions',()=>readEquilibriumReactions((m.motores as Obj).equilibriumReactions,m as unknown as ModeloComun));
  if((m.motores as Obj).kineticReactions!==undefined)located('motores.kineticReactions',()=>readKineticReactions((m.motores as Obj).kineticReactions,m as unknown as ModeloComun));
  if((m.motores as Obj).reverseRates!==undefined)located('motores.reverseRates',()=>readReverseRates((m.motores as Obj).reverseRates,m as unknown as ModeloComun));
  if((m.motores as Obj).derivedExecution!==undefined)located('motores.derivedExecution',()=>readDerivedExecution((m.motores as Obj).derivedExecution,m.datos as Record<string,unknown>));
  if((m.motores as Obj).equationWorkbench!==undefined)located('motores.equationWorkbench',()=>readEquationWorkbench((m.motores as Obj).equationWorkbench));
  if((m.motores as Obj).hydraulicNetwork!==undefined)located('motores.hydraulicNetwork',()=>readHydraulicNetwork((m.motores as Obj).hydraulicNetwork,m as unknown as ModeloComun));
  if ((m.motores as Obj).momentumDerivation !== undefined) located('motores.momentumDerivation',()=>readMomentumJournal((m.motores as Obj).momentumDerivation, m as unknown as ModeloComun));
  if ((m.motores as Obj).dynamicDefinition !== undefined) located('motores.dynamicDefinition',()=>readDynamicDefinition((m.motores as Obj).dynamicDefinition, m as unknown as ModeloComun));
  if ((m.motores as Obj).thermodynamicDerivation !== undefined) {
    const model=m as unknown as ModeloComun,journal=located('motores.thermodynamicDerivation',()=>readThermodynamicJournal((m.motores as Obj).thermodynamicDerivation));
    for(const [id,entry] of Object.entries(journal.volumes)){
      const volume=model.volumenes.find(v=>v.id===id),thermo=volume?.termodinamica;
      const selected=thermo?.tipo==='equilibrio'?model.termodinamica.paquetes.find(p=>p.id===thermo.paqueteId):undefined;
      const closure=thermo?.tipo==='equilibrio'&&selected?{packageId:thermo.paqueteId,model:selected.modelo,policy:thermo.politica}:null;
      if(!volume||thermo?.tipo==='equilibrio'&&!closure||!thermodynamicJournalMatches(entry,volume.supuestos.energia??{},closure))fallo('motores.thermodynamicDerivation','The journal does not produce the effective thermodynamic closure.');
    }
  }
  if ((m.motores as Obj).energyDerivation !== undefined) {
    const journal = located('motores.energyDerivation',()=>readEnergyJournal((m.motores as Obj).energyDerivation));
    for (const [id,entry] of Object.entries(journal.volumes)) {
      const volume = (m as unknown as ModeloComun).volumenes.find(v=>v.id===id);
      if(!volume?.supuestos.energia||!energyJournalMatches(entry,volume.supuestos.energia))fallo('motores.energyDerivation','The energy journal does not produce the effective first law.');
    }
  }
  if ((m.motores as Obj).materialDerivation !== undefined) {
    const journal = located('motores.materialDerivation',()=>readMaterialJournal((m.motores as Obj).materialDerivation));
    for (const [owner, entry] of Object.entries(journal.volumes)) {
      const volume = (m.volumenes as ModeloComun['volumenes']).find(volume => volume.id === owner);
      if (!volume || !journalMatches(entry, volume.supuestos.materia)) fallo('motores.materialDerivation', 'The material journal does not produce the formulation being compiled.');
    }
  }
  const scaling = (m.motores as Obj).adimensionalizacion;
  if (scaling && 'execution' in obj(scaling, 'motores.adimensionalizacion')) {
    const execution = claves((scaling as Obj).execution, 'execution', ['version', 'objectives', 'freeScales']);
    if (execution.version !== 1) fallo('execution.version', 'Expected execution version 1.');
    const objectives = lista(execution.objectives, 'execution.objectives');
    if (objectives.some(id => typeof id !== 'string' || blank(id)) || new Set(objectives).size !== objectives.length) fallo('execution.objectives', 'Expected unique term identifiers.');
    for (const [id, value] of Object.entries(obj(execution.freeScales, 'execution.freeScales'))) {
      const quantity = claves(value, 'execution.freeScales.' + id, ['value', 'unit']);
      if (typeof quantity.value !== 'number' || !Number.isFinite(quantity.value) || quantity.value <= 0 || typeof quantity.unit !== 'string') fallo('execution.freeScales.' + id, 'Expected a positive finite scale with a unit.');
    }
  }
  if (!["documento_adimensional", "ensamblaje_v2", "hoja_motor_materia", "nuevo"].includes(obj(m.procedencia, "procedencia").tipo as string)) fallo("procedencia.tipo", "valor no admitido");
  return m as unknown as ModeloComun;
}

type PhysicalJournalName='materialDerivation'|'energyDerivation'|'momentumDerivation'|'thermodynamicDerivation';
export function requiredEquipmentJournals(model:ModeloComun):PhysicalJournalName[] {
  const required:PhysicalJournalName[]=['materialDerivation','energyDerivation',...(momentumPremise(model)?[]:['momentumDerivation'] as PhysicalJournalName[])];
  if(model.volumenes.some(v=>v.termodinamica.tipo==='equilibrio'))required.push('thermodynamicDerivation');
  return required;
}

/** Equipment must be deduced: each family active somewhere and every active volume recorded with operations. */
export function equipmentDeductionGaps(model:ModeloComun):{path:string;message:string;family:'matter'|'energy'|'momentum'|'thermodynamics';owner:string}[] {
  const gaps:{path:string;message:string;family:'matter'|'energy'|'momentum'|'thermodynamics';owner:string}[]=[];
  const families=([['materia','materialDerivation','matter'],['energia','energyDerivation','energy'],['momento','momentumDerivation','momentum']] as const)
    .filter(([flag])=>flag!=='momento'||!momentumPremise(model));
  const entries=(journal:string)=>{const j=(model.motores as Obj)[journal];const v=j&&typeof j==='object'&&!Array.isArray(j)?(j as Obj).volumes:undefined;return v&&typeof v==='object'&&!Array.isArray(v)?v as Obj:{} as Obj;};
  for(const [flag,journal,family] of families){
    const active=model.volumenes.filter(v=>(v.balances as unknown as Obj)?.[flag]===true);
    if(!active.length)gaps.push({path:'template.equipment',message:`Equipment requires the ${flag} balance active in at least one volume`,family,owner:'model'});
    const recorded=entries(journal);
    for(const v of active){
      const entry=Object.hasOwn(recorded,v.id)?recorded[v.id] as Obj:undefined;
      const ops=entry&&typeof entry==='object'?entry.operations:undefined;
      if(!Array.isArray(ops)||!ops.length)gaps.push({path:`motores.${journal}.volumes.${v.id}`,message:`Equipment volume with an active ${flag} balance requires a journal entry with at least one operation`,family,owner:v.id});
    }
  }
  const thermo=entries('thermodynamicDerivation');
  for(const v of model.volumenes)if(v.termodinamica.tipo==='equilibrio'){
    const entry=Object.hasOwn(thermo,v.id)?thermo[v.id]:undefined;
    if(!entry||typeof entry!=='object'||Array.isArray(entry))gaps.push({path:`motores.thermodynamicDerivation.volumes.${v.id}`,message:'Equipment volume with an equilibrium closure requires a thermodynamic journal entry',family:'thermodynamics',owner:v.id});
  }
  return gaps;
}

/** Optional template.momentumPremise (finding J-1): mirrors core/modelo/lector.py::_momentum_premise. */
function momentumPremise(model:ModeloComun):Obj|undefined{
  const template=model.template as unknown as Obj|undefined;
  return template&&typeof template==='object'&&Object.hasOwn(template,'momentumPremise')?template.momentumPremise as Obj:undefined;
}
function readMomentumPremise(model:ModeloComun){
  const premise=momentumPremise(model);if(premise===undefined)return;
  const p=claves(premise,'template.momentumPremise',['kind','reason']);
  if(p.kind!=='prescribed_flows')fallo('template.momentumPremise.kind','Expected one of: prescribed_flows');
  if(typeof p.reason!=='string'||blank(p.reason))fallo('template.momentumPremise.reason','Nonempty text required');
  if(model.volumenes.some(v=>(v.balances as unknown as Obj)?.momento===true))fallo('template.momentumPremise','A prescribed-flow premise replaces the momentum balance; no volume may balance momentum');
  checkPrescribedFlows(model);
}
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
/** Mirrors _check_prescribed_flows: every stream crossing the template has declared flow data or a recorded relation. */
function checkPrescribedFlows(model:ModeloComun){
  const given=recordedRelations(model);
  model.corrientes.forEach((stream,i)=>{
    if((stream.desde===null)===(stream.hasta===null))return;
    const matter=stream.materia as unknown as Obj;if('caudalId' in matter)return;
    const declared=(matter.caudalIds??{}) as Obj;
    for(const component of stream.componenteIds)
      if(!Object.hasOwn(declared,String(component))&&!given.has(flowIdentity(stream.id,component)))
        fallo(`corrientes[${i}]`,`The prescribed-flow premise does not cover this stream: component ${component} has neither declared flow data nor a recorded relation for its flow`);
  });
}
const flowIdentity=(stream:string,component:unknown)=>timeQuantityIdentity(`q__${stream}__${String(component)}`);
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

const CONTACT_TORQUES=['motor_torque','fluid_torque','bearing_torque','other_torque'];
/** Mirrors rigid_rotor: the recorded momentum journal deduces the rotor equation of this volume. */
export function rigidRotor(model:ModeloComun,volume:ModeloComun['volumenes'][number]):boolean{
  const entry=(((model.motores as Obj).momentumDerivation as Obj|undefined)?.volumes as Obj|undefined)?.[volume.id] as Obj|undefined;
  if((volume.balances as unknown as Obj)?.momento!==true||!entry||typeof entry!=='object'||Array.isArray(entry))return false;
  const operations=entry.operations as {changes:Obj}[];let split:unknown=false;
  for(const o of operations.slice(0,(entry.cursor as number|undefined)??operations.length))if(Object.hasOwn(o.changes,'contactTorques'))split=o.changes.contactTorques;
  return split===true;
}
/** Mirrors _shaft_port: speed and torque instead of power; the port names the datum that a connection replaces. */
function readShaftPort(model:ModeloComun,p:Obj,b:Obj,volume:ModeloComun['volumenes'][number],r:string,torques:Set<unknown>):Record<string,string>{
  if(p.kind!=='work'||'donorPhase' in p||'exteriorState' in p)fallo(r+'.shaft','Only a work port exchanges speed and torque');
  const contact=b.type==='torque'&&CONTACT_TORQUES.includes(b.id as string)&&rigidRotor(model,volume);
  if(!contact&&!(b.type==='term'&&b.id==='trabajo_viscoso'&&retainsBoundaryWork(volume)))
    fallo(r+'.boundary','A shaft port names a contact torque of a recorded rigid rotor or a retained boundary shear-work term');
  const [role,unit]=contact?['torque','N*m']:['speed','1/s'],key=claves(p.shaft,r+'.shaft',[role])[role];
  const datum=typeof key==='string'&&Object.hasOwn(model.datos,key)?model.datos[key]:undefined;
  if(!datum||datum.declaracion.unidad!==unit)fallo(r+'.shaft.'+role,'Expected a declared datum in '+unit);
  if(contact){if(torques.has(key))fallo(r+'.shaft.torque','Each contact torque needs its own datum');torques.add(key);}
  return {speed:'1/s',torque:'N*m'};
}

function readTemplate(model:ModeloComun) {
  const text=(v:unknown,r:string)=>{if(typeof v!=='string'||blank(v))fallo(r,'Nonempty text required');};
  const t=claves(model.template,'template',['format','version','id','templateVersion','equipment','recipe','ports'],['momentumPremise']);
  if(t.format!=='rage.model-template'||t.version!==1)fallo('template','Expected rage.model-template version 1');
  text(t.id,'template.id');text(t.templateVersion,'template.templateVersion');
  if(typeof t.equipment!=='boolean')fallo('template.equipment','Boolean required');
  const journals=lista(claves(t.recipe,'template.recipe',['journals']).journals,'template.recipe.journals');
  const allowed=['materialDerivation','energyDerivation','momentumDerivation','thermodynamicDerivation','equationWorkbench'];
  if(!journals.length||new Set(journals).size!==journals.length||journals.some(j=>typeof j!=='string'||!allowed.includes(j)||!Object.hasOwn(model.motores,j)))fallo('template.recipe.journals','Expected unique references to existing deduction journals');
  for(const journal of journals) obj((model.motores as Obj)[journal as string],'motores.'+journal);
  readMomentumPremise(model);
  if(t.equipment&&requiredEquipmentJournals(model).some(journal=>!journals.includes(journal)))fallo('template.recipe.journals','Equipment requires recorded matter, energy and momentum journals, plus thermodynamics for package closures');
  if(t.equipment)for(const f of equipmentDeductionGaps(model))fallo(f.path,f.message);
  const ports=lista(t.ports,'template.ports'),seen=new Set(),boundaries=new Set(),torques=new Set();
  if(t.equipment&&!ports.length)fallo('template.ports','Equipment requires at least one port');
  ports.forEach((value,i)=>{
    const r=`template.ports[${i}]`,p=claves(value,r,['id','volumeId','direction','kind','boundary','variables'],['donorPhase','exteriorState','shaft']);
    text(p.id,r+'.id');text(p.volumeId,r+'.volumeId');
    if(seen.has(p.id))fallo(r+'.id','Duplicate port identity');seen.add(p.id);
    const volume=model.volumenes.find(v=>v.id===p.volumeId);
    if(!volume)fallo(r+'.volumeId','Unknown volume');
    if(!['inlet','outlet'].includes(p.direction as string)||!['material','heat','work'].includes(p.kind as string))fallo(r,'Invalid port direction or kind');
    const b=claves(p.boundary,r+'.boundary',['type','id']);text(b.id,r+'.boundary.id');
    if(!['stream','exchange','term','torque'].includes(b.type as string))fallo(r+'.boundary.type','Invalid boundary type');
    const identity=JSON.stringify([b.type,b.type==='term'||b.type==='torque'?p.volumeId:'',b.id]);
    if(boundaries.has(identity))fallo(r+'.boundary','Boundary already has a port');boundaries.add(identity);
    const open=(s:{desde:string|null;hasta:string|null})=>{if(s.desde!==(p.direction==='inlet'?null:p.volumeId)||s.hasta!==(p.direction==='inlet'?p.volumeId:null))fallo(r+'.boundary','Port direction must match an open boundary of its volume');};
    let units:Record<string,string>;
    if('shaft' in p)units=readShaftPort(model,p,b,volume!,r,torques);
    else if(p.kind==='material'){
      const stream=model.corrientes.find(s=>s.id===b.id);
      if(b.type!=='stream'||!stream)fallo(r+'.boundary','Material port requires an existing stream');
      open(stream!);
      if(p.direction==='inlet'){
        if('donorPhase' in p||p.exteriorState!=='estadoExterior'||!stream!.estadoExterior)fallo(r,'Inlet requires its stream exterior state and no donor phase');
      }else{
        if('exteriorState' in p||!('donorPhase' in p))fallo(r,'Outlet requires donorPhase and no exterior state');
        const extraction=stream!.extraccion?.[p.volumeId as string];
        const expected=extraction?.tipo==='fase'?extraction.fase:null;
        if(p.donorPhase!==expected||(p.donorPhase!==null&&typeof p.donorPhase!=='string'))fallo(r+'.donorPhase','Donor phase must match the stream extraction');
      }
      const base=stream!.materia.base;
      units={flow:{masica:'kg/s',molar:'mol/s',volumetrica:'m^3/s'}[base],composition:'1',temperature:'K',pressure:'Pa',specificEnthalpy:base==='molar'?'J/mol':'J/kg'};
    }else{
      if('donorPhase' in p||'exteriorState' in p)fallo(r,'Only material ports declare donor or exterior states');
      if(b.type==='exchange'&&p.kind==='heat'){
        const exchange=model.intercambios.find(q=>q.id===b.id);
        if(!exchange)fallo(r+'.boundary','Unknown heat exchange');open(exchange!);
      }else if(!(b.type==='term'&&b.id===(p.kind==='heat'?'calor':'trabajo_viscoso')&&Object.hasOwn(volume!.terminos??{},b.id as string))
        // The port may name the retained boundary heat-rate term of the energy balance (its value is the recorded heat law).
        &&!(b.type==='term'&&p.kind==='heat'&&b.id==='calor'&&(volume as any)!.balances?.energia===true&&((volume as any)!.supuestos?.energia as any)?.adiabatico===false)
        // Likewise a work port may name the retained boundary shear work (shaft work) of the first law.
        &&!(b.type==='term'&&p.kind==='work'&&b.id==='trabajo_viscoso'&&retainsBoundaryWork(volume!)))fallo(r+'.boundary','Expected an existing heat or work boundary term');
      units={power:'W'};
    }
    const variables=claves(p.variables,r+'.variables',Object.keys(units));
    for(const [key,unit]of Object.entries(units))if(claves(variables[key],r+'.variables.'+key,['unitSI']).unitSI!==unit)fallo(r+'.variables.'+key,'Expected SI unit '+unit);
  });
}
