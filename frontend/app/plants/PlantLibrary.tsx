'use client';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useRef, useState, useSyncExternalStore } from 'react';
import { downloadText, type StoredEntry } from '../../modules/document-store';
import { importPlant, newPlant, plantFileName, plantStore, unsavedPlants } from './plantStore';
import styles from './plants.module.css';

const NONE: StoredEntry[] = [];
let blocked = '';
const entries = () => { try { const rows = plantStore.list(); blocked = ''; return rows; } catch (e) { blocked = (e as Error).message; return NONE; } };
const when = (iso: string) => (iso ? new Date(iso).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' }) : '–');

export default function PlantLibrary() {
  const rows = useSyncExternalStore(plantStore.subscribe, entries, () => null);
  const unsaved = useSyncExternalStore(unsavedPlants.subscribe, unsavedPlants.list, unsavedPlants.list);
  const router = useRouter(), file = useRef<HTMLInputElement>(null);
  const [name, setName] = useState(''), [message, setMessage] = useState<{ text: string; failed: boolean } | null>(null), [asking, setAsking] = useState<string | null>(null);
  const attempt = (action: () => string | void) => { try { const text = action(); setMessage(text ? { text, failed: false } : null); } catch (e) { setMessage({ text: (e as Error).message, failed: true }); } };
  const create = () => attempt(() => { const plant = newPlant(name); plantStore.save(plant, null); router.push(`/plants/${plant.id}`); });
  async function read(input: HTMLInputElement) {
    const chosen = input.files?.[0]; if (!chosen) return;
    const text = await chosen.text(); input.value = '';
    attempt(() => { const plant = importPlant(text); plantStore.save(plant, null); return `Imported "${plant.name}".`; });
  }
  return (
    <div className={styles.library}>
      <header className={styles.libraryHead}><h1>Plants</h1><p>Choose the substances, design the plant from its stages down to its equipment, then read the results.</p></header>
      <form className={styles.newPlant} onSubmit={(e) => { e.preventDefault(); if (name.trim()) create(); }}>
        <label htmlFor="plant-name">New plant</label>
        <input id="plant-name" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="Name of the plant" autoComplete="off" />
        <button className={styles.primary} disabled={!name.trim()}>Create</button>
        <button type="button" className={styles.button} onClick={() => file.current?.click()}>Import a plant file</button>
        <input ref={file} type="file" accept=".json,application/json" hidden aria-label="Plant file" onChange={(e) => void read(e.currentTarget)} />
      </form>
      {(message || blocked) && <p className={styles.message} data-failed={!!blocked || message?.failed} role={message?.failed || blocked ? 'alert' : 'status'}>{blocked || message?.text}</p>}
      {unsaved.map(({ id, value: { draft } }) => <div key={id} className={styles.message} data-failed="true" role="alert"><p><strong>The last changes to “{draft.name}” are not saved.</strong> They are kept only until this page is closed or reloaded.</p><Link href={`/plants/${encodeURIComponent(id)}`}>Open it</Link><button className={styles.button} onClick={() => downloadText(plantFileName(draft), plantStore.exportText(draft))}>Export a copy</button><button className={styles.danger} onClick={() => unsavedPlants.release(id)}>Discard the changes</button></div>)}
      {rows === null ? null : !rows.length ? <p className={styles.noPlants}>There are no plants in this browser.</p> : (
        <table className={`${styles.table} ${styles.stack}`}>
          <thead><tr><th>Name</th><th>Last saved</th><th>Size</th><th><span className={styles.hidden}>Actions</span></th></tr></thead>
          <tbody>{rows.map((row) => (
            <tr key={row.id}>
              <td>{row.error ? <><strong>{row.name}</strong><p className={styles.fieldError}>{row.error}</p></> : <Link href={`/plants/${encodeURIComponent(row.id)}`}>{row.name}</Link>}</td>
              <td data-label="Last saved">{when(row.savedAt)}</td><td data-label="Size" className={styles.number}>{(row.size / 1000).toFixed(1)} kB</td>
              <td className={styles.rowActions}>{asking === row.id
                ? <><span>Delete it for good?</span><button className={styles.danger} onClick={() => { attempt(() => { plantStore.remove(row.id); return `Deleted "${row.name}".`; }); setAsking(null); }}>Delete</button><button className={styles.button} autoFocus onClick={() => setAsking(null)}>Keep</button></>
                : <><button className={styles.button} aria-label={`Export ${row.name}`} onClick={() => attempt(() => { if (row.error) downloadText(`${row.id}.json`, plantStore.raw(row.id) ?? ''); else { const { document } = plantStore.load(row.id); downloadText(plantFileName(document), plantStore.exportText(document)); } })}>Export</button><button className={styles.button} aria-label={`Delete ${row.name}`} onClick={() => setAsking(row.id)}>Delete</button></>}</td>
            </tr>))}</tbody>
        </table>)}
      <p className={styles.footnote}>Plants are saved only in this browser. Export a plant to keep a copy or to open it on another computer.</p>
    </div>
  );
}
