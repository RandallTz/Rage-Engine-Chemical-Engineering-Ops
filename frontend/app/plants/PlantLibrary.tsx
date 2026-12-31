'use client';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { downloadText, type StoredEntry } from '../../modules/document-store';
import { deleteBoard } from '../../modules/whiteboard';
import { requestCalculation } from './engine/client';
import { forgetKept } from './engine/keptResults';
import { withProposedUnits } from './engine/revision';
import { StageLine, SubstanceNames } from './matter';
import { importPlant, newPlant, newPlantId, plantFileName, plantStore, unsavedPlants } from './plantStore';
import styles from './plants.module.css';
import { forgetDrawings } from './drawingStore';
import { TEMPLATES, type PlantTemplate } from './templates';

const NONE: StoredEntry[] = [];
let blocked = '';
const entries = () => { try { const rows = plantStore.list(); blocked = ''; return rows; } catch (e) { blocked = (e as Error).message; return NONE; } };
const when = (iso: string) => (iso ? new Date(iso).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' }) : '–');

/** What the plant is, at a glance: its stages and its substances. */
function Glimpse({ id, savedAt }: { id: string; savedAt: string }) {
  const plant = useMemo(() => { void savedAt; try { return plantStore.load(id).document; } catch { return null; } }, [id, savedAt]); // Read again after each save.
  return <div className={styles.glimpse}>{plant && <><StageLine plant={plant} most={4} /><SubstanceNames plant={plant} most={4} /></>}</div>;
}

/** A plant that is ready to open. It is only drawn here: nothing is saved until a copy is opened. */
function Template({ template, onOpen, busy }: { template: PlantTemplate; onOpen: () => void; busy: boolean }) {
  const [plant] = useState(() => template.build('template'));
  return <li><div><h3>{template.name}</h3><p>{template.summary}</p></div><div><StageLine plant={plant} /><SubstanceNames plant={plant} /></div><button type="button" className={styles.primary} disabled={busy} aria-label={`Open a copy of ${template.name}`} onClick={onOpen}>{busy ? 'Opening' : 'Open a copy'}</button></li>;
}

export default function PlantLibrary() {
  const rows = useSyncExternalStore(plantStore.subscribe, entries, () => null);
  const unsaved = useSyncExternalStore(unsavedPlants.subscribe, unsavedPlants.list, unsavedPlants.list);
  const router = useRouter(), file = useRef<HTMLInputElement>(null);
  const [name, setName] = useState(''), [message, setMessage] = useState<{ text: string; failed: boolean } | null>(null), [asking, setAsking] = useState<string | null>(null), [opening, setOpening] = useState(false);
  const attempt = (action: () => string | void) => { try { const text = action(); setMessage(text ? { text, failed: false } : null); } catch (e) { setMessage({ text: (e as Error).message, failed: true }); } };
  const create = () => attempt(() => { const plant = newPlant(name); plantStore.save(plant, null); router.push(`/plants/${plant.id}?phase=setup`); });
  /** The published units are those that the Engine proposes today. Without its answer the plant opens all the same, and asks for them. */
  async function openCopy(template: PlantTemplate) {
    setOpening(true); let plant = template.build(newPlantId());
    const names = new Set(entries().map((r) => r.name)); for (let n = 2; names.has(plant.name); n += 1) plant = { ...plant, name: `${template.name} ${n}` };
    try { plant = withProposedUnits(plant, await requestCalculation(plant, AbortSignal.timeout(8000))); } catch { /* The plant says it when it is opened. */ }
    attempt(() => { plantStore.save(plant, null); router.push(`/plants/${plant.id}?phase=plant`); }); setOpening(false);
  }
  async function read(input: HTMLInputElement) {
    const chosen = input.files?.[0]; if (!chosen) return;
    const text = await chosen.text(); input.value = '';
    attempt(() => { const plant = importPlant(text); plantStore.save(plant, null); return `Imported "${plant.name}".`; });
  }
  return (
    <div className={styles.library}>
      <header className={styles.libraryHead}><h1>Plants</h1><p>Choose the substances, design the plant from its stages down to its equipment, then follow each material to the product.</p></header>
      <form className={styles.newPlant} onSubmit={(e) => { e.preventDefault(); if (name.trim()) create(); }}>
        <label htmlFor="plant-name">New plant</label>
        <input id="plant-name" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="Name of the plant" autoComplete="off" />
        <button className={styles.primary} disabled={!name.trim()}>Create</button>
        <button type="button" className={styles.button} onClick={() => file.current?.click()}>Import a plant file</button>
        <input ref={file} type="file" accept=".json,application/json" hidden aria-label="Plant file" onChange={(e) => void read(e.currentTarget)} />
      </form>
      {(message || blocked) && <p className={styles.message} data-failed={!!blocked || message?.failed} role={message?.failed || blocked ? 'alert' : 'status'}>{blocked || message?.text}</p>}
      {unsaved.map(({ id, value: { draft } }) => <div key={id} className={styles.message} data-failed="true" role="alert"><p><strong>The last changes to “{draft.name}” are not saved.</strong> They are kept only until this page is closed or reloaded.</p><Link href={`/plants/${encodeURIComponent(id)}`}>Open it</Link><button className={styles.button} onClick={() => downloadText(plantFileName(draft), plantStore.exportText(draft))}>Export a copy</button><button className={styles.danger} onClick={() => unsavedPlants.release(id)}>Discard the changes</button></div>)}
      <section className={styles.templates} aria-labelledby="plant-templates"><h2 id="plant-templates">Or start from a finished plant</h2>
        <ul>{TEMPLATES.map((t) => <Template key={t.id} template={t} busy={opening} onOpen={() => void openCopy(t)} />)}</ul></section>
      {rows === null ? null : !rows.length ? <p className={styles.noPlants}>There are no plants in this browser. Write a name above to start one, or open a copy of the finished plant.</p> : (
        <ul className={styles.covers} aria-label="Saved plants">{rows.map((row) => (
          <li key={row.id} data-damaged={!!row.error}>
            {row.error ? <div><strong>{row.name}</strong><p className={styles.fieldError}>{row.error}</p></div> : <><Link href={`/plants/${encodeURIComponent(row.id)}`}>{row.name}</Link><Glimpse id={row.id} savedAt={row.savedAt} /></>}
            <footer><small>{when(row.savedAt)}</small>{asking === row.id
              ? <div><span>Delete it for good?</span><button className={styles.danger} onClick={() => { attempt(() => { plantStore.remove(row.id); forgetKept(row.id); forgetDrawings(row.id); void deleteBoard(row.id).catch(() => {}); return `Deleted "${row.name}".`; }); setAsking(null); }}>Delete</button><button className={styles.button} autoFocus onClick={() => setAsking(null)}>Keep</button></div>
              : <div><button aria-label={`Export ${row.name}`} onClick={() => attempt(() => { if (row.error) downloadText(`${row.id}.json`, plantStore.raw(row.id) ?? ''); else { const { document } = plantStore.load(row.id); downloadText(plantFileName(document), plantStore.exportText(document)); } })}>Export</button><button aria-label={`Delete ${row.name}`} onClick={() => setAsking(row.id)}>Delete</button></div>}</footer>
          </li>))}</ul>)}
      <p className={styles.footnote}>Plants are saved only in this browser. Export a plant to keep a copy or to open it on another computer. The dimensions of its drawings in 3D are not in that copy.</p>
    </div>
  );
}
