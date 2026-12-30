'use client';
import { useState, useSyncExternalStore } from 'react';
import { isCurrent, number, type Calculation } from './Calculation';
import type { Plant } from './document/contract';
import { printed, type DisplayUnits } from './engine/displayUnits';
import { forgetVersion, keepVersion, keptStore, readKept, type Version } from './engine/keptResults';
import { numericRevision } from './engine/revision';
import { outputs, readOutput, variables, type Output } from './engine/study';
import System from './System';
import type { EditPlant } from './usePlantDocument';
import styles from './plants.module.css';

export const useKept = (plant: string) => useSyncExternalStore(keptStore.subscribe, () => readKept(plant), () => readKept(plant));
type Column = Pick<Version, 'id' | 'name' | 'plant' | 'result' | 'finishedAt'> & { now?: boolean };
const when = (at: number) => new Date(at).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' });

/** Results kept with a name, side by side: what was different in the data and what came out. */
export default function VersionsStep({ plant, edit, engine, units }: { plant: Plant; edit: EditPlant; engine: Calculation; units: DisplayUnits }) {
  const { kept, problem } = useKept(plant.id), [name, setName] = useState(''), [error, setError] = useState<string | null>(null), [asking, setAsking] = useState<string | null>(null);
  const versions = kept?.versions ?? [], current = isCurrent(engine) && engine.result ? engine.result : null, revision = numericRevision(plant), held = versions.find((v) => v.revision === revision);
  const keep = () => { const said = keepVersion(plant, name.trim(), { result: current!, revision, finishedAt: engine.finishedAt ?? Date.now() }); setError(said); if (!said) setName(''); };
  const back = (v: Version) => { const next: Plant = { ...v.plant, name: plant.name }, said = edit(() => next); setError(said); if (said === null) engine.adopt(v.result, v.revision, v.finishedAt); };
  const columns: Column[] = [...versions, ...(current && !held ? [{ id: 'now', name: 'Now, not kept', plant, result: current, finishedAt: engine.finishedAt ?? 0, now: true }] : [])];
  const given = columns.map((c) => new Map(variables(c.plant).map((v) => [v.id, v]))), inputs = [...new Map(given.flatMap((m) => [...m])).values()].filter((v) => new Set(given.map((m) => { const x = m.get(v.id); return x ? `${Number(x.value.text)} ${x.value.unit}` : ''; })).size > 1);
  const rows = [...new Map(columns.flatMap((c) => outputs(c.plant, c.result).filter((o) => o.id.startsWith('equipment:') || c.result.streams.some((s) => s.id === o.id.split(':')[1] && s.to.material))).map((o) => [o.id, o])).values()];
  const cell = (c: Column, o: Output) => { const v = readOutput(c.result, o.id); return v === null ? <span className={styles.unknown}>unknown</span> : number(units.show(o.measure, v)); };
  return <>
    {(problem || error) && <div role="alert"><System block state="wrong">{error ?? problem}</System></div>}
    {current && !held && kept && <form className={styles.ask} onSubmit={(e) => { e.preventDefault(); if (name.trim()) keep(); }}><div className={styles.field}><label htmlFor="version-name">Name</label><input id="version-name" value={name} maxLength={60} autoComplete="off" placeholder="For example, less heat" onChange={(e) => setName(e.target.value)} /></div><button className={styles.primary} disabled={!name.trim()}>Keep this version</button></form>}
    {held && <System block state="ok">The plant is now the version “{held.name}”.</System>}
    {!current && <System block>{engine.result ? 'Calculate the plant again to keep it as a version.' : 'Calculate the plant to keep it as a version.'}</System>}
    {!versions.length ? <p className={styles.quiet}>Keep a calculated plant with a name, change something, calculate again, and compare the two here. A version holds the whole plant, so you can go back to it.</p>
      : <section className={styles.resultSection} aria-label="Comparison"><h3>Comparison</h3><div className={`${styles.materials} ${styles.materialsScroll}`}><table data-plain="true" data-compare="true">
        <thead><tr><th scope="col">Version</th>{columns.map((c) => <th key={c.id} scope="col"><strong>{c.name}</strong><small>{when(c.finishedAt)}</small>{!c.now && (asking === c.id ? <span><button type="button" className={styles.danger} onClick={() => { setError(forgetVersion(plant.id, c.id)); setAsking(null); }}>Delete</button><button type="button" autoFocus className={styles.button} onClick={() => setAsking(null)}>Keep</button></span>
          : <span>{held?.id !== c.id && <button type="button" className={styles.link} aria-label={`Go back to ${c.name}`} onClick={() => back(c as Version)}>Go back to it</button>}<button type="button" className={styles.link} aria-label={`Delete ${c.name}`} onClick={() => setAsking(c.id)}>Delete</button></span>)}</th>)}</tr></thead>
        <tbody><tr data-group="true"><th scope="rowgroup" colSpan={columns.length + 1}>Data that differ</th></tr>
          {!inputs.length && <tr><th scope="row" colSpan={columns.length + 1} className={styles.quiet}>None of the flows, conditions and heat duties differ.</th></tr>}
          {inputs.map((v) => <tr key={v.id}><th scope="row">{v.place}, {v.label.toLowerCase()}</th>{given.map((m, i) => { const x = m.get(v.id); return <td key={columns[i].id}>{x ? `${x.value.text} ${printed(x.value.unit)}` : <span className={styles.unknown}>not given</span>}</td>; })}</tr>)}
          <tr data-group="true"><th scope="rowgroup" colSpan={columns.length + 1}>Results</th></tr>
          {rows.map((o) => <tr key={o.id}><th scope="row">{o.place.replace(/^Stream .*?, /, '')}, {o.label.toLowerCase()} <small>{units.unit(o.measure)}</small></th>{columns.map((c) => <td key={c.id}>{cell(c, o)}</td>)}</tr>)}</tbody></table></div></section>}
  </>;
}
