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
 *  THE SUBSTANCES (given raw materials and calculated streams, in one form)
 *    engine.materials(level, 'mass' | 'mole')   the columns of a level in order: total, amount, percent and fraction of each
 *                               substance, the state and the reasons in words; null is "not known". See materials.ts
 *    engine.material(id, basis) the values of one raw material, for a bar or a panel; null until Python has answered
 *
 *  The result lives in memory only. It is never written into the plant document. */
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react';
import type { Plant } from '../document/contract';
import { calculatePlant, answerFor, describeError, requestCalculation, type EngineError, type RunPhase } from './client';
import { createCalculationRun, idleRun, isOutdated, type RunState } from './calculationRun';
import type { Availability, EngineFinding, MaterialValues, PlantCalculation, PlantResult } from './contract';
import { materialTable, type Basis, type MaterialColumn } from './materials';
import { describedRevision, numericRevision } from './revision';

export { withProposedUnits, withUnit } from './revision';
export type { Availability, Balance, EngineFinding, MaterialValues, PlantCalculation, PlantResult, ResultEquipment, ResultNotice, ResultStream, UnitOption } from './contract';
export type { EngineError, RunPhase } from './client';
export type { Basis, MaterialColumn } from './materials';

export type PlantEngine = {
  check: 'loading' | 'ready' | 'offline' | 'failed'; checkMessage: string | null; recheck: () => void;
  calculation: PlantCalculation | null; availability: (block: string) => Availability | null; findings: EngineFinding[]; ready: boolean;
  run: () => void; cancel: () => void; status: RunState<PlantResult>['status']; phase: RunPhase | null; startedAt: number | null; finishedAt: number | null; error: EngineError | null;
  failed: boolean; cancelled: boolean;
  result: PlantResult | null; outdated: boolean;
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

  const [calculation] = useState(() => createCalculationRun<PlantResult, RunPhase>());
  const state = useSyncExternalStore(calculation.subscribe, calculation.current, () => IDLE);
  useEffect(() => () => calculation.cancel(), [calculation]);
  // Another plant in the same screen starts without the result of the previous one.
  useEffect(() => () => calculation.clear(), [calculation, plant.id]);

  const current = checked?.revision === described ? checked : null, known = answerFor(checked?.calculation, plant), result = answerFor(state.result, plant), outdated = !!result && isOutdated(state, numeric);
  return {
    check: !current ? 'loading' : current.calculation ? 'ready' : current.error?.code === 'offline' ? 'offline' : 'failed', checkMessage: current?.error?.message ?? null, recheck,
    calculation: known, availability: (block) => known?.availability.find((row) => row.block === block) ?? null,
    findings: known?.findings ?? [], ready: !!current?.calculation?.ready,
    run: () => { void calculation.start(numeric, (signal, report) => calculatePlant(plant, signal, report)); }, cancel: calculation.cancel,
    status: state.status, phase: state.phase, startedAt: state.startedAt, finishedAt: state.finishedAt, error: state.status === 'failed' ? describeError(state.error, plant) : null,
    failed: state.status === 'failed' && state.attempt === numeric, cancelled: state.status === 'cancelled' && state.attempt === numeric,
    result, outdated,
    materials: (level, basis) => materialTable(plant, level, basis, { calculation: known, calculationIsCurrent: !!current, calculationFailed: !!current && !current.calculation, result, resultIsCurrent: !!result && !outdated }),
    material: (id, basis) => known?.materials[basis].find((c) => c.id === id) ?? null,
  };
}
