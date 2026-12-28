'use client';
import {useEffect,useState} from 'react';
import type {HojaMotor} from '../motor/hojasMotor';
import {assessmentLines,ModelDiagnosticError,type ModelAssessment} from '../../motores/modelo/assessment';
import {requestAssessment} from '../../motores/modelo/servicioModelo';
import {modelRequest} from './modelRequest';
import {diagnosticText,problemText} from './english';
import styles from './equationWorkbench.module.css';

const verdicts:Record<string,string>={
  'structure.complete':'The equations are ready for the solver.','structure.incomplete':'A relation or value is still missing.',
  'structure.incompatible':'Two statements in the model conflict.','structure.unsupported':'Not ready to solve yet.',
  'structure.not_evaluated':'Not checked yet.','structure.invalid':'The model document could not be read.',
  'initialization.compatible':'The initial data satisfy the model.','initialization.pending':'Initial data are missing. Enter them in Solve.',
  'initialization.incompatible':'The initial data contradict the model.','initialization.unsupported':'This kind of initialization is not supported yet.',
  'initialization.not_evaluated':'Not checked yet.',
  'certification.passed':'The published checks passed.','certification.failed':'At least one published check failed.',
  'certification.not_evaluable':'The run has no physical certificate to evaluate.','certification.not_evaluated':'Not checked yet.',
};
const TITLES={structure:'Structure',initialization:'Initialization',certification:'Certification'} as const;

/** Component and region names that turn a located diagnostic into a sentence about this model. */
export function modelNames(model:HojaMotor):Record<string,string>{
  const names:Record<string,string>={},regions=model.redTermodinamica?.solicitud.volumenes??model.commonModel?.volumenes??model.ensamblaje?.volumenes??[];
  for(const item of model.redTermodinamica?.solicitud.componentes??model.commonModel?.componentes??model.historial.pasos[model.historial.activo].formulacion.componentes??[])names[String(item.id)]=item.nombre;
  regions.forEach((region,index)=>{const name=model.redTermodinamica?.nombres[`volumen:${region.id}`]??('nombre' in region?region.nombre:region.id);names[`region:${index}`]=names[`region:${region.id}`]=name;});
  if(regions.length<=1)names['region:0']='';// a single region needs no name
  return names;
}

/** Inline evidence inside existing workspaces; owns no panel or layout.
 * Plain sentences first; codes, paths and original messages under Technical details. */
export default function AssessmentText({assessment,error,only,names}:{names?:Record<string,string>;assessment?:ModelAssessment;error?:Error;only?:readonly (keyof typeof TITLES)[]}){
  const typed=error instanceof ModelDiagnosticError?error:undefined;
  const value=assessment??typed?.assessment;
  const shown=error&&problemText(error,names);// the caller's alert already says it, with the same names
  const lines=(rows:readonly {path:string;message:string}[])=>[...new Set(rows.map(d=>diagnosticText(d,names)))].filter(text=>text!==shown);
  const texts=(kind:keyof typeof TITLES)=>lines(value![kind].diagnostics);
  const kinds=only??(Object.keys(TITLES) as (keyof typeof TITLES)[]);
  return <div className={styles.assessment}>
    {value?kinds.map(kind=><div key={kind}><p><strong>{TITLES[kind]}</strong> · {verdicts[`${kind}.${value[kind].status}`]??value[kind].status}</p>
      {texts(kind).length>0&&<ul>{texts(kind).map(text=><li key={text}>{text}</li>)}</ul>}</div>)
      :!error&&assessmentLines(value).map((line,index)=><p key={index}>{line}</p>)}
    {!value&&!!typed?.diagnostics.length&&<ul>{lines(typed.diagnostics).map(text=><li key={text}>{text}</li>)}</ul>}
    {value?.certification.scope.samples!==undefined&&<p>Published scope · {String(value.certification.scope.samples)} samples · {String(value.certification.scope.startSI)}–{String(value.certification.scope.endSI)} s · {value.certification.scope.complete?'complete':'partial'}</p>}
    {(value||typed)&&<details><summary>Technical details</summary>
      {assessmentLines(value).map((line,index)=><p key={index}>{line}</p>)}
      {typed&&!value&&<>{(typed.code||typed.httpStatus>0)&&<p>{[typed.code,typed.code&&(typed.path??'modelo'),typed.httpStatus>0&&`HTTP ${typed.httpStatus}`].filter(Boolean).join(' · ')}</p>}{typed.original!==typed.message&&<p>{typed.original}</p>}{typed.diagnostics.map((d,index)=><p key={index}>{d.code} · {d.path}: {d.message}{d.reachability!==undefined&&<span> · Reachability evidence: {JSON.stringify(d.reachability)}</span>}</p>)}</>}
    </details>}
  </div>;
}

export function ModelAssessmentText({model}:{model:HojaMotor}){
  let body='';
  const names=modelNames(model);
  const empty=!model.commonModel&&!model.ensamblaje&&!model.redTermodinamica&&!model.historial.pasos[model.historial.activo].formulacion.componentes?.length;
  if(!empty)try{
    // Draft inspection must not pass through the strict executable reader.
    // Preserve absent data; omit only the selected numerical lowering in Model.
    const source=model.commonModel?{modelo:{...model.commonModel,id:model.id,nombre:model.nombre,
      motores:{...model.commonModel.motores,derivedExecution:undefined}}}:modelRequest(model);
    if('modelo' in source)body=JSON.stringify(source.modelo);
  }catch{/* Unbound symbolic models have no executable assessment request. */}
  const [state,setState]=useState<{body:string;assessment?:ModelAssessment;error?:Error}|null>(null);
  useEffect(()=>{
    if(!body)return;
    const controller=new AbortController();
    requestAssessment(JSON.parse(body),controller.signal,false).then(assessment=>{if(!controller.signal.aborted)setState({body,assessment});})
      .catch(error=>{if(!controller.signal.aborted)setState({body,error});});
    return()=>controller.abort();
  },[body]);
  const current=state?.body===body?state:null;
  // This inspection reads the physical model without its selected solver formulation, so its verdict would deny a model that Solve does run.
  const selected=!!(model.commonModel?.motores.derivedExecution||model.derivedSelection);
  if(selected&&current?.assessment?.structure.status==='unsupported')return <p className={styles.assessment}>A solver formulation is selected for this model. Solve checks it together with its data.</p>;
  // Initialization and certification belong to Solve and Results; a draft shows only its structure.
  if(!current)return <p className={styles.assessment} role="status">{body?'Checking whether these equations can be solved…':empty?'Add a component in Assumptions to start. The law below is written for any component i.':'These equations are not connected to a solver yet.'}</p>;
  return <>{current.error&&<p role="alert">{problemText(current.error,names)}</p>}
    <AssessmentText assessment={current.assessment} error={current.error} only={['structure']} names={names}/></>;
}
