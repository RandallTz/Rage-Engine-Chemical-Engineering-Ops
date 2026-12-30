import type {ReactNode} from 'react';
import type {ConjuntoResultados} from '../../motores/resultados/contrato';
import {publishedStability} from '../../motores/resultados/steadyStability';
import {formatearNumeroMotor} from './formatearNumeroMotor';
import styles from './trabajoMotor.module.css';

/** One published notice. `warning` is for a result that must not be read as a normal one. */
export function PublishedNotice({title,warning,children}:{title:string;warning?:boolean;children:ReactNode}){
  return <div className={warning?styles.error:styles.notice} role={warning?'alert':'note'}><span><strong>{title}</strong> · {children}</span></div>;
}

/** Notices of the compiled equipment instances of a flowsheet, each with its instance. */
export function InstanceNotices({rows}:{rows:readonly {instanceId:string;message:string}[]}){
  return <>{rows.map((row,index)=><PublishedNotice key={index} title={`Notice for ${row.instanceId}`}>{row.message}</PublishedNotice>)}</>;
}

const titles={stable:'Linearly stable steady point',unstable:'Unstable steady point',undecided:'Stability not decided'};

/** What a steady result says about its root. Python publishes the verdict; without one, stability is not claimed. */
export function SteadyRoot({result}:{result:ConjuntoResultados}){
  const stability=publishedStability(result);
  if(!stability)return <p>Local steady root; global uniqueness and dynamic stability are not proved.</p>;
  const {verdict,instanceId,quantity,largestGrowthRateSI:rate,message}=stability;
  return <><PublishedNotice title={titles[verdict]} warning={verdict!=='stable'}>
    {instanceId&&`Instance ${instanceId}${quantity?`, ${quantity}`:''} · `}{rate!==undefined&&`Largest growth rate: ${formatearNumeroMotor(rate)} 1/s · `}{message}
  </PublishedNotice><p>Local steady root; global uniqueness is not proved.</p></>;
}
