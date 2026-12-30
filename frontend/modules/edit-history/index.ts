import { useCallback, useState } from 'react';

/** Undo and redo over whole immutable values. */
export type History<T> = { past: readonly T[]; present: T; future: readonly T[]; group: string | null };
export const createHistory = <T>(present: T): History<T> => ({ past: [], present, future: [], group: null });
/** Consecutive edits with the same non-null `group` become one step, for example repeated arrow-key moves. */
export function record<T>(history: History<T>, next: T, group: string | null = null, limit = 200): History<T> {
  if (Object.is(next, history.present)) return history;
  const merge = group !== null && group === history.group;
  return { past: merge ? history.past : [...history.past, history.present].slice(-limit), present: next, future: [], group };
}
export function undo<T>(history: History<T>): History<T> {
  if (!history.past.length) return history;
  return { past: history.past.slice(0, -1), present: history.past[history.past.length - 1], future: [history.present, ...history.future], group: null };
}
export function redo<T>(history: History<T>): History<T> {
  if (!history.future.length) return history;
  return { past: [...history.past, history.present], present: history.future[0], future: history.future.slice(1), group: null };
}

export function useEditHistory<T>(initial: T | (() => T)) {
  const [history, setHistory] = useState<History<T>>(() => createHistory(typeof initial === 'function' ? (initial as () => T)() : initial));
  return {
    value: history.present, canUndo: history.past.length > 0, canRedo: history.future.length > 0,
    set: useCallback((next: T, group: string | null = null) => setHistory((h) => record(h, next, group)), []),
    undo: useCallback(() => setHistory(undo), []),
    redo: useCallback(() => setHistory(redo), []),
    reset: useCallback((value: T) => setHistory(createHistory(value)), []),
  };
}
