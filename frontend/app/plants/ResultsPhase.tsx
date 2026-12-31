import { useEffect, useRef, useState, type RefObject } from 'react';
import { downloadText } from '../../modules/document-store';
import { CheckProblem, Failure, isCurrent, RunButton, RunState, says, type Calculation } from './Calculation';
import { isPending, type Finding } from './document/checks';
import type { Plant } from './document/contract';
import { WHOLE } from './document/whole';
import { resultCsv, type Decimal } from './engine/csv';
import { calculatedBlocks } from './engine/study';
import { UNIT_SETS, type DisplayUnits, type UnitSet } from './engine/displayUnits';
import type { StudyControl } from './engine/useStudy';
import MaterialTable from './MaterialTable';
import PlantMap, { type Picked } from './PlantMap';
import { plantFileName } from './plantStore';
import { BalanceTables, EquipmentTable, Products, ResultNotices, StreamTables } from './ResultTables';
import StudyStep from './StudyStep';
import System, { type State } from './System';
import type { EditPlant } from './usePlantDocument';
import VersionsStep, { useKept, when } from './VersionsStep';
import styles from './plants.module.css';

export type ResultStep = 'summary' | 'streams' | 'equipment' | 'balances' | 'study' | 'versions';
const STEPS: { id: ResultStep; title: string; about: string }[] = [
  { id: 'summary', title: 'Summary', about: 'What leaves the plant, and each material from the feed to the product.' }, { id: 'streams', title: 'Streams', about: 'Flow, condition and composition of every stream.' },
  { id: 'equipment', title: 'Equipment', about: 'Heat, temperature and size of each equipment, and what its calculation assumes.' }, { id: 'balances', title: 'Balances', about: 'What enters is what leaves, for mass, energy and each substance.' },
  { id: 'study', title: 'Study', about: 'Give one datum several values and see what changes.' }, { id: 'versions', title: 'Versions', about: 'Keep a result with a name, compare it with others and go back to it.' }];

/** The button of a run leaves when it ends: the focus goes to the state, which is announced. */
function useFocusAfterRun(place: RefObject<HTMLElement | null>, status: Calculation['status']) {
  const before = useRef(status);
  useEffect(() => { if (before.current === 'running' && status !== 'running' && document.activeElement === document.body) place.current?.focus({ preventScroll: true }); before.current = status; }, [place, status]);
}
const DECIMAL = 'rage.plants.units.decimal';
/** The mark that the spreadsheets of this person read, first by the language of the browser and then as chosen. */
const usualDecimal = (): Decimal => { try { const kept = localStorage.getItem(DECIMAL); if (kept === '.' || kept === ',') return kept; } catch { /* Only for this visit. */ } return new Intl.NumberFormat(navigator.language).format(1.5).includes(',') ? ',' : '.'; };

function Verdict({ plant, findings, engine, onOpen, onShow }: { plant: Plant; findings: Finding[]; engine: Calculation; onOpen: (phase: 'setup' | 'plant') => void; onShow: (block: string) => void }) {
  const open = findings.filter(isPending).length, stops = findings.filter((f) => f.severity === 'unavailable'), running = engine.status === 'running', current = isCurrent(engine), unreachable = engine.check === 'offline' || engine.check === 'failed';
  const top = useRef<HTMLElement>(null); useFocusAfterRun(top, engine.status);
  const title = running ? 'Calculating' : engine.failed ? 'The calculation failed' : current ? null : engine.result ? 'The plant changed after this calculation' : 'Nothing has been calculated yet';
  return (
    <section ref={top} tabIndex={-1} className={styles.verdict} data-done={!title} aria-label="State of the calculation">{title && <h2>{title}</h2>}<div>
      {running ? <p>It usually takes less than a minute. You can go to another part meanwhile.</p> : engine.failed ? <Failure engine={engine} plant={plant} onShow={onShow} /> : current ? null : engine.result ? <p>These values belong to the plant before the last edit.</p>
        : unreachable ? null : engine.ready ? <p>The plant is ready.</p> : open > 0 ? <p>The Engine needs the missing data before it can calculate.</p> : stops.length > 0 ? <p>The Engine cannot calculate this plant.</p> : null}
      {!running && !current && !engine.ready && stops.length > 0 && <ul className={styles.stops}>{stops.slice(0, 6).map((f) => <li key={f.id}><System block>{f.subject}: {f.message}</System></li>)}{stops.length > 6 && <li>And {stops.length - 6} more in Plant, To complete.</li>}</ul>}
      <CheckProblem engine={engine} /><RunState engine={engine} />
      <div className={styles.addRow} data-empty={current}><RunButton engine={engine} className={styles.primary} />{!running && !current && !engine.ready && open > 0 && <button type="button" className={styles.primary} onClick={() => onOpen(findings.some((f) => isPending(f) && f.phase !== 'plant') ? 'setup' : 'plant')}>Go to what is missing ({open})</button>}</div></div></section>
  );
}

type Props = { plant: Plant; edit: EditPlant; findings: Finding[]; engine: Calculation; units: DisplayUnits; study: StudyControl; step: ResultStep; setStep: (step: ResultStep) => void; level: string | null; onLevel: (id: string | null) => void; onOpen: (phase: 'setup' | 'plant') => void; onShow: (block: string) => void };
/** What was calculated, in sheets, or why there is nothing yet. A result of the plant before an edit is always marked. */
export default function ResultsPhase({ plant, edit, findings, engine, units, study, step, setStep, level, onLevel, onOpen, onShow }: Props) {
  const [map, setMap] = useState(true), [picked, setPicked] = useState<Picked | null>(null), chosen = (kind: Picked['kind']) => (picked?.kind === kind ? picked.id : undefined);
  const pick = (p: Picked) => { setPicked(p); setStep(p.kind === 'stream' ? 'streams' : 'equipment'); };
  const { result } = engine, current = isCurrent(engine), [basis, setBasis] = useState<'mass' | 'mole'>('mass'), versions = useKept(plant.id).kept?.versions.length ?? 0, run = study.study, at = STEPS.find((s) => s.id === step)!, tables = step !== 'study' && step !== 'versions';
  const calculated: { state: State; text: string } = !result ? { state: 'idle', text: 'Not calculated' } : current ? { state: 'ok', text: 'Calculated' } : { state: 'todo', text: 'Outdated' };
  const state = (id: ResultStep): { state: State; text: string } => (id === 'summary' ? says(engine) : id === 'versions' ? { state: 'idle', text: versions ? `${versions} kept` : 'None kept' }
    : id !== 'study' ? calculated : !run ? { state: 'idle', text: 'Optional' } : run.status === 'running' ? { state: 'idle', text: `${run.points.length} of ${run.texts.length}` } : study.outdated ? { state: 'todo', text: 'Outdated' } : run.status === 'done' ? (run.points.some((p) => !p.result) ? { state: 'todo', text: `${run.points.filter((p) => p.result).length} of ${run.points.length} points` } : { state: 'ok', text: `${run.points.length} points` }) : { state: 'todo', text: 'Stopped' });
  const foot = useRef<HTMLElement>(null), [decimal, setDecimal] = useState(usualDecimal); useFocusAfterRun(foot, engine.status);
  const write = (d: Decimal) => { setDecimal(d); try { localStorage.setItem(DECIMAL, d); } catch { /* Only for this visit. */ } };
  return (
    <div className={styles.reading}>
      {map && <PlantMap plant={plant} level={level} engine={engine} units={units} onLevel={onLevel} onPick={pick} />}
      <div className={styles.tabs}><nav aria-label="Result sheets">{STEPS.map((s) => <button key={s.id} type="button" aria-current={s.id === step ? 'true' : undefined} onClick={() => setStep(s.id)}><strong>{s.title}</strong><System state={state(s.id).state}>{state(s.id).text}</System></button>)}</nav><button type="button" className={styles.mapToggle} aria-expanded={map} onClick={() => setMap(!map)}>{map ? 'Hide the plant' : 'Show the plant'}</button></div>
      <section className={styles.step} aria-label={`Sheet: ${at.title}`}>
        <header className={styles.stepHead}><div><h2>{at.title}</h2><p>{at.about}</p></div>
          {(result || run) && <div>{step === 'streams' && <div className={styles.switch} role="group" aria-label="Composition by">{(['mass', 'mole'] as const).map((b) => <button key={b} type="button" aria-pressed={basis === b} onClick={() => setBasis(b)}>{b === 'mass' ? 'Mass' : 'Moles'}</button>)}</div>}
            <div className={styles.switch} role="group" aria-label="Units">{(Object.keys(UNIT_SETS) as UnitSet[]).map((u) => <button key={u} type="button" aria-pressed={units.set === u} onClick={() => units.choose(u)}>{UNIT_SETS[u].label}</button>)}</div>
            {result && current && tables && <><div className={styles.switch} role="group" aria-label="Decimals in the table to download">{(['.', ','] as const).map((d) => <button key={d} type="button" aria-pressed={decimal === d} onClick={() => write(d)}>1{d}5</button>)}</div><button type="button" className={styles.button} onClick={() => downloadText(plantFileName(plant).replace(/\.plant\.json$/, '-results.csv'), resultCsv(plant, result, units, decimal), 'text/csv;charset=utf-8')}>Download table</button></>}</div>}</header>
        <div className={styles.page}>
          {(result || run) && units.waiting && <System block>Shown in SI: the units service has not answered.</System>}
          {engine.notKept && <div className={styles.failure} role="alert"><System state="wrong" block>{engine.notKept}</System><button type="button" className={styles.button} onClick={engine.keepAgain}>Try to keep it again</button></div>}
          {result && current && engine.earlier && engine.finishedAt !== null && <div className={styles.failure} role="note"><System block>Calculated on {when(engine.finishedAt)}, before you opened this plant. The Engine may have changed since.</System>{engine.ready && <button type="button" className={styles.button} onClick={engine.run}>Calculate again</button>}</div>}
          {step === 'summary' && <Verdict plant={plant} findings={findings} engine={engine} onOpen={onOpen} onShow={onShow} />}
          {tables && step !== 'summary' && !result && <p className={styles.quiet}>Nothing has been calculated yet.</p>}
          {tables && result && <div data-old={!current} className={styles.numbers}>{!current && <System state="todo" block>Outdated: before the last edit</System>}
            {step === 'summary' && <><Products plant={plant} result={result} units={units} /><ResultNotices plant={plant} result={result} /></>}{step === 'streams' && <StreamTables plant={plant} result={result} units={units} basis={basis} chosen={chosen('stream')} />}
            {step === 'equipment' && <EquipmentTable calculated={calculatedBlocks(engine.resultOf)} chosen={chosen('equipment')} plant={plant} result={result} units={units} onShow={onShow} />}{step === 'balances' && <BalanceTables plant={plant} result={result} units={units} />}</div>}
          {step === 'summary' && <section className={styles.resultSection} aria-label="Materials">{result && <h3>Materials</h3>}<MaterialTable plant={plant} level={level === WHOLE ? WHOLE : null} engine={engine} /></section>}
          {step === 'study' && <StudyStep plant={plant} edit={edit} engine={engine} units={units} control={study} />}
          {step === 'versions' && <VersionsStep plant={plant} edit={edit} engine={engine} units={units} />}
        </div>
      </section>
      {step !== 'summary' && <footer ref={foot} tabIndex={-1} className={styles.foot}><div /><RunState engine={engine} /><RunButton engine={engine} className={styles.next} /></footer>}
    </div>
  );
}
