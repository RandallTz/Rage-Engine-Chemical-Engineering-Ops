/** Operations that place a balance on a body and close its sides. Python replays and checks every one; this file only writes them. */
import {currentExpression,type EquationFamily,type EquationOperation,type EquationWorkbenchReport,type ExpressionDraft} from './equationWorkbench';
import type {SideKind} from '../../motores/resultados/spatial';

export const SPATIAL_OPERATIONS=[['declare_fourier_law',"Fourier's law"],['declare_spatial_domain','Body and its sides'],['expand_spatial_operators','Write in coordinates'],['declare_condition','Condition on a side or at the start']] as const;
/** The flux law of matter is the diffusion relation of the right panel, so only the energy balance records one here. */
export const spatialOperationsOf=(family:EquationFamily)=>SPATIAL_OPERATIONS.filter(([kind])=>kind!=='declare_fourier_law'||family==='energy');
export const isSpatialOperation=(kind:string)=>SPATIAL_OPERATIONS.some(([value])=>value===kind);
export type SideCondition=SideKind;
/** The place of an initial condition, next to the sides. A side name starts with a letter. */
export const START='@start';
export type AxisDraft={coordinate:'x'|'y'|'z';lower:string;upper:string;names:[string,string]};
export type SpatialDraft={flux:string;potential:string;coefficient:ExpressionDraft;unit:string;axes:AxisDraft[];domain:string;side:string;condition:SideCondition;value:ExpressionDraft;exchange:ExpressionDraft;instant:string;instantUnit:string};
export const AXES:AxisDraft[]=[{coordinate:'x',lower:'0',upper:'',names:['left','right']},{coordinate:'y',lower:'0',upper:'',names:['bottom','top']},{coordinate:'z',lower:'0',upper:'',names:['back','front']}];
export const emptySpatialDraft=():SpatialDraft=>({flux:'',potential:'',coefficient:{text:''},unit:'cm',axes:AXES.slice(0,2).map(row=>({...row})),domain:'',side:'',condition:'value',value:{text:''},exchange:{text:''},instant:'0',instantUnit:'s'});

type Report=EquationWorkbenchReport;
const applied=(report:Report)=>report.definition.operations.slice(0,report.definition.cursor).map((operation,index)=>({id:`operation.${index+1}`,operation}));
const idOf=(report:Report,name:string)=>report.quantities.find(q=>q.name===name)?.id;
export type FluxLaw={id:string;/** The balance that still contains the flux. */sources:string[];flux:string;potential:string};
/** The flux law recorded for a family, and the balance written in coordinates. */
export function spatialState(report:Report,family:EquationFamily='energy'){
  const rows=applied(report).filter(row=>row.operation.family===family),fourier=rows.filter(row=>row.operation.kind==='declare_fourier_law').at(-1);
  const balance=report.equations.filter(row=>row.family===family&&row.kind==='balance'&&row.current&&row.id.startsWith('operation.')).at(-1);
  const law=family==='matter'?diffusionLaw(report,rows):fourier&&{id:fourier.id,sources:fourier.operation.sources??[],flux:fourier.operation.symbol!,potential:fourier.operation.potential!};
  return {law,balance:balance?.id,domains:report.spatial?.domains??[],domainOperations:applied(report).filter(row=>row.operation.kind==='declare_spatial_domain').map(row=>row.id)};
}
/** A field of the body, steady or in time. */
const FIELD=/^[A-Za-z]\w*\((x|y|z)(, (x|y|z))*(, t)?\)$/;
/** Fick's law with the reductions recorded on it (what each quantity depends on, properties): the last one is the law of the sides. */
function diffusionLaw(report:Report,rows:ReturnType<typeof applied>):FluxLaw|undefined{
  const first=report.equations.find(row=>row.family==='matter'&&row.id.endsWith('.fick'));if(!first)return undefined;
  const chain=[first.id];for(const {id,operation} of rows)if(operation.sources?.some(source=>chain.includes(source))&&['change_dependencies','apply_zero','substitute'].includes(operation.kind))chain.push(id);
  const scope=first.id.split('.')[1],flux=report.quantities.find(q=>q.name.startsWith(`j__${scope}__`)&&q.unit!==null&&/^\w+\([^()]*\)$/.test(q.name)),potential=report.quantities.filter(q=>q.name.startsWith(`rho__${scope}__`)&&FIELD.test(q.name)).sort((a,b)=>a.name.length-b.name.length)[0];
  return flux&&potential&&chain.length>1?{id:chain.at(-1)!,sources:[first.id.replace(/\.fick$/,'.local')],flux:flux.id,potential:potential.id}:undefined;
}
/** Heat flux densities of the local balance: the normal traces and derivatives of a flux are not fluxes of the body. */
export const fluxQuantities=(report:Report)=>report.quantities.filter(q=>/^heat_flux/.test(q.name));
export const fieldQuantities=(report:Report)=>report.quantities.filter((q,index,all)=>q.unit==='K'&&FIELD.test(q.name)&&all.findIndex(other=>other.name===q.name)===index);
/** The only possible quantity needs no choice. */
export const chosen=(id:string,options:{id:string}[])=>id||(options.length===1?options[0].id:'');
/** Sides of a body without a recorded condition for the balance of a family. */
export function openSides(report:Report,domain:string,family:EquationFamily='energy'){
  const closed=new Set(applied(report).filter(row=>row.operation.kind==='declare_condition'&&row.operation.family===family&&row.operation.domains?.[0]===domain).map(row=>row.operation.boundary));
  return report.spatial?.domains.find(d=>d.id===domain)?.parts.filter(part=>!closed.has(part.name)).map(part=>part.name)??[];
}

/** Whether the balance of a family has its value at the start. */
export const hasStart=(report:Report,domain:string,family:EquationFamily='energy')=>applied(report).some(({operation:op})=>op.kind==='declare_condition'&&op.conditionKind==='initial'&&op.family===family&&op.domains?.[0]===domain);

export type Step=(report:Report)=>EquationOperation;
/** The recorded operations of one choice of the user, or the reason why they cannot be written yet. A flux or convection
 * condition is three operations: the condition on the flux, the flux law on that side, and its substitution. */
export function spatialSteps(kind:string,draft:SpatialDraft,report:Report,inputs:string[],reason:string,family:EquationFamily='energy'):Step[]|string{
  const text=(d:ExpressionDraft)=>currentExpression(d,report.quantities).trim(),why=reason.trim(),state=spatialState(report,family);
  if(kind==='declare_fourier_law'){
    if(inputs.length!==1)return 'Select the local energy balance on the left.';
    const flux=chosen(draft.flux,fluxQuantities(report)),potential=chosen(draft.potential,fieldQuantities(report));
    if(!flux||!potential||!text(draft.coefficient))return 'Choose the heat flux, the temperature field and the thermal conductivity.';
    if(!why)return 'Give the physical reason.';
    return [()=>({kind,family,sources:inputs,symbol:flux,potential,coefficient:text(draft.coefficient),reason:why})];
  }
  if(kind==='declare_spatial_domain'){
    if(inputs.length!==1)return 'Select the balance on the left.';
    const coordinates=draft.axes.map(axis=>idOf(report,axis.coordinate));
    if(coordinates.some(id=>!id))return 'The balance has no space coordinates.';
    if(draft.axes.some(axis=>!axis.lower.trim()||!axis.upper.trim()))return 'Give both ends of every coordinate.';
    const names=draft.axes.flatMap(axis=>axis.names.map(name=>name.trim()));
    if(names.some(name=>!/^[A-Za-z][A-Za-z0-9_]{0,40}$/.test(name))||new Set(names).size!==names.length)return 'Every side needs its own name: a letter, then letters, digits or _.';
    if(!why)return 'Give the physical reason.';
    return [()=>({kind,family,sources:inputs,chart:'cartesian',coordinates:coordinates as string[],intervals:draft.axes.map(axis=>({lower:axis.lower.trim(),upper:axis.upper.trim(),lowerOpen:false,upperOpen:false,endpointUnit:draft.unit.trim()||'m'})),
      parts:draft.axes.flatMap((axis,n)=>(['lower','upper'] as const).map((end,k)=>({name:axis.names[k].trim(),coordinate:coordinates[n] as string,end}))),reason:why})];
  }
  const domain=draft.domain||state.domainOperations.at(-1);
  if(!domain)return 'Record the body and its sides first.';
  if(kind==='expand_spatial_operators')return inputs.length===1?[()=>({kind,family,sources:inputs,domains:[domain]})]:'Select the balance that contains the divergence.';
  if(kind!=='declare_condition')return 'Choose an operation.';
  if(!state.law||!state.balance)return family==='matter'?'Choose a Fick relation under “Diffusion relation” and record in it and in the balance what the concentration and the properties depend on (Change dependencies) first: only on the coordinates when the state is steady, also on t when it changes.':"Record Fourier's law and substitute it in the balance first.";
  if(!draft.side)return 'Choose a side, or the start.';
  const law=state.law,balance=state.balance,field=law.potential,value=text(draft.value);
  if(draft.side===START){
    const time=idOf(report,'t'),name=report.quantities.find(q=>q.id===field)?.name;
    if(!time||!name?.endsWith(', t)'))return 'The field does not depend on time in this model, so it has no value at the start.';
    if(!value)return 'Give the value at the start.';
    if(!draft.instant.trim())return 'Give the instant at which the time begins.';
    if(!why)return 'Give the physical reason.';
    return [()=>({kind,family,conditionKind:'initial',sources:[balance],domains:[domain],symbol:field,time,instant:draft.instant.trim(),instantUnit:draft.instantUnit.trim()||'s',right:value,reason:why})];
  }
  if(draft.condition!=='closed'&&!value)return draft.condition==='flux'?'Give the flux.':'Give the value on the side.';
  if(draft.condition==='exchange'&&!text(draft.exchange))return 'Give the transfer coefficient.';
  if(!why)return 'Give the physical reason.';
  const common={kind,family,domains:[domain],boundary:draft.side,reason:why};
  if(draft.condition==='value')return [()=>({...common,conditionKind:'dirichlet',sources:[balance],symbol:field,right:value})];
  if(draft.condition==='closed')return [()=>({...common,conditionKind:'neumann',form:'gradient',sources:[balance],symbol:field,right:'0'})];
  const condition:EquationOperation={...common,form:'flux',sources:law.sources,symbol:law.flux,right:value,...(draft.condition==='flux'?{conditionKind:'neumann'}:{conditionKind:'robin',potential:field,coefficient:text(draft.exchange)})};
  let at=0;const end=report.spatial?.domains.find(d=>d.id===domain)?.parts.find(p=>p.name===draft.side);
  return [()=>condition,
    current=>{at=current.definition.cursor;return {kind:'restrict_to_boundary',family,sources:[law.id],domains:[domain],boundary:draft.side,form:'flux'};},
    current=>{
      const flux=report.quantities.find(q=>q.id===law.flux)?.name;
      const normal=current.quantities.find(q=>q.name===`NormalComponent(${flux}, ${end?.coordinate}, ${end?.point}, ${end?.outwardNormal})`)?.id;
      if(!normal)throw new Error('The flux on this side was not found.');
      return {kind:'substitute',family,sources:[`operation.${at}`],relation:`operation.${at+1}`,symbol:normal};
    }];
}
/** Form values of a recorded operation, for its edit. An operation written elsewhere may have a form that this panel does not have. */
export function spatialDraftOf(op:EquationOperation,report:Report,shown:(text?:string)=>ExpressionDraft):SpatialDraft|undefined{
  const draft=emptySpatialDraft(),name=(id:string)=>report.quantities.find(q=>q.id===id)?.name;
  if(op.kind==='declare_fourier_law')return {...draft,flux:op.symbol??'',potential:op.potential??'',coefficient:shown(op.coefficient)};
  if(op.kind==='expand_spatial_operators')return {...draft,domain:op.domains?.[0]??''};
  if(op.kind==='declare_spatial_domain'){
    const units=new Set(op.intervals!.map(i=>i.endpointUnit??'m'));
    if(op.chart!=='cartesian'||units.size!==1||op.intervals!.some(i=>i.lowerOpen||i.upperOpen))return undefined;
    const axes=op.coordinates!.map((id,n)=>({coordinate:name(id) as AxisDraft['coordinate'],lower:op.intervals![n].lower,upper:op.intervals![n].upper,names:(['lower','upper'] as const).map(end=>op.parts!.find(p=>p.coordinate===id&&p.end===end)?.name??'') as [string,string]}));
    return axes.every(axis=>['x','y','z'].includes(axis.coordinate))?{...draft,unit:[...units][0],axes}:undefined;
  }
  if(op.conditionKind==='initial')return {...draft,domain:op.domains?.[0]??'',side:START,value:shown(op.right),instant:op.instant??'0',instantUnit:op.instantUnit??'s'};
  const condition:SideCondition|undefined=op.conditionKind==='dirichlet'?'value':op.conditionKind==='neumann'&&op.form==='gradient'&&op.right==='0'?'closed':op.conditionKind==='neumann'&&op.form==='flux'?'flux':op.conditionKind==='robin'&&op.form==='flux'?'exchange':undefined;
  return condition&&{...draft,domain:op.domains?.[0]??'',side:op.boundary??'',condition,value:shown(op.right),exchange:shown(op.coefficient)};
}
