import type {ContextoMuestraEquilibrio} from './contextoMuestraEquilibrio';
import type {CantidadEstado} from './contratoTermodinamica';
import type {MulticomponentCertificate,MulticomponentRejection,PerfilResolucion,TernaryBranch,TernaryLiquidLiquidRequest,TernaryLiquidLiquidResponse} from './contratoDiagramasEquilibrio';
import {checkCertificate,checkComposition,prepareTernaryRequest,queryDiagram,readTernaryEnvelope,readTernaryFields} from './multicomponentDiagrams';

/** Ternary diagram with its three-liquid regions (F8b, contract revision 1, 27 December 2026).
 * POST /motor/termodinamica/diagramas/ternary-three-liquid (backend/three_liquid_diagrams.py). The request is the
 * ternary liquid-liquid one; the response is that diagram plus the certified triangles. Nothing here computes
 * equilibrium. Description: docs/engine/equilibrium-diagrams.md section 6f. */
export type ThreeLiquidId='liquid-1'|'liquid-2'|'liquid-3';
export type ThreeLiquidTriangle={id:string;phases:{id:ThreeLiquidId;kind:'liquid';composition:Record<string,number>}[];certificate:MulticomponentCertificate;origin:'flash_seed'|'branch_end'};
export type CertifiedTriangle=ThreeLiquidTriangle&{sides:{liquids:[ThreeLiquidId,ThreeLiquidId];branchEnds:{branchId:string;side:'start'|'end';distance:number}[]}[]};
type LiquidLiquid=Extract<TernaryLiquidLiquidResponse,{tieLines:unknown}>;
/** A branch end may stop on the side of a certified triangle instead of at a special point or an incidence. */
export type ThreeLiquidBranch=Omit<TernaryBranch,'ends'>&{ends:(TernaryBranch['ends'][number]|{side:'start'|'end';triangleId:string})[]};
export type TernaryThreeLiquidResult=Omit<LiquidLiquid,'operation'|'branches'>&{operation:'ternary_three_liquid';branches:ThreeLiquidBranch[];
  triangles:CertifiedTriangle[];uncertifiedTriangles:ThreeLiquidTriangle[];seeds:number;failedSeeds:number};
export type TernaryThreeLiquidResponse=(MulticomponentRejection&{operation:'ternary_three_liquid'})|TernaryThreeLiquidResult;

function fail(message:string):never{throw new Error(`Incompatible multicomponent diagram: ${message}.`);}
const LIQUIDS:ThreeLiquidId[]=['liquid-1','liquid-2','liquid-3'],PAIRS=[[0,1],[0,2],[1,2]],ORDERS=[[0,1,2],[0,2,1],[1,0,2],[1,2,0],[2,0,1],[2,1,0]];
/** Contract limits (section 6f): distance of a branch end to its side, and of two triangles that are the same. */
const SIDE_DISTANCE=1e-4,SAME_TRIANGLE=1e-6;
function triangle(t:ThreeLiquidTriangle,ids:string[]){
  if(!t||typeof t.id!=='string'||!t.id||!['flash_seed','branch_end'].includes(t.origin)||!Array.isArray(t.phases)||t.phases.length!==3||t.phases.some((p,k)=>p.id!==LIQUIDS[k]||p.kind!=='liquid'))fail(`triangle ${t?.id}`);
  for(const p of t.phases)checkComposition(p.composition,ids,`triangle ${t.id}/${p.id}`);
  checkCertificate(t.certificate,`triangle ${t.id}`);
}
export function readTernaryThreeLiquid(raw:unknown,s:TernaryLiquidLiquidRequest):TernaryThreeLiquidResponse{
  const ids=readTernaryEnvelope(raw,s,'ternary_three_liquid'),r=raw as TernaryThreeLiquidResponse;
  if(!ids||!('tieLines' in r))return r;
  if(![r.triangles,r.uncertifiedTriangles].every(Array.isArray)||![r.seeds,r.failedSeeds].every(n=>Number.isInteger(n)&&n>=0)||r.failedSeeds>r.seeds)fail('three-liquid structure');
  const byId=new Map(r.triangles.map(t=>[t.id,t]));
  if(new Set([...r.triangles,...r.uncertifiedTriangles].map(t=>t.id)).size!==r.triangles.length+r.uncertifiedTriangles.length)fail('duplicate triangles');
  readTernaryFields(r,ids,byId);
  for(const t of r.triangles){
    triangle(t,ids);
    if(t.certificate.status!=='pass')fail(`triangle ${t.id} is not certified`);
    if(!Array.isArray(t.sides)||t.sides.length!==3||t.sides.some((q,k)=>JSON.stringify(q.liquids)!==JSON.stringify(PAIRS[k].map(i=>LIQUIDS[i]))||!Array.isArray(q.branchEnds)))fail(`triangle ${t.id} sides`);
    for(const q of t.sides)for(const e of q.branchEnds){
      const b=r.branches.find(x=>x.id===e.branchId),end=b?.ends.find(x=>x.side===e.side);
      if(!b||!end||!('triangleId' in end)||end.triangleId!==t.id||!Number.isFinite(e.distance)||e.distance<0||e.distance>SIDE_DISTANCE)fail(`triangle ${t.id}: branch end`);
      // The published tie line must really lie on the side it is attached to.
      const tie=r.tieLines.find(x=>x.id===b.tieLineIds[e.side==='start'?0:b.tieLineIds.length-1])!,side=q.liquids.map(id=>t.phases.find(p=>p.id===id)!.composition);
      const gap=(x:Record<string,number>,y:Record<string,number>)=>Math.max(...ids.map(id=>Math.abs(x[id]-y[id]))),[u,v]=tie.phases.map(p=>p.composition);
      if(Math.abs(Math.min(Math.max(gap(u,side[0]),gap(v,side[1])),Math.max(gap(u,side[1]),gap(v,side[0])))-e.distance)>1e-12)fail(`triangle ${t.id}: a branch end off its side`);
    }
  }
  for(const b of r.branches)for(const e of b.ends)if('triangleId' in e&&!byId.get(e.triangleId)!.sides.some(q=>q.branchEnds.some(x=>x.branchId===b.id&&x.side===e.side)))fail(`branch ${b.id}: the triangle does not name its end`);
  for(const t of r.uncertifiedTriangles){triangle(t,ids);if(t.certificate.status!=='fail')fail(`triangle ${t.id}: certified but published apart`);}
  const all=[...r.triangles,...r.uncertifiedTriangles];
  all.forEach((t,n)=>{for(const q of all.slice(0,n))if(ORDERS.some(o=>o.every((k,i)=>ids.every(id=>Math.abs(t.phases[i].composition[id]-q.phases[k].composition[id])<SAME_TRIANGLE))))fail(`triangle ${t.id} repeats ${q.id}`);});
  return r;
}
export const prepareThreeLiquidRequest=(c:ContextoMuestraEquilibrio,T:CantidadEstado,P:CantidadEstado,resolution:PerfilResolucion,requestId:string)=>prepareTernaryRequest(c,T,P,resolution,requestId);
export async function traceThreeLiquid(s:TernaryLiquidLiquidRequest,signal?:AbortSignal,budgetMs=90000){return readTernaryThreeLiquid(await queryDiagram('ternary-three-liquid',s,signal,budgetMs),s);}

export type ThreeLiquidPlot={certified:{id:string;x:number[][]}[];uncertified:{id:string;x:number[][]}[]};
/** Published vertices in the order of `order` (component IDs), verbatim. */
export function threeLiquidPlot(r:TernaryThreeLiquidResult,order:number[]):ThreeLiquidPlot{
  const draw=(t:ThreeLiquidTriangle)=>({id:t.id,x:t.phases.map(p=>order.map(id=>p.composition[String(id)]))});
  return {certified:r.triangles.map(draw),uncertified:r.uncertifiedTriangles.map(draw)};
}

const cell=(v:unknown)=>{const t=v===null||v===undefined?'':String(v);return /[",\n\r]/.test(t)?`"${t.replaceAll('"','""')}"`:t;};
/** One row per published phase of every tie line, special point and triangle; numbers verbatim. */
export function ternaryCsv(r:LiquidLiquid|TernaryThreeLiquidResult):string{
  const ids=r.condition.components.map(c=>String(c.id));
  const rows:unknown[][]=[['region','id','branch','phase','T [K]','P [Pa]',...r.condition.components.map(c=>`x ${c.cas}`),'certificate','mu_equality [RT]','tm_minimum']];
  const add=(region:string,id:string,branch:string,phases:{id:string;composition:Record<string,number>}[],c:MulticomponentCertificate)=>{for(const p of phases)rows.push([region,id,branch,p.id,r.condition.T,r.condition.P,...ids.map(k=>p.composition[k]),c.status,c.residuals.find(q=>q.id==='mu_equality')?.value,c.stability.tmMinimum]);};
  for(const t of r.tieLines)add('tie_line',t.id,t.branchId,t.phases,t.certificate);
  for(const p of r.specialPoints){
    if(p.kind==='plait_point')rows.push([p.kind,p.id,p.branchId,'critical',r.condition.T,r.condition.P,...ids.map(k=>p.composition[k]),p.certificate.status,'','']);
    else add(p.kind,p.id,p.branchId,p.phases,p.certificate);
  }
  if('triangles' in r){for(const t of r.triangles)add('three_liquid',t.id,'',t.phases,t.certificate);for(const t of r.uncertifiedTriangles)add('three_liquid_not_equilibrium',t.id,'',t.phases,t.certificate);}
  return rows.map(row=>row.map(cell).join(',')).join('\r\n')+'\r\n';
}
