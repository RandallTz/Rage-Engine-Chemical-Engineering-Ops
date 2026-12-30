'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import { DocumentStoreError, type StoredDocument, type StoreErrorCode } from '../../modules/document-store';
import { useEditHistory } from '../../modules/edit-history';
import { PlantError, type Plant } from './document/contract';
import { plantStore } from './plantStore';

export type SaveState = { status: 'saved' | 'saving' | 'failed'; at: string; code: StoreErrorCode | null; message: string };
/** An open plant: edits with undo and redo, saved in the browser shortly after each one. */
export function usePlantDocument(opened: StoredDocument<Plant>) {
  const { value: plant, set, undo, redo, reset, canUndo, canRedo } = useEditHistory(opened.document);
  const saved = useRef(opened), latest = useRef(plant);
  const [state, setState] = useState<SaveState>({ status: 'saved', at: opened.savedAt, code: null, message: '' });
  const save = useCallback((force = false) => {
    if (!force && saved.current.document === latest.current) return;
    try {
      saved.current = plantStore.save(latest.current, saved.current.stamp, force);
      setState({ status: 'saved', at: saved.current.savedAt, code: null, message: '' });
    } catch (e) { setState((s) => ({ ...s, status: 'failed', code: e instanceof DocumentStoreError ? e.code : 'unavailable', message: e instanceof Error ? e.message : String(e) })); }
  }, []);
  useEffect(() => {
    latest.current = plant;
    if (saved.current.document === plant) return;
    const timer = setTimeout(() => save(), 300);
    return () => clearTimeout(timer);
  }, [plant, save]);
  useEffect(() => {
    const flush = () => save();
    window.addEventListener('pagehide', flush);
    return () => { window.removeEventListener('pagehide', flush); flush(); };
  }, [save]);

  /** Applies one edit. Returns null, or the reason why the document does not admit it. */
  const edit = useCallback((change: (plant: Plant) => Plant, group: string | null = null): string | null => {
    try { set(change(plant), group); return null; }
    catch (e) { if (e instanceof PlantError) return e.reason; throw e; }
  }, [plant, set]);
  const loadSaved = useCallback(() => {
    const other = plantStore.load(saved.current.document.id);
    saved.current = other; latest.current = other.document; reset(other.document);
    setState({ status: 'saved', at: other.savedAt, code: null, message: '' });
  }, [reset]);
  return { plant, edit, undo, redo, canUndo, canRedo, save, loadSaved, state };
}
export type EditPlant = ReturnType<typeof usePlantDocument>['edit'];
