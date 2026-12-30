'use client';
/** The Engine in the plant screen: what it says about the calculation, the unit that calculates each equipment, and the run. */
import { useEffect, useState } from 'react';
import type { Block, Plant } from './document/contract';
import { findBlock } from './document/edit';
import { withProposedUnits, withUnit, type EngineFinding, type PlantEngine, type RunPhase, type UnitOption } from './engine/usePlantEngine';
import { Section } from './fields';
import System, { type State } from './System';
import type { EditPlant } from './usePlantDocument';
import styles from './plants.module.css';

export const number = (x: number) => Number(x.toPrecision(6)).toLocaleString('en', { maximumFractionDigits: 10 });
const PHASES: Record<RunPhase, string> = { checking: 'Checking the plant', preparing: 'Preparing the units', solving: 'Solving the equations', reading: 'Reading the result' };
/** The hook with what the screen adds: whether the last failure still belongs to the plant shown. */
export type Calculation = PlantEngine & { failed: boolean };
export const isCurrent = (e: Calculation) => !!e.result && !e.outdated;

/** The state of the calculation in one phrase. */
export function says(e: Calculation): { state: State; text: string } {
  if (e.status === 'running') return { state: 'idle', text: e.phase ? PHASES[e.phase] : 'Starting' };
  if (e.failed) return { state: 'wrong', text: 'The calculation failed' };
  if (isCurrent(e)) return { state: 'ok', text: 'Calculated' };
  if (e.result) return { state: 'todo', text: 'Outdated' };
  return { state: 'idle', text: 'Not calculated' };
}
/** Whether it can start now. */
function readiness(e: Calculation): { state: State; text: string } {
  if (e.status === 'running' || e.failed || isCurrent(e)) return says(e);
  if (e.check === 'offline') return { state: 'wrong', text: 'The Engine does not answer' };
  if (e.check === 'failed') return { state: 'wrong', text: 'The Engine cannot check this plant' };
  if (e.check === 'loading') return { state: 'idle', text: 'Checking' };
  return e.ready ? { state: e.result ? 'todo' : 'ok', text: e.result ? 'Outdated, ready to calculate again' : 'Ready to calculate' } : { state: 'todo', text: 'Not ready to calculate' };
}
function Elapsed({ since }: { since: number }) {
  const [now, setNow] = useState(since);
  useEffect(() => { const timer = setInterval(() => setNow(Date.now()), 500); return () => clearInterval(timer); }, []);
  return <>, {Math.max(0, Math.floor((now - since) / 1000))} s</>;
}
export function RunState({ engine }: { engine: Calculation }) {
  const { state, text } = readiness(engine);
  return <span className={styles.runState}><System state={state} role="status">{text}</System>{engine.status === 'running' && engine.startedAt !== null && <System><span className={styles.hidden}>Time</span><Elapsed since={engine.startedAt} /></System>}</span>;
}
/** Calculate or Cancel, or nothing while the plant cannot start. */
export function RunButton({ engine, className }: { engine: Calculation; className: string }) {
  if (engine.status === 'running') return <button type="button" className={className} data-quiet="true" onClick={engine.cancel}>Cancel</button>;
  return engine.ready && !isCurrent(engine) ? <button type="button" className={className} onClick={engine.run}>{engine.result || engine.failed ? 'Calculate again' : 'Calculate'}</button> : null;
}
/** Why the last run failed, and where. */
export function Failure({ engine, plant, onShow }: { engine: Calculation; plant: Plant; onShow: (block: string) => void }) {
  if (!engine.failed || !engine.error) return null;
  const block = findBlock(plant, engine.error.block);
  return <div className={styles.failure} role="alert"><System state="wrong" block>{engine.error.message}</System>{block && <button type="button" className={styles.button} onClick={() => onShow(block.id)}>Go to {block.name}</button>}</div>;
}
/** The Engine does not answer, or answered in a way that this screen cannot use. */
export function CheckProblem({ engine }: { engine: Calculation }) {
  if (engine.check !== 'offline' && engine.check !== 'failed') return null;
  return <div className={styles.failure}><System state="wrong" block>{engine.checkMessage ?? 'The Engine cannot check this plant.'}</System><button type="button" className={styles.button} onClick={engine.recheck}>Try again</button></div>;
}

const same = (a: UnitOption['reference'] | null, b: UnitOption['reference'] | null) => !!a && !!b && a.id === b.id && a.version === b.version;
/** Every single proposal, to accept them together. Nothing is chosen until the person accepts. */
export function Proposals({ plant, edit, engine }: { plant: Plant; edit: EditPlant; engine: Calculation }) {
  const calculation = engine.calculation, rows = (calculation?.availability ?? []).filter((r) => r.status === 'choose' && r.proposed && findBlock(plant, r.block) && !findBlock(plant, r.block)!.template);
  if (!calculation || !rows.length) return null;
  return <section className={styles.proposals} aria-label="Units proposed by the Engine"><div><h3>The Engine can calculate {rows.length === 1 ? 'this equipment' : 'this equipment with these units'}</h3>
    <ul>{rows.map((r) => <li key={r.block}><strong>{findBlock(plant, r.block)!.name}</strong> {r.options.find((o) => same(o.reference, r.proposed))?.title}</li>)}</ul></div>
    <button type="button" className={styles.primary} disabled={engine.check !== 'ready'} onClick={() => edit((p) => withProposedUnits(p, calculation))}>{rows.length === 1 ? 'Use this unit' : `Use these ${rows.length} units`}</button></section>;
}
const range = ({ flow }: UnitOption) => `Takes ${number(flow.minimum)} to ${number(flow.maximum)} ${flow.unit}`;
/** The published unit that calculates one equipment: proposed by the Engine, chosen by the person. */
export function UnitSection({ edit, engine, block }: { edit: EditPlant; engine: Calculation; block: Block }) {
  const row = engine.availability(block.id), choose = (reference: UnitOption['reference'] | null) => edit((p) => withUnit(p, block.id, reference));
  if (!row) return <Section title="Calculation">{engine.check === 'loading' ? <System block>Asking the Engine</System> : <CheckProblem engine={engine} />}</Section>;
  const chosen = row.options.find((o) => same(o.reference, row.chosen)), notes = engine.findings.filter((f: EngineFinding) => f.block === block.id && f.severity === 'note');
  const options = [...row.options].sort((a, b) => Number(b.fits) - Number(a.fits));
  return <Section title="Calculation">
    {row.status === 'chosen' ? <System state="ok" block>Calculated as {row.calculatedAs}</System> : row.status === 'choose' ? <System state="todo" block>{row.reason ?? 'Choose the published unit that calculates it.'}</System> : <System block>{row.reason}</System>}
    {chosen ? <div className={styles.unit} data-on="true"><h4>{chosen.title}</h4><p>{range(chosen)}</p>
      <details><summary>What it assumes</summary><ul>{chosen.limits.map((t) => <li key={t}>{t}</li>)}{notes.map((n) => <li key={n.message}>{n.message}</li>)}</ul></details>
      <button type="button" className={styles.button} onClick={() => choose(null)}>Use another unit</button></div>
      : <>{block.template && <button type="button" className={styles.button} onClick={() => choose(null)}>Remove the unit chosen before</button>}{options.map((o) => <div key={`${o.reference.id}:${o.reference.version}`} className={styles.unit} data-fits={o.fits}><h4>{o.title}</h4><p>{o.summary}</p><p>{range(o)}</p>
        {o.fits ? <>{same(o.reference, row.proposed) && <System block>Proposed by the Engine</System>}<button type="button" className={same(o.reference, row.proposed) ? styles.primary : styles.button} disabled={engine.check !== 'ready'} aria-label={`Use ${o.title}`} onClick={() => choose(o.reference)}>Use this unit</button></> : row.status === 'choose' && o.reasons.map((r) => <System key={r} block>{r}</System>)}</div>)}</>}
  </Section>;
}
