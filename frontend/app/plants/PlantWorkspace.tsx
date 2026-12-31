'use client';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { flushSync } from 'react-dom';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { downloadText } from '../../modules/document-store';
import { useBrowserReady } from '../models/useBrowserReady';
import { isTextEditing } from '../../modules/unsaved-changes';
import { progress, says } from './Calculation';
import { useDisplayUnits } from './engine/displayUnits';
import { usePlantEngine } from './engine/usePlantEngine';
import { useStudy } from './engine/useStudy';
import { allFindings } from './findings';
import { plantChecks, unitsOf } from './document/checks';
import Deck, { type SheetBelow } from './Deck';
import { findBlock, pathTo, rootStream } from './document/edit';
import { blocksInOrder } from './document/flow';
import { wholeBlocks, WHOLE } from './document/whole';
import { MODEL_SHEET, PLANT_SHEET, useBoard } from './useBoard';
import PlantCover from './PlantCover';
import LeaveDialog from './LeaveDialog';
import { plantFileName, plantStore, unsavedPlants } from './plantStore';
import PlantPhase, { type PlantView } from './PlantPhase';
import ResultsPhase, { type ResultStep } from './ResultsPhase';
import SetupPhase from './SetupPhase';
import Environments from './Environments';
import System from './System';
import { useEngineCatalog, useUnitReadings } from './useEngine';
import { usePlantDocument, type OpenedPlant } from './usePlantDocument';
import styles from './plants.module.css';

const many = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`;
export type Phase = 'cover' | 'setup' | 'plant' | 'results';
/** The way of seeing the plants that this person used last. */
const SEEN = 'rage.plants.view', lastSeen = () => { try { return localStorage.getItem(SEEN) === 'equipment' ? WHOLE : null; } catch { return null; } };
const ORDER: Phase[] = ['cover', 'setup', 'plant', 'results'];

function Open({ opened, initial }: { opened: OpenedPlant; initial: Phase }) {
  const router = useRouter(), [leaving, setLeaving] = useState<string | null>(null);
  const { plant, edit, undo, redo, canUndo, canRedo, save, settle, loadSaved, discard, state } = usePlantDocument(opened, setLeaving);
  if (leaving !== null && state.status === 'saved') setLeaving(null); // A later save succeeded: there is nothing to ask.
  const asking = leaving !== null, engine = useEngineCatalog(), { readings, unchecked } = useUnitReadings(useMemo(() => unitsOf(plant), [plant]));
  const [phase, setPhase] = useState(initial), [view, setView] = useState<PlantView>(() => ({ level: lastSeen(), selection: [], data: false })), [left, setLeft] = useState<string | null>(null);
  // The sheets over the drawing keep an undo of their own: it is the one of the sheet in front.
  const board = useBoard(plant.id), [frontSheet, setFront] = useState(PLANT_SHEET), front = board.ready && board.board.sheets.some((s) => s.id === frontSheet) ? frontSheet : PLANT_SHEET, onBoard = phase === 'plant' && front !== PLANT_SHEET && front !== MODEL_SHEET;
  const back = onBoard ? board.undo : undo, again = onBoard ? board.redo : redo;
  const packages = useMemo(() => engine.catalog?.paquetes.map((p) => ({ id: p.modelo.id, version: p.modelo.version, admitted: p.especies.filter((e) => e.admitida).map((e) => e.cas) })) ?? null, [engine.catalog]);
  // The calculation lives here, so it goes on while the person visits another environment.
  const calculation = usePlantEngine(plant), study = useStudy(plant), units = useDisplayUnits(), [sheet, setSheet] = useState<ResultStep>('summary'), told = calculation.findings, answered = calculation.check === 'ready';
  const findings = useMemo(() => allFindings(plant, plantChecks(plant, { units: readings, packages }), told, answered), [plant, readings, packages, told, answered]);
  // Each environment is a sheet that covers the last one; going back takes it away.
  const go = (next: Phase) => {
    const turn = () => setPhase(next), root = document.documentElement;
    window.history.replaceState(null, '', `/plants/${plant.id}?phase=${next}`);
    if (next === phase || !document.startViewTransition || matchMedia('(prefers-reduced-motion: reduce)').matches) { turn(); return; }
    root.dataset.turn = ORDER.indexOf(next) > ORDER.indexOf(phase) ? 'forward' : 'back';
    const moving = document.startViewTransition(() => flushSync(turn)); moving.ready.catch(() => {}); void moving.finished.finally(() => { delete root.dataset.turn; });
  };
  const exportCopy = () => downloadText(plantFileName(plant), plantStore.exportText(plant)), exportOther = () => downloadText(`${plant.id}.json`, plantStore.raw(plant.id) ?? '');
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.defaultPrevented || !(e.ctrlKey || e.metaKey)) return;
      const key = e.key.toLowerCase(), field = document.activeElement as HTMLElement | null;
      if (key !== 's' && (asking || isTextEditing(e.target))) return; // The dialog is open, or the browser undoes the typing.
      const action = key === 'z' ? (e.shiftKey ? again : back) : key === 'y' ? again : key === 's' ? () => { settle(); field?.focus(); } : null;
      if (action) { e.preventDefault(); action(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [back, again, settle, asking]);
  const inSetup = findings.filter((f) => f.phase !== 'plant'), progressOf = { setup: progress(inSetup, calculation), plant: progress(findings.filter((f) => f.phase === 'plant'), calculation, inSetup), results: says(calculation) };
  // Undo can remove the level shown.
  const known = (id: string | null) => (id === WHOLE || plant.blocks.some((b) => b.id === id) ? id : null), level = known(view.level), path = pathTo(plant, level);
  const enter = useCallback((id: string) => setView({ level: id, selection: [], data: false }), []);
  const leave = (id: string | null) => setView({ level: id, selection: path.filter((b) => b.parent === id).map((b) => b.id), data: false });
  // The same plant as stages or as equipment. What was selected is selected in the other one too.
  const see = (whole: boolean) => {
    try { localStorage.setItem(SEEN, whole ? 'equipment' : 'stages'); } catch { /* Only for this visit. */ }
    const ids = view.selection.map((id) => id.replace(/^@|\..*$/g, '')), drawn = wholeBlocks(plant), one = ids.length === 1 ? findBlock(plant, ids[0]) : null;
    if (whole) {
      if (level === WHOLE) return; setLeft(level);
      setView({ level: WHOLE, data: false, selection: ids.flatMap((id) => { const s = plant.streams.find((x) => x.id === id); return s ? [rootStream(plant, s).id] : findBlock(plant, id) ? drawn.filter((b) => pathTo(plant, b.id).some((x) => x.id === id)).map((b) => b.id) : [id]; }) });
    } else if (level === WHOLE) setView(one ? { level: one.parent, selection: [one.id], data: false } : { level: known(left), selection: known(left) === null ? ids.filter((id) => plant.materials.some((m) => m.id === id)) : [], data: false });
    else if (level !== null) leave(null);
  };
  // The way back, what is beside each level and what follows, so that a person inside a stage can go on without going out.
  const following = (depth: number): SheetBelow['next'] => {
    const b = path[depth]; if (!b) return null;
    const row = blocksInOrder(plant, b.parent), next = row[row.findIndex((x) => x.id === b.id) + 1]; return next ? { id: next.id, title: next.name, onOpen: () => enter(next.id) } : following(depth - 1);
  };
  const below: SheetBelow[] = phase !== 'plant' ? [] : path.map((b, i) => ({ id: b.parent ?? 'stages', title: b.parent ? path[i - 1].name : 'Stages', onOpen: () => leave(b.parent), next: i === path.length - 1 ? following(i) : null,
    beside: blocksInOrder(plant, b.parent).map((x) => ({ id: x.id, title: x.name, current: x.id === b.id, onOpen: () => enter(x.id) })) }));
  const inWhole = (id: string) => level === WHOLE && (wholeBlocks(plant).some((b) => b.id === id) || plant.materials.some((m) => m.id === id));
  const showBlock = (id: string) => { setView({ level: inWhole(id) ? WHOLE : (findBlock(plant, id) ?? plant.streams.find((s) => s.id === id))?.parent ?? null, selection: [id], data: true }); if (phase !== 'plant') go('plant'); };
  const label = phase === 'plant' ? path.at(-1)?.name ?? (level === WHOLE ? 'Equipment' : 'Stages') : { cover: plant.name, setup: 'Setup', results: 'Results' }[phase];
  return (
    <div className={styles.workspace} data-environment={phase} data-plant-environment={phase === 'cover' ? undefined : phase}>
      <header className={styles.bar}>
        <Link href="/plants" className={styles.back}>All plants</Link>
        {phase !== 'cover' && <h1 title={plant.name}><button type="button" onClick={() => go('cover')}>{plant.name}</button></h1>}
        <div className={styles.commands}>
          <System role="status" state={state.status === 'failed' ? 'wrong' : 'ok'}>{state.status === 'failed' ? 'Not saved' : `Saved in this browser at ${new Date(state.at).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`}</System>
          {unchecked > 0 && <System>{many(unchecked, 'unit')} not checked yet</System>}{phase !== 'cover' && engine.status === 'offline' && <System state="wrong">Engine does not answer</System>}
          <button disabled={onBoard ? !board.canUndo : !canUndo} onClick={back} title="Undo (Ctrl+Z)">Undo</button><button disabled={onBoard ? !board.canRedo : !canRedo} onClick={again} title="Redo (Ctrl+Y)">Redo</button><button onClick={exportCopy} title="Without the dimensions of the drawings in 3D">Export</button>
        </div>
      </header>
      {state.status === 'failed' && <div className={styles.saveError} role="alert"><p><strong>Not saved.</strong> {state.message}</p>
        {state.code === 'conflict' ? <><button className={styles.button} onClick={() => save(true)}>Keep this version</button><button className={styles.button} onClick={loadSaved}>Open the other version</button></>
          : state.code === 'missing' ? <button className={styles.button} onClick={() => save(true)}>Save it again as it is here</button>
            : state.code === 'invalid' ? <><button className={styles.button} onClick={() => save(true)}>Replace it with this version</button><button className={styles.button} onClick={exportOther}>Export the damaged copy</button></>
              : <button className={styles.button} onClick={() => save()}>Save again</button>}<button className={styles.button} onClick={exportCopy}>Export a copy</button></div>}
      {leaving !== null && <LeaveDialog name={plant.name} reason={state.message} onExport={exportCopy} onStay={() => setLeaving(null)} onLeave={() => { discard(); router.push(leaving); }} />}
      {phase !== 'cover' && <Environments plant={plant} current={phase} progress={progressOf} onOpen={go} />}
      <Deck key={phase} below={below} depth={level === WHOLE ? 1 : path.length} label={label}>
        {phase === 'cover' && <PlantCover plant={plant} progress={progressOf} onOpen={go} />}
        {phase === 'setup' && <SetupPhase plant={plant} edit={edit} units={units} engine={engine} calculation={calculation} findings={findings} onNext={() => go('plant')} />}
        {phase === 'plant' && <PlantPhase plant={plant} edit={edit} undo={back} redo={again} board={board} front={front} setFront={setFront} findings={findings} engine={calculation} units={units} onShow={showBlock} view={{ ...view, level }} setView={setView} onSee={see} onEnter={enter} onLeave={leave} onNext={() => go('results')} />}
        {phase === 'results' && <ResultsPhase plant={plant} edit={edit} units={units} study={study} step={sheet} setStep={setSheet} level={level} onLevel={(id) => setView({ level: id, selection: [], data: false })} findings={findings} engine={calculation} onShow={showBlock} onOpen={go} />}
      </Deck>
    </div>
  );
}
export default function PlantWorkspace({ id, phase }: { id: string; phase: Phase }) {
  const ready = useBrowserReady();
  return ready ? <Load id={id} phase={phase} /> : null;
}
function Load({ id, phase }: { id: string; phase: Phase }) {
  const [opened] = useState((): { plant?: OpenedPlant; problem?: string } => { const kept = unsavedPlants.get(id); if (kept) return { plant: kept }; try { return { plant: { saved: plantStore.load(id), draft: null } }; } catch (e) { return { problem: (e as Error).message }; } });
  if (opened.plant) return <Open opened={opened.plant} initial={phase} />;
  return <section className={styles.notice} role="alert"><h1>This plant cannot be opened</h1><p>{opened.problem}</p><p><Link href="/plants">All plants</Link></p></section>;
}
