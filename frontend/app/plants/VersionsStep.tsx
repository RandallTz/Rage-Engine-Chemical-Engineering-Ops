'use client';
import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { isCurrent, number, type Calculation } from './Calculation';
import type { Plant } from './document/contract';
import { differences, resultRows } from './engine/compare';
import type { DisplayUnits } from './engine/displayUnits';
import { forgetVersion, keepVersion, keptStore, readKept, type Version } from './engine/keptResults';
import { numericRevision } from './engine/revision';
import System from './System';
import type { EditPlant } from './usePlantDocument';
import styles from './plants.module.css';

export const useKept = (plant: string) => useSyncExternalStore(keptStore.subscribe, () => readKept(plant), () => readKept(plant));
type Column = Pick<Version, 'id' | 'name' | 'plant' | 'result' | 'finishedAt'> & { now?: boolean };
export const when = (at: number) => new Date(at).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' });

/** Results kept with a name, side by side: what was different in the data and what came out. */
export default function VersionsStep({ plant, edit, engine, units }: { plant: Plant; edit: EditPlant; engine: Calculation; units: DisplayUnits }) {
  const { kept, problem } = useKept(plant.id), [name, setName] = useState(''), [error, setError] = useState<string | null>(null), [asking, setAsking] = useState<string | null>(null);
  const versions = kept?.versions ?? [], current = isCurrent(engine) && engine.result ? engine.result : null, revision = numericRevision(plant), held = versions.find((v) => v.revision === revision);
  // A button that leaves gives its focus to `next`, or to the sheet when that is not there.
  const sheet = useRef<HTMLDivElement>(null), next = useRef<string | null>(null);
  useEffect(() => { const id = next.current; if (id === null) return; next.current = null; if (document.activeElement === document.body) (document.getElementById(id) ?? sheet.current)?.focus({ preventScroll: true }); });
  const keep = () => { next.current = 'version-name'; const said = keepVersion(plant, name.trim(), { result: current!, revision, finishedAt: engine.finishedAt ?? Date.now() }); setError(said); if (!said) setName(''); };
  const back = (v: Version) => { next.current = ''; const kept: Plant = { ...v.plant, name: plant.name }, said = edit(() => kept); setError(said); if (said === null) engine.adopt(v.result, v.revision, v.finishedAt); };
  const columns: Column[] = [...versions, ...(current && !held ? [{ id: 'now', name: 'Now, not kept', plant, result: current, finishedAt: engine.finishedAt ?? 0, now: true }] : [])];
  const inputs = differences(columns), rows = resultRows(columns);
  return <div ref={sheet} tabIndex={-1} role="group" aria-label="Kept versions">
    {(problem || error) && <div role="alert"><System block state="wrong">{error ?? problem}</System></div>}
    {current && !held && kept && <form className={styles.ask} onSubmit={(e) => { e.preventDefault(); if (name.trim()) keep(); }}><div className={styles.field}><label htmlFor="version-name">Name</label><input id="version-name" value={name} maxLength={60} autoComplete="off" placeholder="For example, less heat" onChange={(e) => setName(e.target.value)} /></div><button className={styles.primary} disabled={!name.trim()}>Keep this version</button></form>}
    {held && <System block state="ok">The plant is now the version “{held.name}”.</System>}
    {!current && <System block>{engine.result ? 'Calculate the plant again to keep it as a version.' : 'Calculate the plant to keep it as a version.'}</System>}
    {!versions.length ? <p className={styles.quiet}>Keep a calculated plant with a name, change something, calculate again, and compare the two here. A version holds the whole plant, so you can go back to it.</p>
      : <section className={styles.resultSection} aria-label="Comparison"><h3>Comparison</h3><div className={`${styles.materials} ${styles.materialsScroll}`}><table data-plain="true" data-compare="true">
        <thead><tr><th scope="col">Version</th>{columns.map((c) => <th key={c.id} scope="col"><strong>{c.name}</strong><small>{when(c.finishedAt)}</small>{!c.now && (asking === c.id ? <span><button type="button" className={styles.danger} onClick={() => { next.current = ''; setError(forgetVersion(plant.id, c.id)); setAsking(null); }}>Delete</button><button type="button" autoFocus className={styles.button} onClick={() => { next.current = `delete-${c.id}`; setAsking(null); }}>Keep</button></span>
          : <span>{held?.id !== c.id && <button type="button" className={styles.link} aria-label={`Go back to ${c.name}`} onClick={() => back(c as Version)}>Go back to it</button>}<button type="button" id={`delete-${c.id}`} className={styles.link} aria-label={`Delete ${c.name}`} onClick={() => setAsking(c.id)}>Delete</button></span>)}</th>)}</tr></thead>
        <tbody><tr data-group="true"><th scope="rowgroup" colSpan={columns.length + 1}>Data that differ</th></tr>
          {!inputs.length && <tr><th scope="row" colSpan={columns.length + 1} className={styles.quiet}>No datum differs.</th></tr>}
          {inputs.map((r) => <tr key={r.id}><th scope="row">{r.label}</th>{r.cells.map((c, i) => <td key={columns[i].id}>{c ?? <span className={styles.unknown}>not given</span>}</td>)}</tr>)}
          <tr data-group="true"><th scope="rowgroup" colSpan={columns.length + 1}>Results</th></tr>
          {rows.map((r) => <tr key={r.id}><th scope="row">{r.place}, {r.label.toLowerCase()} <small>{units.unit(r.measure)}</small></th>{r.cells.map((v, i) => <td key={columns[i].id}>{v === null ? <span className={styles.unknown}>unknown</span> : number(units.show(r.measure, v))}</td>)}</tr>)}</tbody></table></div></section>}
  </div>;
}
