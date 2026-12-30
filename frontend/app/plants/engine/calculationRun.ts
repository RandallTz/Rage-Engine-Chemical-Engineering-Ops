/** One long calculation at a time, tied to the revision of the data it was started with. It knows nothing about plants.
 *
 *  const run = createCalculationRun<MyResult>();
 *  run.start('revision of the data', async (signal, report) => { report('solving'); return await ask(signal); });
 *  run.subscribe(listener); run.current(); run.cancel(); run.clear();
 *
 *  A new start cancels the calculation in course. A cancelled or replaced calculation never changes the state again, even
 *  when its answer arrives later. `isOutdated(state, revision)` says that the data changed after the start; the result is
 *  kept so that it can be shown as outdated, and it is current again when the data return to that revision. */
export type RunState<Result, Phase extends string = string> = {
  status: 'idle' | 'running' | 'done' | 'failed' | 'cancelled';
  /** Phase of the calculation in course, as reported by it. */
  phase: Phase | null;
  /** Milliseconds since 1970; `finishedAt` is null until it ends. */
  startedAt: number | null; finishedAt: number | null;
  /** Last finished result, the revision it belongs to and when it was obtained. A later failure or cancellation keeps it. */
  result: Result | null; revision: string | null; resultAt: number | null;
  /** Revision of the last start, whatever its end: a failure or a cancellation belongs to it. */
  attempt: string | null;
  error: unknown;
};
export type CalculationRun<Result, Phase extends string = string> = {
  current: () => RunState<Result, Phase>;
  subscribe: (listener: () => void) => () => void;
  start: (revision: string, work: (signal: AbortSignal, report: (phase: Phase) => void) => Promise<Result>) => Promise<void>;
  cancel: () => void;
  clear: () => void;
  /** Takes a result obtained before for this revision, for example a kept one. It ends the calculation in course. */
  adopt: (result: Result, revision: string, finishedAt: number) => void;
};
export const idleRun = <Result, Phase extends string>(): RunState<Result, Phase> => ({ status: 'idle', phase: null, startedAt: null, finishedAt: null, result: null, revision: null, resultAt: null, attempt: null, error: null });
export const isOutdated = (state: Pick<RunState<unknown>, 'result' | 'revision'>, revision: string) => state.result !== null && state.revision !== revision;

export function createCalculationRun<Result, Phase extends string = string>(now: () => number = Date.now): CalculationRun<Result, Phase> {
  let state = idleRun<Result, Phase>(), stop: AbortController | null = null;
  const listeners = new Set<() => void>();
  const set = (next: RunState<Result, Phase>) => { state = next; for (const listener of [...listeners]) listener(); };
  const cancel = () => { if (!stop) return; stop.abort(); stop = null; set({ ...state, status: 'cancelled', phase: null, finishedAt: now() }); };
  return {
    current: () => state,
    subscribe: (listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    cancel,
    clear: () => { stop?.abort(); stop = null; set(idleRun()); },
    adopt: (result, revision, finishedAt) => { stop?.abort(); stop = null; set({ ...idleRun(), status: 'done', finishedAt, result, revision, resultAt: finishedAt, attempt: revision }); },
    start: async (revision, work) => {
      stop?.abort();
      const own = new AbortController(); stop = own;
      set({ ...state, status: 'running', phase: null, startedAt: now(), finishedAt: null, attempt: revision, error: null });
      try {
        const result = await work(own.signal, (phase) => { if (stop === own) set({ ...state, phase }); });
        if (stop === own) { stop = null; const at = now(); set({ ...state, status: 'done', phase: null, finishedAt: at, result, revision, resultAt: at }); }
      } catch (error) {
        if (stop === own) { stop = null; set({ ...state, status: 'failed', phase: null, finishedAt: now(), error }); }
      }
    },
  };
}
