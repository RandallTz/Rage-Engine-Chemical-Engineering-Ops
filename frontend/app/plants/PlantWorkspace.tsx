'use client';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useMemo, useState } from 'react';
import { downloadText } from '../../modules/document-store';
import { useBrowserReady } from '../models/useBrowserReady';
import { isTextEditing } from '../../modules/unsaved-changes';
import { isPending, plantChecks, unitsOf } from './document/checks';
import LeaveDialog from './LeaveDialog';
import { plantFileName, plantStore, unsavedPlants } from './plantStore';
import PlantPhase, { type PlantView } from './PlantPhase';
import ResultsPhase from './ResultsPhase';
import SubstancesPhase from './SubstancesPhase';
import { useEngineCatalog, useUnitReadings } from './useEngine';
import { usePlantDocument, type OpenedPlant } from './usePlantDocument';
import styles from './plants.module.css';

type Phase = 'substances' | 'plant' | 'results';
const PHASES: { id: Phase; label: string }[] = [{ id: 'substances', label: 'Substances' }, { id: 'plant', label: 'Plant' }, { id: 'results', label: 'Results' }];

function Open({ opened, initial }: { opened: OpenedPlant; initial: Phase }) {
  const router = useRouter(), [leaving, setLeaving] = useState<string | null>(null);
  const { plant, edit, undo, redo, canUndo, canRedo, save, settle, loadSaved, discard, state } = usePlantDocument(opened, setLeaving);
  if (leaving !== null && state.status === 'saved') setLeaving(null); // A later save succeeded: there is nothing to ask.
  const asking = leaving !== null, engine = useEngineCatalog(), { readings, unchecked } = useUnitReadings(useMemo(() => unitsOf(plant), [plant]));
  const [phase, setPhase] = useState(initial), [view, setView] = useState<PlantView>({ level: null, selection: [] });
  const packages = useMemo(() => engine.catalog?.paquetes.map((p) => ({ id: p.modelo.id, version: p.modelo.version, admitted: p.especies.filter((e) => e.admitida).map((e) => e.cas) })) ?? null, [engine.catalog]);
  const findings = useMemo(() => plantChecks(plant, { units: readings, packages }), [plant, readings, packages]);
  const go = (next: Phase) => { setPhase(next); window.history.replaceState(null, '', `/plants/${plant.id}?phase=${next}`); };
  const exportCopy = () => downloadText(plantFileName(plant), plantStore.exportText(plant)), exportOther = () => downloadText(`${plant.id}.json`, plantStore.raw(plant.id) ?? '');
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.defaultPrevented || !(e.ctrlKey || e.metaKey)) return;
      const key = e.key.toLowerCase(), field = document.activeElement as HTMLElement | null;
      if (key !== 's' && (asking || isTextEditing(e.target))) return; // The dialog is open, or the browser undoes the typing.
      const action = key === 'z' ? (e.shiftKey ? redo : undo) : key === 'y' ? redo : key === 's' ? () => { settle(); field?.focus(); } : null;
      if (action) { e.preventDefault(); action(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [undo, redo, settle, asking]);
  const count = (p: Phase) => findings.filter((f) => f.phase === p && isPending(f)).length;
  return (
    <div className={styles.workspace}>
      <header className={styles.bar}>
        <Link href="/plants" className={styles.back}>Plants</Link><h1 title={plant.name}>{plant.name}</h1>
        <nav className={styles.phases} aria-label="Phases">{PHASES.map((p, i) => <button key={p.id} type="button" aria-current={phase === p.id ? 'step' : undefined} onClick={() => go(p.id)}><span>{i + 1}</span>{p.label}{p.id !== 'results' && count(p.id) > 0 && <em aria-label={`${count(p.id)} to complete`}>{count(p.id)}</em>}</button>)}</nav>
        <div className={styles.commands}>
          <button className={styles.button} disabled={!canUndo} onClick={undo} title="Undo (Ctrl+Z)">Undo</button><button className={styles.button} disabled={!canRedo} onClick={redo} title="Redo (Ctrl+Y)">Redo</button>
          <button className={styles.button} onClick={exportCopy}>Export</button>
        </div>
      </header>
      {state.status === 'failed' && <div className={styles.saveError} role="alert"><p><strong>Not saved.</strong> {state.message}</p>
        {state.code === 'conflict' ? <><button className={styles.button} onClick={() => save(true)}>Keep this version</button><button className={styles.button} onClick={loadSaved}>Open the other version</button></>
          : state.code === 'missing' ? <button className={styles.button} onClick={() => save(true)}>Save it again as it is here</button>
            : state.code === 'invalid' ? <><button className={styles.button} onClick={() => save(true)}>Replace it with this version</button><button className={styles.button} onClick={exportOther}>Export the damaged copy</button></>
              : <button className={styles.button} onClick={() => save()}>Save again</button>}<button className={styles.button} onClick={exportCopy}>Export a copy</button></div>}
      {leaving !== null && <LeaveDialog name={plant.name} reason={state.message} onExport={exportCopy} onStay={() => setLeaving(null)} onLeave={() => { discard(); router.push(leaving); }} />}
      <div className={styles.phase}>
        {phase === 'substances' && <SubstancesPhase plant={plant} edit={edit} engine={engine} />}
        {phase === 'plant' && <PlantPhase plant={plant} edit={edit} undo={undo} redo={redo} findings={findings} view={view} setView={setView} onSubstances={() => go('substances')} />}
        {phase === 'results' && <ResultsPhase plant={plant} findings={findings} onOpen={go} />}
      </div>
      <footer className={styles.status} role="status">
        <span>{state.status === 'failed' ? 'Not saved' : `Saved in this browser at ${new Date(state.at).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`}</span>
        <span>{engine.status === 'ready' ? 'Calculation service connected' : engine.status === 'loading' ? 'Connecting to the calculation service' : 'Calculation service offline'}</span>
        {unchecked > 0 && <span>{unchecked === 1 ? '1 unit' : `${unchecked} units`} not checked yet</span>}
      </footer>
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
