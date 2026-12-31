'use client';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useEditHistory } from '../../modules/edit-history';
import { BoardError, BoardStorageError, deleteBoard, forgetUnusedImages, loadBoard, saveBoard, type Board, type BoardProblem } from '../../modules/whiteboard';

/** The two sheets that the simulator draws itself. */
export const PLANT_SHEET = 'plant', MODEL_SHEET = 'model';
const firstBoard = (id: string): Board => ({ format: 'rage.whiteboard', version: 1, id, sheets: [
  { id: PLANT_SHEET, name: 'Plant', kind: 'host', paper: 'white', visible: true, marks: [] },
  { id: MODEL_SHEET, name: 'Mathematics', kind: 'host', paper: 'graph', visible: false, marks: [] },
  { id: 'notes', name: 'Notes', kind: 'free', paper: 'tracing', visible: true, marks: [] }] });
export type BoardProblemState = { code: BoardProblem; message: string };

/** The sheets over the drawing of a plant, with their own undo, saved apart from the plant. */
export function useBoard(plant: string) {
  const { value: board, set, undo, redo, reset, canUndo, canRedo } = useEditHistory(() => firstBoard(plant));
  const latest = useRef(board), saved = useRef<{ board: Board; stamp: string | null }>({ board, stamp: null }), writing = useRef<Promise<void>>(Promise.resolve());
  const [ready, setReady] = useState(false), [problem, setProblem] = useState<BoardProblemState | null>(null), failed = useRef(false);
  useLayoutEffect(() => { latest.current = board; }, [board]);
  const say = useCallback((e: unknown) => { failed.current = true; setProblem({ code: e instanceof BoardStorageError ? e.code : 'unavailable', message: (e as Error).message }); }, []);
  const load = useCallback(async () => {
    try {
      const kept = await loadBoard(plant); if (kept) { saved.current = kept; latest.current = kept.board; reset(kept.board); void forgetUnusedImages(kept.board).catch(() => {}); }
      failed.current = false; setProblem(null); setReady(true);
    } catch (e) { say(e); }
  }, [plant, reset, say]);
  useEffect(() => { void Promise.resolve().then(load); }, [load]);
  /** Deletes stored sheets that cannot be read, once the person has confirmed it. If they can be read by now, they are opened. */
  const startOver = useCallback(async () => {
    try { await loadBoard(plant); } catch (e) { if (!(e instanceof BoardStorageError) || e.code !== 'invalid') { say(e); return; } try { await deleteBoard(plant); } catch (x) { say(x); return; } }
    await load();
  }, [plant, load, say]);
  /** One write at a time, always of the latest sheets. */
  const save = useCallback((force = false) => {
    writing.current = writing.current.then(async () => {
      if (latest.current === saved.current.board && !force) return;
      try { saved.current = await saveBoard(latest.current, saved.current.stamp, force); failed.current = false; setProblem(null); setReady(true); } catch (e) { say(e); }
    });
    return writing.current;
  }, [say]);
  useEffect(() => { if (!ready) return; const timer = setTimeout(() => void save(), 400); return () => clearTimeout(timer); }, [board, ready, save]);
  useEffect(() => {
    if (!ready) return;
    const hide = () => void save(), stay = (e: BeforeUnloadEvent) => { if (failed.current && latest.current !== saved.current.board) e.preventDefault(); };
    window.addEventListener('pagehide', hide); window.addEventListener('beforeunload', stay);
    return () => { window.removeEventListener('pagehide', hide); window.removeEventListener('beforeunload', stay); hide(); };
  }, [ready, save]);
  /** Applies a change to the latest sheets. Returns null, or why it is not possible. */
  const change = useCallback((f: (b: Board) => Board, group: string | null = null): string | null => {
    if (!ready) return 'The sheets are not open yet.';
    try { const next = f(latest.current); if (next !== latest.current) { latest.current = next; set(next, group); } return null; } catch (e) { if (e instanceof BoardError) return e.message.replace(/^board: /, ''); throw e; }
  }, [ready, set]);
  return { board, ready, problem, change, undo, redo, canUndo, canRedo, reload: load, startOver, replace: useCallback(() => void save(true), [save]), retry: useCallback(() => void save(), [save]) };
}
export type PlantBoard = ReturnType<typeof useBoard>;
