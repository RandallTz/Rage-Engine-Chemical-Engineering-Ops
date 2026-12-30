'use client';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { DocumentStoreError, type StoredDocument, type StoreErrorCode } from '../../modules/document-store';
import { useEditHistory } from '../../modules/edit-history';
import { commitFocusedField, useLeaveGuard } from '../../modules/unsaved-changes';
import { PlantError, type Plant } from './document/contract';
import { plantStore, unsavedPlants } from './plantStore';

export type SaveState = { status: 'saved' | 'failed'; at: string; code: StoreErrorCode | null; message: string };
/** `saved` is the copy in the browser; `draft` is a later version that could not be saved when the plant was closed. */
export type OpenedPlant = { saved: StoredDocument<Plant>; draft: Plant | null };
/** The saved copy is not the one this window knows: it was changed, deleted or damaged elsewhere. */
const ELSEWHERE: readonly (StoreErrorCode | null)[] = ['conflict', 'missing', 'invalid'];

/** An open plant: edits with undo and redo, saved in the browser shortly after each one. `onBlocked` receives the
 *  address of a link that was stopped because the last changes are not saved. */
export function usePlantDocument(opened: OpenedPlant, onBlocked: (address: string) => void) {
  const { value: plant, set, undo, redo, reset, canUndo, canRedo } = useEditHistory(opened.draft ?? opened.saved.document);
  const saved = useRef(opened.saved), latest = useRef(plant), problem = useRef<StoreErrorCode | null>(null), discarded = useRef(false);
  const [state, setState] = useState<SaveState>({ status: opened.draft ? 'failed' : 'saved', at: opened.saved.savedAt, code: null, message: opened.draft ? 'These changes were kept when you left the plant.' : '' });
  /** True when the browser holds the latest version. */
  const save = useCallback((force = false): boolean => {
    if (force || saved.current.document !== latest.current || ELSEWHERE.includes(problem.current)) {
      try { saved.current = plantStore.save(latest.current, saved.current.stamp, force); }
      catch (e) {
        const code = problem.current = e instanceof DocumentStoreError ? e.code : 'unavailable', message = e instanceof Error ? e.message : String(e);
        setState((s) => (s.status === 'failed' && s.code === code && s.message === message ? s : { ...s, status: 'failed', code, message }));
        return false;
      }
    }
    problem.current = null;
    const at = saved.current.savedAt;
    setState((s) => (s.status === 'saved' && s.at === at ? s : { status: 'saved', at, code: null, message: '' }));
    return true;
  }, []);
  /** Writes the field in use and saves. */
  const settle = useCallback(() => { if (discarded.current) return true; commitFocusedField(); return save(); }, [save]);
  useLayoutEffect(() => { latest.current = plant; }, [plant]);
  useEffect(() => { const timer = setTimeout(() => save(), 300); return () => clearTimeout(timer); }, [plant, save]);
  useLeaveGuard(settle, onBlocked);
  useEffect(() => {
    const id = saved.current.document.id;
    unsavedPlants.release(id);
    return () => { if (!discarded.current && !save()) unsavedPlants.hold(id, { saved: saved.current, draft: latest.current }); };
  }, [save]);

  /** Applies one edit. Returns null, or the reason why the document does not admit it. */
  const edit = useCallback((change: (plant: Plant) => Plant, group: string | null = null): string | null => {
    try { set(change(plant), group); return null; }
    catch (e) { if (e instanceof PlantError) return e.reason; throw e; }
  }, [plant, set]);
  const loadSaved = useCallback(() => {
    let other: StoredDocument<Plant>;
    try { other = plantStore.load(saved.current.document.id); }
    catch { save(); return; } // It was deleted or damaged meanwhile: saving says which.
    saved.current = other; latest.current = other.document; problem.current = null; reset(other.document);
    setState({ status: 'saved', at: other.savedAt, code: null, message: '' });
  }, [reset, save]);
  const discard = useCallback(() => { discarded.current = true; }, []);
  return { plant, edit, undo, redo, canUndo, canRedo, save, settle, loadSaved, discard, state };
}
export type EditPlant = ReturnType<typeof usePlantDocument>['edit'];
