'use client';
import { useMemo, useState } from 'react';
import type { UnitReading } from './document/checks';
import type { Plant } from './document/contract';
import { materialSteps, type Given } from './document/materials';
import System from './System';
import { CompositionBar, Swatch } from './matter';
import styles from './plants.module.css';

const SHOW = { amount: 'Amount', percent: 'Percent', fraction: 'Fraction' } as const;
type Show = keyof typeof SHOW;
const number = (x: number) => Number(x.toPrecision(6)).toLocaleString('en', { maximumFractionDigits: 10 });
const percent = (x: number) => x.toLocaleString('en', { style: 'percent', maximumSignificantDigits: 6 });
const Pending = () => <span className={styles.pending} title="Not calculated yet"><span className={styles.hidden}>Not calculated yet</span></span>;
const ORDER = { enters: 'Enters', after: 'After', leaves: 'Product' } as const;

/** The supplied shares are a composition only when their supplied sum is one. */
const problemOf = (g: Given) => (!g.shares.some((s) => s.fraction !== null) ? null : g.fractions === null ? { severity: 'unchecked', short: 'Sum not checked' } as const : Math.abs(g.fractions - 1) > 1e-6 ? { severity: 'wrong', short: `Adds up to ${percent(g.fractions)}` } as const : null);
/** Every substance at every step of a level, with its totals. It shows the values that `materialSteps` supplies and forms none:
 *  a step that the Engine must calculate stays empty, and shares that are not a whole give no amount for each substance. */
export default function MaterialTable({ plant, level, units, selected = null }: { plant: Plant; level: string | null; selected?: string | null; units: ReadonlyMap<string, UnitReading> }) {
  const [show, setShow] = useState<Show>('amount'), steps = useMemo(() => materialSteps(plant, level, units), [plant, level, units]);
  const write = (v: number | null) => (v === null ? '–' : show === 'percent' ? percent(v) : number(v));
  const cell = (g: Given | null, i: number) => { if (!g) return <Pending />; return write(show === 'amount' ? (problemOf(g) ? null : g.shares[i].amount) : g.shares[i].fraction); };
  const total = (g: Given | null) => { if (!g) return <Pending />; return write(show === 'amount' ? g.amount : g.fractions); };
  const unit = (g: Given) => (show === 'amount' ? g.unit ?? 'no amount yet' : `${show} by ${g.basis === 'mass' ? 'mass' : 'moles'}`);
  if (!plant.substances.length) return <p className={styles.quiet}>Choose the substances of the plant first. Each one gets a row here.</p>;
  if (!steps.length) return <p className={styles.quiet}>Add a raw material and the first stage. Each one gets a column here.</p>;
  return (
    <div className={styles.materials}>
      <div className={styles.materialsHead}>
        <div className={styles.switch} role="group" aria-label="Show as">{(Object.keys(SHOW) as Show[]).map((s) => <button key={s} type="button" aria-pressed={show === s} onClick={() => setShow(s)}>{SHOW[s]}</button>)}</div>
        <p>You gave the filled columns. The others wait for the calculation, which is not available yet.</p>
      </div>
      <div className={styles.materialsScroll}><table>
        <thead><tr><th scope="col">Substance</th>{steps.map((s) => <th key={s.id} scope="col" data-on={s.id === selected}><small>{ORDER[s.kind]}</small><strong>{s.title}</strong><CompositionBar substances={plant.substances} shares={s.given?.shares ?? null} problem={s.given && problemOf(s.given)} />{s.given && problemOf(s.given) && <System state={problemOf(s.given)!.severity === 'wrong' ? 'wrong' : 'idle'}>{problemOf(s.given)!.short}</System>}{s.given ? <small>{unit(s.given)}</small> : <System>not calculated</System>}</th>)}</tr></thead>
        <tbody>{plant.substances.map((s, i) => <tr key={s.id}><th scope="row"><Swatch substances={plant.substances} id={s.id} />{s.name}</th>{steps.map((c) => <td key={c.id} data-on={c.id === selected}>{cell(c.given, i)}</td>)}</tr>)}</tbody>
        <tfoot><tr><th scope="row">Total</th>{steps.map((c) => <td key={c.id} data-on={c.id === selected} data-problem={c.given && show !== 'amount' ? problemOf(c.given)?.severity : undefined}>{total(c.given)}</td>)}</tr></tfoot>
      </table></div>
    </div>
  );
}
