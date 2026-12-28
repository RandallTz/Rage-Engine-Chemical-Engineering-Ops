'use client';

import { createContext, useContext, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import styles from '../motor/motor.module.css';
import balanceStyles from '../motor/balances.module.css';
import { DynamicInventoryControls, DynamicInventoryDevelopment } from './DynamicModelDefinition';
import MomentumCoupling from './MomentumCoupling';
import {usePhysicalModel} from './DynamicModelDefinition';
import {EquationWorkbenchProvider,EquationOperationControls,EquationSystemDevelopment,useEquationWorkbench} from './EquationWorkbenchPanel';
import ModelDomainControls from './ModelDomainControls';
import ModelReadiness from './ModelReadiness';
import {ModelAssessmentText} from './AssessmentText';
import ui from './equationWorkbench.module.css';
import {TemplatePorts,IndexedStages} from '../motor/ModelAssumptions';
import FlowsheetDiagram from './FlowsheetDiagram';

const ConfigurationContext=createContext<{open:boolean;content:ReactNode}|null>(null);
export function ModelConfigurationProvider({open,content,children}:{open:boolean;content:ReactNode;children:ReactNode}){
  return <ConfigurationContext.Provider value={{open,content}}>{children}</ConfigurationContext.Provider>;
}
function ConfigurationControls({initiallyOpen,children}:{initiallyOpen:boolean;children:ReactNode}){
  const [open,setOpen]=useState(initiallyOpen);
  return <details className={styles.configurationControls} open={open} onToggle={event=>setOpen(event.currentTarget.open)}><summary>Physical system</summary>{open&&<div className={styles.configurationContent}>{children}</div>}</details>;
}

/** Keeps the development column at its last height while the equations are replayed after a change,
 * so the page does not collapse and move the assumption the user has just edited. */
function DevelopmentColumn({label,children}:{label:string;children:ReactNode}){
  const column=useRef<HTMLElement>(null),height=useRef(0),context=useEquationWorkbench();
  const waiting=!!context?.model&&!context.report&&!context.error;
  useLayoutEffect(()=>{
    const element=column.current;if(!element)return;
    element.style.minHeight=waiting&&height.current?`${height.current}px`:'';
    if(!waiting)height.current=element.offsetHeight;
  });
  return <section ref={column} className={styles.equations} aria-label={label} aria-busy={waiting||undefined}>{children}</section>;
}

/** The only Model worksheet. Storage and scientific families supply content,
 * never another layout. All examples and saved models pass through this shell. */
export function ModelVolumeTabs({volumes,active,select}:{volumes:{id:string;name:string}[];active:string;select:(id:string)=>void}){
  const model=usePhysicalModel();
  const connections=model?.ensamblaje?.corrientes.map(stream=>({id:String(stream.id),name:stream.nombre,from:stream.desde,to:stream.hasta}))??model?.redTermodinamica?.solicitud.corrientes.map(stream=>({id:stream.id,name:stream.id,from:stream.desde,to:stream.hasta}))??[];
  const name=(id:string|null)=>id===null?'Surroundings':volumes.find(volume=>volume.id===id)?.name??id;
  return <section className={ui.structure} aria-label="Physical regions and connections"><header><h3>Physical regions</h3><p>Each region owns its balances and assumptions. Select one to inspect its derivation.</p></header><nav className={ui.regions} aria-label="Model volumes">{volumes.map((volume,index)=><button key={volume.id} aria-label={`Select region ${volume.name}`} aria-pressed={volume.id===active} onClick={()=>select(volume.id)}><span>Region {index+1} · v{index+1}</span><strong>{volume.name}</strong></button>)}</nav>{connections.length>0&&<details><summary>Connections · {connections.length}</summary><ul className={ui.connections}>{connections.map(connection=><li key={connection.id}><button disabled={connection.from===null} onClick={()=>connection.from&&select(connection.from)}>{name(connection.from)}</button><span>↔ <small>{connection.name}</small> ↔</span><button disabled={connection.to===null} onClick={()=>connection.to&&select(connection.to)}>{name(connection.to)}</button></li>)}</ul><p>Connections identify shared transport. Their laws and boundary conditions determine the transported quantities; a connection alone does not impose a pressure loss.</p></details>}</section>;
}
export default function ModelWorksheet({family,label,assumptions,variables,settings,children}:{
  family:'materia'|'energia'|'termodinamica'|'momento'|'senal';label:string;
  assumptions:ReactNode;variables?:ReactNode;settings?:ReactNode;children:ReactNode;
}){
  const configuration=useContext(ConfigurationContext);
  const physicalModel=usePhysicalModel();
  const flowsheet=physicalModel?.commonModel?.flowsheet;
  const typed=!!physicalModel;
  // Family map. 'senal' is the Signal family of designed control rows (dec-control-surface);
  // it has no balance view, so the physical producers below receive only the four physical views.
  const equationFamily=family==='materia'?'matter':family==='momento'?'momentum':family==='energia'?'energy':family==='senal'?'signal':'thermodynamics';
  const aria=family==='materia'?'Equation assumptions':family==='energia'?'Energy assumptions':family==='termodinamica'?'Thermodynamic assumptions':family==='senal'?'Signal assumptions':'Momentum assumptions';
  return <EquationWorkbenchProvider family={equationFamily}><div className={styles.layout} data-model-worksheet="canonical" data-family={family}>
    <DevelopmentColumn label={label}>{flowsheet?<><h2>Recorded equipment formulations</h2><p>Each instance retains the recorded equations and assumptions of its referenced template. Python prepares their connected formulation in Transform.</p><ul>{flowsheet.instances.map(instance=><li key={instance.id}>{instance.id} · {instance.template}</li>)}</ul></>:<>{physicalModel&&<ModelAssessmentText model={physicalModel}/>} {typed?<EquationSystemDevelopment/>:children}{!typed&&family!=='senal'&&<><MomentumCoupling family={family}/><DynamicInventoryDevelopment family={family}/></>}</>}</DevelopmentColumn>
    <aside className={`${styles.assumptions} ${styles.operationsPanel}`} aria-label={aria}>
      <header><div><h2>Assumptions</h2><p className={styles.groupHint}>{physicalModel?.ensamblaje?.volumenes.find(v=>v.id===(physicalModel.volumenActivo??physicalModel.ensamblaje?.volumenes[0]?.id))?.nombre??'Selected physical region'} · {equationFamily}</p><p className={styles.groupHint}>Changes apply to this region and family. Viewing equations does not change the model.</p></div></header>
      {!flowsheet&&<ModelReadiness/>}
      <TemplatePorts template={physicalModel?.commonModel?.template}/>
      <IndexedStages model={physicalModel?.commonModel}/>
      {physicalModel?.commonModel?.flowsheet&&<FlowsheetDiagram model={physicalModel}/>}
      {!flowsheet&&<div className={family==='materia'||family==='momento'?undefined:`${balanceStyles.supuestos} ${balanceStyles.operacionesEnergia} ${styles.assumptionBody}`}>{assumptions}</div>}
      {typed&&!flowsheet&&<EquationOperationControls/>}
      {!flowsheet&&<ModelDomainControls/>}
      {configuration&&<ConfigurationControls key={String(configuration.open)} initiallyOpen={configuration.open}>{configuration.content}</ConfigurationControls>}
      {settings&&<div className={styles.configurationContent}>{settings}</div>}
      {!flowsheet&&family!=='senal'&&<DynamicInventoryControls family={family}/>}
    </aside>
    {!typed&&variables}
  </div></EquationWorkbenchProvider>;
}
