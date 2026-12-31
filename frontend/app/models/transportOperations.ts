/** Operations that carry a quantity with a given flow and close its fluxes (D1). Python replays and checks every one; this file only writes them. */
import {currentExpression,type EquationFamily,type EquationOperation,type EquationWorkbenchReport,type ExpressionDraft} from './equationWorkbench';

export const TRANSPORT_OPERATIONS=[['sum_components','Balance of the total mass'],['declare_velocity','Given velocity'],['reduce_advection','Take the velocity out of the divergence'],['apply_heat_capacity','Write with the temperature'],['declare_flux_law','Flux law'],['declare_flux_condition','Condition on a total or diffusive flux']] as const;
export const transportOperationsOf=(family:EquationFamily)=>TRANSPORT_OPERATIONS.filter(([kind])=>kind!==(family==='matter'?'apply_heat_capacity':'sum_components'));
export const isTransportOperation=(kind:string)=>TRANSPORT_OPERATIONS.some(([value])=>value===kind);
export type Closes=NonNullable<EquationOperation['closes']>;
export type Chart=NonNullable<EquationOperation['chart']>;
export const CHART_AXES:Record<Chart,[string,string,string]>={cartesian:['x','y','z'],cylindrical:['r','phi','z'],spherical:['r','theta','phi']};
/** Exactly what each condition closes, in the words of the panel. */
export const CLOSES:[Closes,string,string][]=[
  ['inlet','Inlet','Total flux, carried plus diffusive: it equals what the entering stream carries.'],
  ['outlet','Outlet','Diffusive flux only: it is zero. What the flow carries leaves freely.'],
  ['closed','Closed side','Total flux, carried plus diffusive: no net flux of this quantity crosses this side.'],
  ['total','Given total flux','Total flux, carried plus diffusive: it has the value below.'],
  ['diffusive','Given diffusive flux','Diffusive flux only: it has the value below. What the flow carries is not part of it.']];
export type Direction='same'|'axes'|'tensor';
/** Coefficients of each kind of flux law, by the axes they join. */
export const TERMS:Record<Direction,[number,number][]>={same:[[0,0]],axes:[[0,0],[1,1],[2,2]],tensor:[[0,0],[1,1],[2,2],[0,1],[0,2],[1,2]]};
export type TransportDraft={quantity:string;chart:Chart;components:ExpressionDraft[];relation:string;potential:ExpressionDraft;temperature:string;coefficient:ExpressionDraft;direction:Direction;domain:string;side:string;closes:Closes;value:ExpressionDraft};
export const emptyTransportDraft=():TransportDraft=>({quantity:'',chart:'cartesian',components:['0','0','0','0','0','0'].map(text=>({text})),relation:'',potential:{text:''},temperature:'',coefficient:{text:''},direction:'same',domain:'',side:'',closes:'inlet',value:{text:''}});

type Report=EquationWorkbenchReport;
type Quantity=Report['quantities'][number];
const once=(rows:Quantity[])=>rows.filter((q,index)=>rows.findIndex(other=>other.name===q.name)===index);
const field=/^[A-Za-z]\w*\((x|y|z|r)(, (x|y|z|r|t))*\)$/;
/** The quantities that each operation can act on. The names only shorten the list; Python decides. */
export function transportQuantities(kind:string,report:Report,family:EquationFamily):Quantity[]{
  const rows=once(report.quantities),starts=(...names:string[])=>rows.filter(q=>names.some(name=>q.name.startsWith(name))&&!/^\w+\(.*\(/.test(q.name));
  if(kind==='sum_components')return starts('rho_mixture__');
  if(kind==='declare_velocity')return starts(family==='energy'?'velocity_energy__':'v__');
  if(kind==='declare_flux_law')return starts(family==='energy'?'heat_flux_energy__':'j__');
  if(kind==='apply_heat_capacity')return starts('h_specific__','u_specific__');
  if(kind==='temperature')return rows.filter(q=>q.unit==='K'&&field.test(q.name));
  return rows.filter(q=>field.test(q.name)&&!/^(v_|velocity|heat_flux|j__|boundary|D__|g__|c__)/.test(q.name));
}
export const only=(id:string,options:{id:string}[])=>id||(options.length===1?options[0].id:'');
export const massBalances=(report:Report)=>report.equations.filter(row=>row.family==='matter'&&row.kind==='balance'&&row.id.startsWith('operation.'));
/** Curved coordinates are offered once the model has a body on them: the components belong to the chart of the body. */
export const chartsOf=(report:Report):Chart[]=>[...new Set<Chart>(['cartesian',...(report.spatial?.domains.map(d=>d.chart)??[])])];
const bodies=(report:Report)=>report.definition.operations.slice(0,report.definition.cursor).flatMap((op,index)=>op.kind==='declare_spatial_domain'?[`operation.${index+1}`]:[]);
export const bodyOf=(draft:TransportDraft,report:Report)=>draft.domain||bodies(report).at(-1)||'';

export type Step=(report:Report)=>EquationOperation;
/** The recorded operations of one choice, or the reason why they cannot be written yet. A velocity and a flux law are recorded and then substituted. */
export function transportSteps(kind:string,draft:TransportDraft,report:Report,inputs:string[],reason:string,family:EquationFamily):Step[]|string{
  const text=(d:ExpressionDraft)=>currentExpression(d,report.quantities).trim(),why=reason.trim(),quantity=only(draft.quantity,transportQuantities(kind,report,family));
  if(kind==='sum_components'?!inputs.length:inputs.length!==1)return kind==='sum_components'?'Select the fundamental balance of every component on the left.':'Select one balance on the left.';
  if(kind==='reduce_advection')return draft.relation?[()=>({kind,family,sources:inputs,relation:draft.relation})]:'Select the balance of the total mass, with the same velocity substituted in it.';
  const recordedThenSubstituted=(operation:EquationOperation):Step[]=>[()=>operation,current=>({kind:'substitute',family,sources:inputs,relation:`operation.${current.definition.cursor}`,symbol:operation.symbol!})];
  if(kind!=='declare_flux_condition'&&!quantity)return 'Choose the quantity.';
  if(kind==='declare_velocity'){
    const components=draft.components.slice(0,3).map(text);
    if(components.some(c=>!c))return 'Give the three components. Write 0 along an axis without flow.';
    return why?recordedThenSubstituted({kind,family,sources:inputs,symbol:quantity,chart:draft.chart,components,reason:why}):'Give the physical reason.';
  }
  if(kind==='declare_flux_law'){
    const components=TERMS[draft.direction].map((_,n)=>text(draft.components[n]));
    if(!text(draft.potential)||components.some(c=>!c))return 'Give the potential and every coefficient. Write 0 along an axis whose flux is neglected.';
    return why?recordedThenSubstituted({kind,family,sources:inputs,symbol:quantity,potential:text(draft.potential),components,...(draft.direction==='same'?{}:{chart:draft.chart}),reason:why}):'Give the physical reason.';
  }
  if(kind==='sum_components')return why?[()=>({kind,family,sources:inputs,symbol:quantity,reason:why})]:'Give the physical reason.';
  if(kind==='apply_heat_capacity'){
    const potential=only(draft.temperature,transportQuantities('temperature',report,family));
    if(!potential||!text(draft.coefficient))return 'Choose the temperature and give the heat capacity.';
    return why?[()=>({kind,family,sources:inputs,symbol:quantity,potential,coefficient:text(draft.coefficient),reason:why})]:'Give the physical reason.';
  }
  const domain=bodyOf(draft,report),carried=only(draft.quantity,transportQuantities('carried',report,family)),given=['inlet','total','diffusive'].includes(draft.closes);
  if(!domain)return 'Record the body and its sides first.';
  if(!draft.side)return 'Choose a side.';
  if(draft.closes==='inlet'&&!carried)return 'Choose the quantity that the stream carries.';
  if(given&&!text(draft.value))return draft.closes==='inlet'?'Give its value in the entering stream.':'Give the flux that leaves the body.';
  return why?[()=>({kind,family,sources:inputs,domains:[domain],boundary:draft.side,closes:draft.closes,...(draft.closes==='inlet'?{symbol:carried}:{}),...(given?{right:text(draft.value)}:{}),reason:why})]:'Give the physical reason.';
}
/** Form values of a recorded operation, for its edit. */
export function transportDraftOf(op:EquationOperation,shown:(text?:string)=>ExpressionDraft):TransportDraft{
  const draft=emptyTransportDraft(),count=op.components?.length;
  return {...draft,quantity:op.symbol??'',chart:op.chart??'cartesian',components:draft.components.map((empty,n)=>op.components?.[n]!==undefined?shown(op.components[n]):empty),relation:op.relation??'',
    potential:shown(op.kind==='declare_flux_law'?op.potential:''),temperature:op.kind==='apply_heat_capacity'?op.potential??'':'',coefficient:shown(op.coefficient),direction:op.kind!=='declare_flux_law'||count===1?'same':count===3?'axes':'tensor',
    domain:op.domains?.[0]??'',side:op.boundary??'',closes:op.closes??'inlet',value:shown(op.right)};
}
