'use client';
import { useState } from 'react';
import { number, type Calculation } from './Calculation';
import type { Plant } from './document/contract';
import type { Basis, MaterialColumn } from './engine/usePlantEngine';
import System from './System';
import { MaterialBar, Swatch } from './matter';
import styles from './plants.module.css';

const SHOW = { amount: 'Amount', percent: 'Percent', fraction: 'Fraction' } as const, BASIS = { mass: 'Mass', mole: 'Moles' } as const;
type Show = keyof typeof SHOW;
const ORDER = { enters: 'Enters', after: 'After', leaves: 'Product' } as const;
/** A place that waits for the calculation is dotted; a value that is not known says so. Neither is ever zero. */
const Pending = ({ given }: { given: boolean }) => <span className={styles.pending} title={given ? 'Not checked' : 'Not calculated yet'}><span className={styles.hidden}>{given ? 'Not checked' : 'Not calculated yet'}</span></span>;
const written = (v: number | null) => (v === null ? <span className={styles.unknown}>unknown</span> : number(v));

function Says({ column: c, show, wanted, checking }: { column: MaterialColumn; show: Show; wanted: Basis; checking: boolean }) {
  const v = c.values;
  if (!v) return <System>{{ checking: 'checking', not_checked: 'not checked' }[c.state as string] ?? 'not calculated'}</System>;
  return <>{c.material === null && v.total === 0 ? <System>nothing flows</System> : c.state === 'contradictory' ? <System state="wrong">contradictory data</System> : c.state === 'incomplete' ? <System state="todo">incomplete data</System> : c.state === 'not_given' ? <System state="todo">no data yet</System> : null}
    {!c.current && (checking && c.material !== null ? <System>checking</System> : <System state="todo">before the last edit</System>)}
    {c.state !== 'not_given' && <small>{show === 'amount' ? v.unit ?? 'amount not known' : `${show} by ${v.basis === 'mass' ? 'mass' : 'moles'}`}</small>}
    {show === 'amount' && v.unit && v.basis !== wanted && <small>given by {v.basis === 'mass' ? 'mass' : 'moles'}</small>}</>;
}
/** Every substance at every step of a level, with its totals. All the values and their states come from the Engine. */
export default function MaterialTable({ plant, level, engine, selected = null }: { plant: Plant; level: string | null; selected?: string | null; engine: Calculation }) {
  const [show, setShow] = useState<Show>('amount'), [basis, setBasis] = useState<Basis>('mass'), columns = engine.materials(level, basis);
  if (!plant.substances.length) return <p className={styles.quiet}>Choose the substances of the plant first. Each one gets a row here.</p>;
  if (!columns.length) return <p className={styles.quiet}>Add a raw material and the first stage or equipment. Each one gets a column here.</p>;
  const cell = (c: MaterialColumn, id: string) => { const share = c.values?.shares.find((s) => s.substance === id); return !c.values ? <Pending given={c.material !== null} /> : written(share?.[show] ?? null); };
  const total = (c: MaterialColumn) => (!c.values ? <Pending given={c.material !== null} /> : written(show === 'amount' ? c.values.total : c.values[show])), on = (c: MaterialColumn) => ({ 'data-on': [c.id, c.block].includes(selected ?? ''), 'data-old': !!c.values && !c.current });
  const problems = columns.filter((c) => c.values?.problems.length);
  return (
    <div className={styles.materials}>
      <div className={styles.materialsHead}>
        <div className={styles.switch} role="group" aria-label="Show as">{(Object.keys(SHOW) as Show[]).map((s) => <button key={s} type="button" aria-pressed={show === s} onClick={() => setShow(s)}>{SHOW[s]}</button>)}</div>
        <div className={styles.switch} role="group" aria-label="Measured in">{(Object.keys(BASIS) as Basis[]).map((b) => <button key={b} type="button" aria-pressed={basis === b} onClick={() => setBasis(b)}>{BASIS[b]}</button>)}</div>
        {columns.some((c) => !c.values && c.state === 'not_calculated') && <p>The dotted columns wait for the calculation.</p>}
      </div>
      <div className={styles.materialsScroll}><table>
        <thead><tr><th scope="col">Substance</th>{columns.map((c) => <th key={c.id} scope="col" {...on(c)}><small>{ORDER[c.kind]}{c.detail && `, ${c.detail}`}</small><strong>{c.title}</strong><MaterialBar plant={plant} values={c.values} /><Says column={c} show={show} wanted={basis} checking={engine.check === 'loading'} /></th>)}</tr></thead>
        <tbody>{plant.substances.map((s) => <tr key={s.id}><th scope="row"><Swatch substances={plant.substances} id={s.id} />{s.name}</th>{columns.map((c) => <td key={c.id} {...on(c)}>{cell(c, s.id)}</td>)}</tr>)}</tbody>
        <tfoot><tr><th scope="row">Total</th>{columns.map((c) => <td key={c.id} {...on(c)}>{total(c)}</td>)}</tr></tfoot>
      </table></div>
      {problems.length > 0 && <div className={styles.problems}>{problems.flatMap((c) => c.values!.problems.map((text) => <System key={`${c.id}:${text}`} block state={c.state === 'contradictory' ? 'wrong' : 'todo'}>{c.title}: {text}</System>))}</div>}
    </div>
  );
}
