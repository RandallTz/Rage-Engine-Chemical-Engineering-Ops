'use client';
/** The whole interface between the plant screen and the Engine. The screen draws what this hook returns and calculates nothing.
 *
 *  const engine = usePlantEngine(plant);
 *
 *  BEFORE A RUN (updates by itself a moment after each edit)
 *    engine.check               'loading' | 'ready' | 'offline' | 'failed'; `engine.checkMessage` says why it failed
 *    engine.availability(id)    can the Engine calculate this equipment, as what, with which published units, and why not
 *    engine.findings            what is missing or wrong, each with its block, material or stream, its field and its message;
 *                               a `note` is information (values of the published unit in use) and stops nothing
 *    engine.ready               nothing is missing: the plant can run
 *    withUnit(plant, id, ref)   the plant with a chosen unit: pass it to the ordinary edit of the document
 *    withProposedUnits(plant, engine.calculation)   the plant with every single proposal accepted, in one edit
 *
 *  THE RUN (steady state)
 *    engine.run()               starts it; engine.cancel() stops it, also in the Engine
 *    engine.status              'idle' | 'running' | 'done' | 'failed' | 'cancelled'
 *    engine.phase               'checking' | 'preparing' | 'solving' | 'reading' while it runs; engine.startedAt for a clock
 *    engine.failed, .cancelled  the last run ended so, and its numbers are still those of the plant shown (a new name keeps it)
 *    engine.error               message in words and, when it is known, the block it belongs to
 *
 *  THE RESULT (SI; see contract.ts)
 *    engine.result              streams, equipment, balances and notices, or null
 *    engine.outdated            the plant changed after this result: show it as outdated or hide it, never as current.
 *                               A new name or position does not outdate it; undoing the edit makes it current again.
 *
 *    engine.finishedAt          when it was calculated; engine.earlier: that was before this plant was opened, so the Engine
 *                               may have changed since. No answer of the Engine says its version
 *    engine.notKept             why the last result could not be kept in this browser, or null; engine.keepAgain() tries again
 *
 *  THE SUBSTANCES (given raw materials and calculated streams, in one form)
 *    engine.materials(level, 'mass' | 'mole')   the columns of a level in order: total, amount, percent and fraction of each
 *                               substance, the state and the reasons in words; null is "not known". See materials.ts
 *    engine.material(id, basis) the values of one raw material, for a bar or a panel; null until Python has answered
 *
 *    engine.adopt(result, revision, at)   takes a result obtained before, of a study or a kept version
 *
 *  The last result is kept in this browser, beside the plant (keptResults.ts). It is never written into the plant document. */
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react';
import type { Plant } from '../document/contract';
import { calculatePlant, answerFor, describeError, requestCalculation, type EngineError, type RunPhase } from './client';
import { createCalculationRun, idleRun, isOutdated, type RunState } from './calculationRun';
import type { Availability, EngineFinding, MaterialValues, PlantCalculation, PlantResult } from './contract';
import { materialTable, type Basis, type MaterialColumn } from './materials';
import { keepLast, readKept, type Kept } from './keptResults';
import { describedRevision, numericRevision } from './revision';

export { withProposedUnits, withUnit } from './revision';
export type { Availability, Balance, EngineFinding, MaterialValues, PlantCalculation, PlantResult, ResultEquipment, ResultNotice, ResultStream, UnitOption } from './contract';
export type { EngineError, RunPhase } from './client';
export type { Basis, MaterialColumn } from './materials';

export type PlantEngine = {
  check: 'loading' | 'ready' | 'offline' | 'failed'; checkMessage: string | null; recheck: () => void;
  calculation: PlantCalculation | null; availability: (block: string) => Availability | null; findings: EngineFinding[]; ready: boolean;
  run: () => void; cancel: () => void; adopt: (result: PlantResult, revision: string, finishedAt: number) => void; status: RunState<PlantResult>['status']; phase: RunPhase | null; startedAt: number | null; finishedAt: number | null; error: EngineError | null;
  failed: boolean; cancelled: boolean;
  result: PlantResult | null; /** What was calculated to get it (`numericRevision`). */ resultOf: string | null; outdated: boolean; earlier: boolean; notKept: string | null; keepAgain: () => void;
  materials: (level: string | null, basis: Basis) => MaterialColumn[]; material: (id: string, basis: Basis) => MaterialValues | null;
};
type Checked = { revision: string; calculation: PlantCalculation | null; error: EngineError | null };
const IDLE = idleRun<PlantResult, RunPhase>();
/** Fired by ConexionProvider when the service answers again. */
const RECONNECTED = 'api-reconectada';

export function usePlantEngine(plant: Plant, delay = 400): PlantEngine {
  const described = useMemo(() => describedRevision(plant), [plant]), numeric = useMemo(() => numericRevision(plant), [plant]);
  const [checked, setChecked] = useState<Checked | null>(null), [turn, setTurn] = useState(0);
  const recheck = useCallback(() => { setChecked(null); setTurn((n) => n + 1); }, []);
  useEffect(() => {
    const stop = new AbortController(), asked = { ...JSON.parse(described), layout: {} } as Plant;
    const timer = setTimeout(() => {
      requestCalculation(asked, stop.signal).then((calculation) => ({ calculation, error: null }), (error) => ({ calculation: null, error: describeError(error, asked) }))
        .then((answer) => { if (!stop.signal.aborted) setChecked({ revision: described, ...answer }); });
    }, delay);
    return () => { clearTimeout(timer); stop.abort(); };
  }, [described, delay, turn]);
  useEffect(() => { window.addEventListener(RECONNECTED, recheck); return () => window.removeEventListener(RECONNECTED, recheck); }, [recheck]);

  const [openedAt] = useState(() => Date.now()), [unkept, setUnkept] = useState<{ plant: string; why: string | null } | null>(null);
  const keep = useCallback((last: Kept) => setUnkept({ plant: plant.id, why: keepLast(plant.id, last) }), [plant.id]);
  const [calculation] = useState(() => createCalculationRun<PlantResult, RunPhase>());
  const state = useSyncExternalStore(calculation.subscribe, calculation.current, () => IDLE);
  useEffect(() => () => calculation.cancel(), [calculation]);
  // A plant opens with its last result. Another plant in the same screen starts without the result of the previous one.
  useEffect(() => {
    const last = readKept(plant.id).kept?.last;
    if (last) calculation.adopt(last.result, last.revision, last.finishedAt);
    return () => calculation.clear();
  }, [calculation, plant.id]);
  const adopt = useCallback((next: PlantResult, revision: string, finishedAt: number) => { calculation.adopt(next, revision, finishedAt); keep({ result: next, revision, finishedAt }); }, [calculation, keep]);

  const current = checked?.revision === described ? checked : null, known = answerFor(checked?.calculation, plant), last = answerFor(state.result, plant);
  // The plant can be again one that was kept with its result, for example after an undo.
  const version = last && !isOutdated(state, numeric) ? null : readKept(plant.id).kept?.versions.find((v) => v.revision === numeric) ?? null, result = version?.result ?? last, outdated = !!result && !version && isOutdated(state, numeric);
  const finishedAt = version?.finishedAt ?? state.resultAt;
  return {
    check: !current ? 'loading' : current.calculation ? 'ready' : current.error?.code === 'offline' ? 'offline' : 'failed', checkMessage: current?.error?.message ?? null, recheck,
    calculation: known, availability: (block) => known?.availability.find((row) => row.block === block) ?? null,
    findings: known?.findings ?? [], ready: !!current?.calculation?.ready,
    run: () => { void calculation.start(numeric, async (signal, report) => { const found = await calculatePlant(plant, signal, report); if (!signal.aborted) keep({ result: found, revision: numeric, finishedAt: Date.now() }); return found; }); },
    cancel: calculation.cancel, adopt,
    status: state.status, phase: state.phase, startedAt: state.startedAt, finishedAt, error: state.status === 'failed' ? describeError(state.error, plant) : null,
    failed: state.status === 'failed' && state.attempt === numeric, cancelled: state.status === 'cancelled' && state.attempt === numeric,
    result, resultOf: !result ? null : version ? numeric : state.revision, outdated, earlier: !!result && finishedAt !== null && finishedAt < openedAt, notKept: unkept?.plant === plant.id ? unkept.why : null,
    keepAgain: () => { if (state.result && state.revision !== null) keep({ result: state.result, revision: state.revision, finishedAt: state.resultAt ?? Date.now() }); },
    materials: (level, basis) => materialTable(plant, level, basis, { calculation: known, calculationIsCurrent: !!current, calculationFailed: !!current && !current.calculation, result, resultIsCurrent: !!result && !outdated }),
    material: (id, basis) => known?.materials[basis].find((c) => c.id === id) ?? null,
  };
}
