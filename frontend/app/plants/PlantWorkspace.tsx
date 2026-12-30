'use client';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { downloadText } from '../../modules/document-store';
import { useBrowserReady } from '../models/useBrowserReady';
import { isTextEditing } from '../../modules/unsaved-changes';
import { isPending, plantChecks, unitsOf } from './document/checks';
import Deck, { type SheetBelow } from './Deck';
import { childrenOf, pathTo } from './document/edit';
import { SubstanceNames } from './matter';
import PlantCover from './PlantCover';
import LeaveDialog from './LeaveDialog';
import { plantFileName, plantStore, unsavedPlants } from './plantStore';
import PlantPhase, { type PlantView } from './PlantPhase';
import ResultsPhase from './ResultsPhase';
import SubstancesPhase from './SubstancesPhase';
import { useEngineCatalog, useUnitReadings } from './useEngine';
import { usePlantDocument, type OpenedPlant } from './usePlantDocument';
import styles from './plants.module.css';

const many = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`;
export type Phase = 'cover' | 'substances' | 'plant' | 'results';
const PHASES: { id: Exclude<Phase, 'cover'>; label: string }[] = [{ id: 'substances', label: 'Substances' }, { id: 'plant', label: 'Plant' }, { id: 'results', label: 'Results' }];

function Open({ opened, initial }: { opened: OpenedPlant; initial: Phase }) {
  const router = useRouter(), [leaving, setLeaving] = useState<string | null>(null);
  const { plant, edit, undo, redo, canUndo, canRedo, save, settle, loadSaved, discard, state } = usePlantDocument(opened, setLeaving);
  if (leaving !== null && state.status === 'saved') setLeaving(null); // A later save succeeded: there is nothing to ask.
  const asking = leaving !== null, engine = useEngineCatalog(), { readings, unchecked } = useUnitReadings(useMemo(() => unitsOf(plant), [plant]));
  const [phase, setPhase] = useState(initial), [view, setView] = useState<PlantView>({ level: null, selection: [], data: false });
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
  // Undo can remove the level shown.
  const level = plant.blocks.some((b) => b.id === view.level) ? view.level : null, path = pathTo(plant, level);
  const enter = useCallback((id: string) => setView({ level: id, selection: [], data: false }), []);
  const leave = (id: string | null) => setView({ level: id, selection: path.filter((b) => b.parent === id).map((b) => b.id), data: false });
  const inPlant = phase === 'plant' ? path : [], below: SheetBelow[] = phase === 'cover' || phase === 'substances' ? [] : [
    { id: 'substances', title: 'Substances', detail: plant.substances.length ? <SubstanceNames plant={plant} most={8} /> : 'None chosen yet', onOpen: () => go('substances') },
    ...(phase === 'results' ? [{ id: 'plant', title: 'Plant', detail: many(plant.blocks.filter((b) => b.level === 'stage').length, 'stage'), onOpen: () => go('plant') }] : []),
    ...inPlant.map((b): SheetBelow => ({ id: b.parent ?? 'stages', title: b.parent ? path.find((x) => x.id === b.parent)!.name : 'Stages', detail: many(childrenOf(plant, b.parent).length, b.parent ? 'operation' : 'stage'), onOpen: () => leave(b.parent) }))];
  const depth = ({ cover: 0, substances: 1, plant: 2, results: 6 } as const)[phase] + inPlant.length, label = phase === 'plant' ? inPlant.at(-1)?.name ?? 'Stages' : { cover: plant.name, substances: 'Substances', results: 'Results' }[phase];
  return (
    <div className={styles.workspace}>
      <header className={styles.bar}>
        <Link href="/plants" className={styles.back}>All plants</Link>
        {phase !== 'cover' && <><h1 title={plant.name}><button type="button" onClick={() => go('cover')}>{plant.name}</button></h1>
          <nav className={styles.phases} aria-label="Phases">{PHASES.map((p) => <button key={p.id} type="button" aria-current={phase === p.id ? 'step' : undefined} onClick={() => go(p.id)}>{p.label}{p.id !== 'results' && count(p.id) > 0 && <em aria-label={`${count(p.id)} to complete`}>{count(p.id)}</em>}</button>)}</nav></>}
        <div className={styles.commands}>
          <span role="status">{state.status === 'failed' ? 'Not saved' : `Saved in this browser at ${new Date(state.at).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`}{unchecked > 0 && `, ${unchecked === 1 ? '1 unit' : `${unchecked} units`} not checked yet`}</span>
          <button disabled={!canUndo} onClick={undo} title="Undo (Ctrl+Z)">Undo</button><button disabled={!canRedo} onClick={redo} title="Redo (Ctrl+Y)">Redo</button><button onClick={exportCopy}>Export</button>
        </div>
      </header>
      {state.status === 'failed' && <div className={styles.saveError} role="alert"><p><strong>Not saved.</strong> {state.message}</p>
        {state.code === 'conflict' ? <><button className={styles.button} onClick={() => save(true)}>Keep this version</button><button className={styles.button} onClick={loadSaved}>Open the other version</button></>
          : state.code === 'missing' ? <button className={styles.button} onClick={() => save(true)}>Save it again as it is here</button>
            : state.code === 'invalid' ? <><button className={styles.button} onClick={() => save(true)}>Replace it with this version</button><button className={styles.button} onClick={exportOther}>Export the damaged copy</button></>
              : <button className={styles.button} onClick={() => save()}>Save again</button>}<button className={styles.button} onClick={exportCopy}>Export a copy</button></div>}
      {leaving !== null && <LeaveDialog name={plant.name} reason={state.message} onExport={exportCopy} onStay={() => setLeaving(null)} onLeave={() => { discard(); router.push(leaving); }} />}
      <Deck below={below} depth={depth} label={label}>
        {phase === 'cover' && <PlantCover plant={plant} count={count} onOpen={go} />}
        {phase === 'substances' && <SubstancesPhase plant={plant} edit={edit} engine={engine} onNext={() => go('plant')} />}
        {phase === 'plant' && <PlantPhase plant={plant} edit={edit} undo={undo} redo={redo} findings={findings} units={readings} view={{ ...view, level }} setView={setView} onEnter={enter} onLeave={leave} onSubstances={() => go('substances')} onNext={() => go('results')} />}
        {phase === 'results' && <ResultsPhase plant={plant} findings={findings} units={readings} onOpen={go} />}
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
