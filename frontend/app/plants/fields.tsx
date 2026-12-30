'use client';
import { useId, useState, type ReactNode } from 'react';
import { QUANTITIES, type QuantityId } from './document/kinds';
import { NUMBER, type Quantity } from './document/contract';
import styles from './plants.module.css';

type Commit<T> = (value: T) => string | null;
export function Section({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) {
  return <section className={styles.section}><header><h3>{title}</h3>{aside}</header>{children}</section>;
}
export function TextField({ label, value, onCommit, placeholder, required = true, long }: { label: string; value: string; onCommit: Commit<string>; placeholder?: string; required?: boolean; long?: boolean }) {
  const id = useId(), [draft, setDraft] = useState(value), [seen, setSeen] = useState(value), [error, setError] = useState<string | null>(null);
  if (seen !== value) { setSeen(value); setDraft(value); setError(null); }
  const commit = () => { const next = draft.trim(); if (next === value) { setDraft(value); setError(null); return; } setError(required && !next ? 'Write a name.' : onCommit(next)); };
  const shared = { id, value: draft, placeholder, 'aria-invalid': !!error, 'aria-describedby': error ? `${id}e` : undefined, onBlur: commit };
  return (
    <div className={long ? styles.fieldLong : styles.field}><label htmlFor={id}>{label}</label>
      {long ? <textarea {...shared} rows={2} onChange={(e) => setDraft(e.target.value)} /> : <input {...shared} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') commit(); }} />}
      {error && <p id={`${id}e`} className={styles.fieldError}>{error}</p>}</div>
  );
}
/** A number and its unit. Text that is not a number stays in the field with its error and never enters the document. */
export function QuantityField({ label, quantity, value, onCommit, shortLabel, field, refusal }: { label: string; shortLabel?: string; /** Its place in the document, so that a finding can lead to it. */ field?: string; /** Why the value kept in the document is refused. */ refusal?: string; quantity: QuantityId; value: Quantity | null; onCommit: Commit<Quantity | null> }) {
  const id = useId(), units = QUANTITIES[quantity].suggested, written = JSON.stringify(value);
  const [text, setText] = useState(value?.text ?? ''), [unit, setUnit] = useState<string>(value?.unit ?? units[0]), [seen, setSeen] = useState(written), [wrong, setError] = useState<string | null>(null), error = wrong ?? (text.trim() === (value?.text ?? '') && unit.trim() === (value?.unit ?? unit.trim()) ? refusal : null);
  if (seen !== written) { setSeen(written); setText(value?.text ?? ''); setUnit(value?.unit ?? unit); setError(null); }
  const commit = () => {
    const t = text.trim(), u = unit.trim();
    if (!t) { setError(value ? onCommit(null) : null); return; }
    if (!NUMBER.test(t) || !Number.isFinite(Number(t))) { setError('Write a number, for example 25.5.'); return; }
    if (!u) { setError('Write the unit.'); return; }
    if (t === value?.text && u === value.unit) { setText(t); setError(null); return; }
    setError(onCommit({ text: t, unit: u }));
  };
  const shared = { onBlur: commit, onKeyDown: (e: { key: string }) => { if (e.key === 'Enter') commit(); }, 'aria-invalid': !!error, 'aria-describedby': error ? `${id}e` : undefined };
  return (
    <div className={styles.field} data-field={field}><label htmlFor={id}>{shortLabel ?? label}</label>
      <div className={styles.quantity}>
        <input id={id} inputMode="decimal" autoComplete="off" value={text} placeholder="–" onChange={(e) => setText(e.target.value)} {...shared} aria-label={label} />
        <input aria-label={`${label}, unit`} list={`${id}u`} autoComplete="off" value={unit} onChange={(e) => setUnit(e.target.value)} {...shared} />
        <datalist id={`${id}u`}>{units.map((u) => <option key={u} value={u} />)}</datalist>
      </div>
      {error && <p id={`${id}e`} className={styles.fieldError}>{error}</p>}</div>
  );
}
export function SelectField({ label, value, options, onChange, empty }: { label: string; value: string; options: { value: string; label: string }[]; onChange: (value: string) => void; empty?: string }) {
  const id = useId();
  return <div className={styles.field}><label htmlFor={id}>{label}</label><select id={id} value={value} onChange={(e) => onChange(e.target.value)}>{empty !== undefined && <option value="">{empty}</option>}{options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></div>;
}
export function Choice<T extends string>({ label, value, options, onChange }: { label: string; value: T | null; options: { value: T; label: string }[]; onChange: (value: T) => void }) {
  const name = useId();
  return <fieldset className={styles.choice}><legend>{label}</legend><div>{options.map((o) => <label key={o.value} data-on={o.value === value}><input type="radio" name={name} checked={o.value === value} onChange={() => onChange(o.value)} />{o.label}</label>)}</div></fieldset>;
}
