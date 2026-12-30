'use client';
import { useMemo, useState } from 'react';
import type { UnitReading } from './document/checks';
import type { Plant } from './document/contract';
import { materialSteps, type Given } from './document/materials';
import { CompositionBar, Swatch } from './matter';
import styles from './plants.module.css';

const SHOW = { amount: 'Amount', percent: 'Percent', fraction: 'Fraction' } as const;
type Show = keyof typeof SHOW;
const number = (x: number) => Number(x.toPrecision(6)).toLocaleString('en', { maximumFractionDigits: 10 });
const Pending = () => <span className={styles.pending} title="Not calculated yet"><span className={styles.hidden}>Not calculated yet</span></span>;
const ORDER = { enters: 'Enters', after: 'After', leaves: 'Product' } as const;

/** Every substance at every step of a level, with its totals. Given data only; a step that the Engine must calculate stays empty. */
export default function MaterialTable({ plant, level, units, selected = null }: { plant: Plant; level: string | null; selected?: string | null; units: ReadonlyMap<string, UnitReading> }) {
  const [show, setShow] = useState<Show>('amount'), steps = useMemo(() => materialSteps(plant, level, units), [plant, level, units]);
  const cell = (g: Given | null, i: number) => { if (!g) return <Pending />; const s = g.shares[i], v = show === 'amount' ? s.amount : s.fraction; return v === null ? '–' : number(show === 'percent' ? v * 100 : v); };
  const total = (g: Given | null) => { if (!g) return <Pending />; const v = show === 'amount' ? g.amount : g.fractions; return v === null ? '–' : number(show === 'percent' ? v * 100 : v); };
  const unit = (g: Given) => (show === 'amount' ? g.unit ?? 'no amount yet' : `${show === 'percent' ? '%' : 'fraction'} by ${g.basis === 'mass' ? 'mass' : 'moles'}`);
  if (!plant.substances.length) return <p className={styles.quiet}>Choose the substances of the plant first. Each one gets a row here.</p>;
  if (!steps.length) return <p className={styles.quiet}>Add a raw material and the first stage. Each one gets a column here.</p>;
  return (
    <div className={styles.materials}>
      <div className={styles.materialsHead}>
        <div className={styles.switch} role="group" aria-label="Show as">{(Object.keys(SHOW) as Show[]).map((s) => <button key={s} type="button" aria-pressed={show === s} onClick={() => setShow(s)}>{SHOW[s]}</button>)}</div>
        <p>You gave the filled columns. The others wait for the calculation, which is not available yet.</p>
      </div>
      <div className={styles.materialsScroll}><table>
        <thead><tr><th scope="col">Substance</th>{steps.map((s) => <th key={s.id} scope="col" data-on={s.id === selected}><small>{ORDER[s.kind]}</small><strong>{s.title}</strong><CompositionBar substances={plant.substances} shares={s.given?.shares ?? null} /><small>{s.given ? unit(s.given) : 'not calculated'}</small></th>)}</tr></thead>
        <tbody>{plant.substances.map((s, i) => <tr key={s.id}><th scope="row"><Swatch substances={plant.substances} id={s.id} />{s.name}</th>{steps.map((c) => <td key={c.id} data-on={c.id === selected}>{cell(c.given, i)}</td>)}</tr>)}</tbody>
        <tfoot><tr><th scope="row">Total</th>{steps.map((c) => <td key={c.id} data-on={c.id === selected}>{total(c.given)}</td>)}</tr></tfoot>
      </table></div>
    </div>
  );
}
