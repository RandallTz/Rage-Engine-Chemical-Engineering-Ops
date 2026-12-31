/** Operations that place a balance on a body and close its sides. Python replays and checks every one; this file only writes them. */
import {currentExpression,type EquationOperation,type EquationWorkbenchReport,type ExpressionDraft} from './equationWorkbench';

export const SPATIAL_OPERATIONS=[['declare_fourier_law',"Fourier's law"],['declare_spatial_domain','Body and its sides'],['expand_spatial_operators','Write in coordinates'],['declare_condition','Condition on a side']] as const;
export const isSpatialOperation=(kind:string)=>SPATIAL_OPERATIONS.some(([value])=>value===kind);
export type SideCondition='temperature'|'insulated'|'flux'|'convection';
export type AxisDraft={coordinate:'x'|'y'|'z';lower:string;upper:string;names:[string,string]};
export type SpatialDraft={flux:string;potential:string;coefficient:ExpressionDraft;unit:string;axes:AxisDraft[];domain:string;side:string;condition:SideCondition;value:ExpressionDraft;exchange:ExpressionDraft};
export const AXES:AxisDraft[]=[{coordinate:'x',lower:'0',upper:'',names:['left','right']},{coordinate:'y',lower:'0',upper:'',names:['bottom','top']},{coordinate:'z',lower:'0',upper:'',names:['back','front']}];
export const emptySpatialDraft=():SpatialDraft=>({flux:'',potential:'',coefficient:{text:''},unit:'cm',axes:AXES.slice(0,2).map(row=>({...row})),domain:'',side:'',condition:'temperature',value:{text:''},exchange:{text:''}});

type Report=EquationWorkbenchReport;
const applied=(report:Report)=>report.definition.operations.slice(0,report.definition.cursor).map((operation,index)=>({id:`operation.${index+1}`,operation}));
const idOf=(report:Report,name:string)=>report.quantities.find(q=>q.name===name)?.id;
/** The last recorded Fourier law, the balance it was recorded on and the balance written in coordinates. */
export function spatialState(report:Report){
  const rows=applied(report).filter(row=>row.operation.family==='energy'),last=(kind:string)=>rows.filter(row=>row.operation.kind===kind).at(-1);
  const fourier=last('declare_fourier_law'),balance=report.equations.filter(row=>row.family==='energy'&&row.kind==='balance'&&row.current&&row.id.startsWith('operation.')).at(-1);
  const domains=report.spatial?.domains??[];
  return {fourier,balance:balance?.id,domains,domainOperations:rows.filter(row=>row.operation.kind==='declare_spatial_domain').map(row=>row.id)};
}
/** Heat flux densities of the local balance: the normal traces and derivatives of a flux are not fluxes of the body. */
export const fluxQuantities=(report:Report)=>report.quantities.filter(q=>/^heat_flux/.test(q.name));
export const fieldQuantities=(report:Report)=>report.quantities.filter((q,index,all)=>q.unit==='K'&&/^[A-Za-z]\w*\((x|y|z)(, (x|y|z))*\)$/.test(q.name)&&all.findIndex(other=>other.name===q.name)===index);
/** The only possible quantity needs no choice. */
export const chosen=(id:string,options:{id:string}[])=>id||(options.length===1?options[0].id:'');
/** Sides of the last body without a recorded condition. */
export function openSides(report:Report,domain:string){
  const closed=new Set(applied(report).filter(row=>row.operation.kind==='declare_condition'&&row.operation.domains?.[0]===domain).map(row=>row.operation.boundary));
  return report.spatial?.domains.find(d=>d.id===domain)?.parts.filter(part=>!closed.has(part.name)).map(part=>part.name)??[];
}

export type Step=(report:Report)=>EquationOperation;
const FAMILY='energy' as const;
/** The recorded operations of one choice of the user, or the reason why they cannot be written yet. A flux or convection
 * condition is three operations: the condition on the heat flux, Fourier's law on that side, and its substitution. */
export function spatialSteps(kind:string,draft:SpatialDraft,report:Report,inputs:string[],reason:string):Step[]|string{
  const text=(d:ExpressionDraft)=>currentExpression(d,report.quantities).trim(),why=reason.trim(),state=spatialState(report);
  if(kind==='declare_fourier_law'){
    if(inputs.length!==1)return 'Select the local energy balance on the left.';
    const flux=chosen(draft.flux,fluxQuantities(report)),potential=chosen(draft.potential,fieldQuantities(report));
    if(!flux||!potential||!text(draft.coefficient))return 'Choose the heat flux, the temperature field and the thermal conductivity.';
    if(!why)return 'Give the physical reason.';
    return [()=>({kind,family:FAMILY,sources:inputs,symbol:flux,potential,coefficient:text(draft.coefficient),reason:why})];
  }
  if(kind==='declare_spatial_domain'){
    if(inputs.length!==1)return 'Select the energy balance on the left.';
    const coordinates=draft.axes.map(axis=>idOf(report,axis.coordinate));
    if(coordinates.some(id=>!id))return 'The balance has no space coordinates.';
    if(draft.axes.some(axis=>!axis.lower.trim()||!axis.upper.trim()))return 'Give both ends of every coordinate.';
    const names=draft.axes.flatMap(axis=>axis.names.map(name=>name.trim()));
    if(names.some(name=>!/^[A-Za-z][A-Za-z0-9_]{0,40}$/.test(name))||new Set(names).size!==names.length)return 'Every side needs its own name: a letter, then letters, digits or _.';
    if(!why)return 'Give the physical reason.';
    return [()=>({kind,family:FAMILY,sources:inputs,chart:'cartesian',coordinates:coordinates as string[],intervals:draft.axes.map(axis=>({lower:axis.lower.trim(),upper:axis.upper.trim(),lowerOpen:false,upperOpen:false,endpointUnit:draft.unit.trim()||'m'})),
      parts:draft.axes.flatMap((axis,n)=>(['lower','upper'] as const).map((end,k)=>({name:axis.names[k].trim(),coordinate:coordinates[n] as string,end}))),reason:why})];
  }
  const domain=draft.domain||state.domainOperations.at(-1);
  if(!domain)return 'Record the body and its sides first.';
  if(kind==='expand_spatial_operators')return inputs.length===1?[()=>({kind,family:FAMILY,sources:inputs,domains:[domain]})]:'Select the energy balance that contains the divergence.';
  if(kind!=='declare_condition')return 'Choose an operation.';
  if(!state.fourier||!state.balance)return "Record Fourier's law and substitute it in the balance first.";
  if(!draft.side)return 'Choose a side.';
  const law=state.fourier,balance=state.balance,temperature=law.operation.potential!,value=text(draft.value);
  if(draft.condition!=='insulated'&&!value)return draft.condition==='flux'?'Give the heat flux.':'Give the temperature.';
  if(draft.condition==='convection'&&!text(draft.exchange))return 'Give the heat transfer coefficient.';
  if(!why)return 'Give the physical reason.';
  const common={kind,family:FAMILY,domains:[domain],boundary:draft.side,reason:why};
  if(draft.condition==='temperature')return [()=>({...common,conditionKind:'dirichlet',sources:[balance],symbol:temperature,right:value})];
  if(draft.condition==='insulated')return [()=>({...common,conditionKind:'neumann',form:'gradient',sources:[balance],symbol:temperature,right:'0'})];
  const condition:EquationOperation={...common,form:'flux',sources:law.operation.sources,symbol:law.operation.symbol,right:value,...(draft.condition==='flux'?{conditionKind:'neumann'}:{conditionKind:'robin',potential:temperature,coefficient:text(draft.exchange)})};
  let at=0;const end=report.spatial?.domains.find(d=>d.id===domain)?.parts.find(p=>p.name===draft.side);
  return [()=>condition,
    current=>{at=current.definition.cursor;return {kind:'restrict_to_boundary',family:FAMILY,sources:[law.id],domains:[domain],boundary:draft.side,form:'flux'};},
    current=>{
      const flux=report.quantities.find(q=>q.id===law.operation.symbol)?.name;
      const normal=current.quantities.find(q=>q.name===`NormalComponent(${flux}, ${end?.coordinate}, ${end?.point}, ${end?.outwardNormal})`)?.id;
      if(!normal)throw new Error('The heat flux on this side was not found.');
      return {kind:'substitute',family:FAMILY,sources:[`operation.${at}`],relation:`operation.${at+1}`,symbol:normal};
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
  const condition:SideCondition|undefined=op.conditionKind==='dirichlet'?'temperature':op.conditionKind==='neumann'&&op.form==='gradient'&&op.right==='0'?'insulated':op.conditionKind==='neumann'&&op.form==='flux'?'flux':op.conditionKind==='robin'&&op.form==='flux'?'convection':undefined;
  return condition&&{...draft,domain:op.domains?.[0]??'',side:op.boundary??'',condition,value:shown(op.right),exchange:shown(op.coefficient)};
}
