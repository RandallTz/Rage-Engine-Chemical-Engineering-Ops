/** Flowsheet transport and persisted handoff; physical assembly stays in Python. */
import type {HojaMotor} from '../motor/hojasMotor';
import type {ResultadoMotor} from '../motor/modeloNumerico';
import {leerModeloComun} from '../../motores/modelo/lector';
import {executableSource,instanceNotices,readFlowsheetCompilation,readFlowsheetResult,readFlowsheetSelection,type FlowsheetCompilation,type FlowsheetSelection,type InstanceNotice} from '../../motores/modelo/flowsheet';
import {steadySignature} from '../../motores/modelo/steadyContract';
import {ModelDiagnosticError,responseError} from '../../motores/modelo/assessment';

/** The selection no longer matches its model. The interface finds it before the API does, so it carries the API's code. */
export const staleFlowsheet=(message='The topology or data changed. Prepare the network again in Transform.')=>new ModelDiagnosticError(message,0,{code:'stale_flowsheet_execution',path:'flowsheetExecution.sourceSignature'});
export type SavedFlowsheetSelection={version:1;report:FlowsheetCompilation}|{version:2;sourceModelId:string;selection:FlowsheetSelection;count:number;rateRowCount:number;notices?:InstanceNotice[]};
/** `notices` is absent in a selection saved before 30 December 2026. */
type CurrentFlowsheetSelection={sourceModelId:string;selection:FlowsheetSelection;count:number;rateRowCount:number;notices?:InstanceNotice[]};
export function flowsheetSource(model:HojaMotor){
  if(!model.commonModel?.flowsheet)throw new Error('A flowsheet model is required.');
  return leerModeloComun({...structuredClone(model.commonModel),id:model.id,nombre:model.nombre});
}
export function flowsheetSourceSignature(model:HojaMotor){return steadySignature(executableSource(flowsheetSource(model)));}
export function readSavedFlowsheet(value:unknown):CurrentFlowsheetSelection{
  const saved=value as SavedFlowsheetSelection;
  if(!saved||typeof saved!=='object')throw new Error('Invalid saved flowsheet selection.');
  if(saved.version===1&&Object.keys(saved).sort().join('|')==='report|version'){
    const report=readFlowsheetCompilation(saved.report);
    return {sourceModelId:report.sourceModelId,selection:report.selection,count:report.count,rateRowCount:report.rateRows.length,notices:instanceNotices(report)};
  }
  if(saved.version!==2||Object.keys(saved).filter(key=>key!=='notices').sort().join('|')!=='count|rateRowCount|selection|sourceModelId|version'||typeof saved.sourceModelId!=='string'||!saved.sourceModelId||!Number.isSafeInteger(saved.count)||saved.count<1||saved.count>64||!Number.isSafeInteger(saved.rateRowCount)||saved.rateRowCount<0||saved.notices!==undefined&&!(Array.isArray(saved.notices)&&saved.notices.every(row=>typeof row?.instanceId==='string'&&typeof row.message==='string')))throw new Error('Invalid saved flowsheet selection.');
  return {sourceModelId:saved.sourceModelId,selection:readFlowsheetSelection(saved.selection),count:saved.count,rateRowCount:saved.rateRowCount,...(saved.notices?{notices:saved.notices}:{})};
}
export function currentFlowsheet(model:HojaMotor):CurrentFlowsheetSelection|undefined{
  if(!model.flowsheetSelection)return undefined;
  const saved=readSavedFlowsheet(model.flowsheetSelection);
  return saved.sourceModelId===model.id&&saved.selection.sourceSignature===flowsheetSourceSignature(model)?saved:undefined;
}
export function applyFlowsheet(model:HojaMotor,report:FlowsheetCompilation):HojaMotor{
  readFlowsheetCompilation(report);
  if(report.sourceModelId!==model.id||report.selection.sourceSignature!==flowsheetSourceSignature(model))throw staleFlowsheet('The model changed while the network was prepared. Prepare it again.');
  return {...model,flowsheetSelection:{version:2,sourceModelId:report.sourceModelId,selection:report.selection,count:report.count,rateRowCount:report.rateRows.length,notices:instanceNotices(report)},flowsheetStale:false,indexedSelection:undefined,derivedSelection:undefined,transformation:undefined,resultado:undefined,resultadoRef:undefined,chartReference:undefined};
}
async function request(endpoint:string,body:unknown,signal?:AbortSignal):Promise<unknown>{
  const timeout=AbortSignal.timeout(3600000);
  const response=await fetch(`${process.env.NEXT_PUBLIC_API_URL??'http://localhost:8004'}/modelo/${endpoint}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),cache:'no-store',signal:signal?AbortSignal.any([signal,timeout]):timeout});
  const value=await response.json();if(!response.ok)throw responseError(value,response.status,'The flowsheet request was rejected.');return value;
}
export async function prepareFlowsheet(model:HojaMotor,mode:'dynamic'|'steady',signal?:AbortSignal){
  const source=flowsheetSource(model),report=readFlowsheetCompilation(await request('flowsheet-execution',{format:'rage.flowsheet-execution.request',version:1,model:source,mode},signal));
  if(report.selection.sourceSignature!==steadySignature(executableSource(source))||report.selection.mode!==mode||report.sourceModelId!==model.id)throw new Error('The prepared flowsheet does not match its source.');
  return report;
}
export async function solveFlowsheet(model:HojaMotor,signal?:AbortSignal,start?:unknown){
  const selected=currentFlowsheet(model);if(!selected)throw staleFlowsheet();
  return readFlowsheetResult(await request('resolver',{modelo:flowsheetSource(model),flowsheetExecution:selected.selection,...(start?{flowsheetStart:start}:{})},signal),selected.selection).result;
}
export function flowsheetResult(model:HojaMotor,value:unknown,signature:string):ResultadoMotor{
  const selected=currentFlowsheet(model);if(!selected)throw staleFlowsheet();
  const common=readFlowsheetResult(value,selected.selection).result,steady=common.indexedNetwork!.mode==='steady';
  if(common.estado==='fallido')throw new Error('The network did not produce an accepted result.');
  return {version:3,motor:'rage.compilador.indexed_network',modo:steady?'steady':'temporal',metodo:String(common.procedencia.metodo),tiempos:steady?[]:common.ejes.find(axis=>axis.id==='t')!.valores,x:[],dx:1,valores:[],componentes:[],estado:common.estado,mensaje:'',pasos:0,rechazados:0,conservacion:[],unidadEstado:'mixta',firma:signature,commonResult:common,verificationChecks:common.verificaciones};
}
