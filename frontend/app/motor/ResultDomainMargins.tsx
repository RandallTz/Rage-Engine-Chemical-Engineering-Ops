'use client';
import type {ConjuntoResultados} from '../../motores/resultados/contrato';
import type {DomainMargin} from '../../motores/resultados/domainMargins';
import FormulaMateria from './FormulaMateria';
import {formatearNumeroMotor} from './formatearNumeroMotor';
import styles from './trabajoMotor.module.css';

const owner=(row:{stage?:number;instanceId?:string})=>row.instanceId??(row.stage?`stage ${row.stage}`:'');
const sides={lower:'Lower limit',upper:'Upper limit',excluded:'Excluded value'};
const reasons={inactive:'its quantity takes no part in this calculation',eliminated_coordinate:'its coordinate was eliminated by the derivation'};

function Margins({rows}:{rows:DomainMargin[]}){
  const network=rows.some(owner),timed=rows.some(row=>row.time!==undefined);
  return <div className={styles.tableWrap}><table><thead><tr>{network&&<th>Equipment</th>}<th>Recorded limit</th><th>Equation</th><th>Side</th><th>Limit</th><th>Smallest margin</th>{timed&&<th>At time</th>}</tr></thead>
    <tbody>{rows.map((row,index)=><tr key={index}>{network&&<td>{owner(row)}</td>}<td><FormulaMateria latex={row.condition} lectura="Recorded limit"/></td><td>{row.equationId}</td><td>{sides[row.side]}</td>
      <td>{row.boundSI===undefined?'Set by its expression':`${formatearNumeroMotor(row.boundSI)} ${row.unit}`}</td><td>{formatearNumeroMotor(row.margin)} {row.unit}</td>{timed&&<td>{formatearNumeroMotor(row.time!)} s</td>}</tr>)}</tbody></table></div>;
}

/** How far the published states stay from each recorded limit. Python computes every value. */
export default function ResultDomainMargins({result}:{result:ConjuntoResultados|undefined}){
  const margins=result?.procedencia.domainMargins;
  if(!margins)return null;
  const run=margins.rows.filter(row=>row.dependsOn==='run'),data=margins.rows.filter(row=>row.dependsOn==='data');
  return <details className={styles.settings}><summary>Recorded limits · {margins.rows.length} enforced{margins.notEnforced.length>0&&` · ${margins.notEnforced.length} not enforced`}</summary>
    {run.length>0&&<Margins rows={run}/>}
    {data.length>0&&<><h3>Limits on input data</h3><p>These quantities are fixed by the data, so their margin does not change.</p><Margins rows={data}/></>}
    {margins.notEnforced.length>0&&<><h3>Not enforced</h3>{margins.notEnforced.map((row,index)=><p key={index}>{owner(row)&&`${owner(row)} · `}<FormulaMateria latex={row.condition} lectura="Recorded premise"/> · {row.equationId}: {reasons[row.reason]}</p>)}</>}
    <p>{margins.scope}</p>
  </details>;
}
