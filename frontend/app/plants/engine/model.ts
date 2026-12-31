'use client';
/** The mathematical model of a published unit, as the Engine deduced it. Python writes every equation; this only asks and reads. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { equationSections, readEquationWorkbenchReport, type EquationFamily, type EquationRow, type EquationWorkbenchReport } from '../../models/equationWorkbench';
import { responseError } from '../../../motores/modelo/assessment';

const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8004';
export type UnitReference = { id: string; version: string; fingerprint: string };
export type UnitModel = { title: string; summary: string; components: { id: string; name: string }[]; ports: { id: string; name: string }[]; volumes: { id: string; name: string }[]; /** `volume` is null for the whole unit. */ assumptions: { text: string; family: string; volume: string | null }[]; limits: string[]; report: EquationWorkbenchReport };
export type UnitModelState = { model: UnitModel | null; error: string | null };
export const FAMILIES: { id: EquationFamily; label: string }[] = [{ id: 'matter', label: 'Matter' }, { id: 'energy', label: 'Energy' }, { id: 'momentum', label: 'Momentum' }, { id: 'thermodynamics', label: 'Thermodynamics' }];

type Published = Omit<UnitModel, 'report' | 'volumes' | 'components'> & { components: { id: string; name: string }[]; model: { id: string; volumenes: { id: string; nombre?: string }[] } };
async function read(url: string, body?: unknown): Promise<unknown> {
  const r = await fetch(`${API}/modelo/${url}`, { ...(body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }), cache: 'no-store', signal: AbortSignal.timeout(45000) }), value = await r.json();
  if (!r.ok) throw responseError(value, r.status, 'The Engine did not give the equations of this unit.');
  return value;
}
export function readUnitModel(value: unknown, report: unknown): UnitModel {
  const t = value as Published, answer = readEquationWorkbenchReport(report), listed = (rows: unknown, ...keys: string[]) => Array.isArray(rows) && rows.every((x) => x && keys.every((k) => typeof (x as Record<string, unknown>)[k] === 'string'));
  if (typeof t?.title !== 'string' || typeof t.summary !== 'string' || !listed(t.components, 'id', 'name') || !listed(t.ports, 'id', 'name') || !listed(t.assumptions, 'text', 'family') || t.assumptions.some((a) => a.volume !== null && typeof a.volume !== 'string') || !Array.isArray(t.limits) || !listed(t.model?.volumenes, 'id')) throw new Error('The model of this unit cannot be read.');
  if (answer.modelId !== t.model.id || answer.replay) throw new Error('The equations do not belong to this unit.');
  return { title: t.title, summary: t.summary, components: t.components, ports: t.ports, volumes: t.model.volumenes.map((v) => ({ id: v.id, name: v.nombre ?? v.id[0].toUpperCase() + v.id.slice(1) })), assumptions: t.assumptions, limits: t.limits.map(String), report: answer };
}
const asked = new Map<string, Promise<UnitModel>>();
/** A published version never changes, so it is asked once. */
export function loadUnitModel(ref: UnitReference): Promise<UnitModel> {
  const { id, version, fingerprint } = ref, key = unitKey(ref); let answer = asked.get(key);
  if (!answer) { answer = (async () => { const unit = await read(`published-templates/${encodeURIComponent(id)}/${encodeURIComponent(version)}`); if ((unit as { certificate?: { fingerprint?: unknown } }).certificate?.fingerprint !== fingerprint) throw new Error('This unit was published again since it was chosen. Choose it again in the data of the equipment.'); return readUnitModel(unit, await read('equation-workbench', { modelo: (unit as Published).model })); })(); answer.catch(() => asked.delete(key)); asked.set(key, answer); }
  return answer;
}
export const unitKey = (u: UnitReference) => `${u.id}/${u.version}/${u.fingerprint}`;
/** The models of the units in use, while the sheet is shown. */
export function useUnitModels(units: UnitReference[], shown: boolean): { of: (u: UnitReference) => UnitModelState | null; retry: () => void } {
  const [states, setStates] = useState<Record<string, UnitModelState>>({}), [turn, setTurn] = useState(0), wanted = shown ? JSON.stringify([...new Map(units.map((u) => [unitKey(u), u])).values()]) : '[]';
  useEffect(() => {
    let on = true;
    for (const u of JSON.parse(wanted) as UnitReference[]) loadUnitModel(u).then((model) => { if (on) setStates((s) => (s[unitKey(u)]?.model === model ? s : { ...s, [unitKey(u)]: { model, error: null } })); }, (e: unknown) => { if (on) setStates((s) => ({ ...s, [unitKey(u)]: { model: null, error: e instanceof TypeError || (e as Error).name === 'TimeoutError' ? 'The Engine does not answer.' : (e as Error).message } })); });
    return () => { on = false; };
  }, [wanted, turn]);
  useEffect(() => { const again = () => setTurn((n) => n + 1); window.addEventListener('api-reconectada', again); return () => window.removeEventListener('api-reconectada', again); }, []);
  const retry = useCallback(() => { setStates({}); setTurn((n) => n + 1); }, []);
  return useMemo(() => ({ of: (u) => states[unitKey(u)] ?? null, retry }), [states, retry]);
}
/** The balances that define a unit now: current and not a consequence of the others. */
export const balancesOf = (m: UnitModel, family: EquationFamily, volume: string): EquationRow[] => equationSections(m.report, family, volume).result.filter((r) => r.kind === 'balance' && !r.dependent);
/** Everything of the Engine about one family in one region. `result` is current; `steps` are the equations that lead to it; `shared` belongs to no
 *  region: given data, ports and what joins the regions. Over every family and region, no equation of the report is left out. */
export function developmentOf(m: UnitModel, family: EquationFamily, volume: string) {
  const { roots, steps, result, shared } = equationSections(m.report, family, volume);
  return { roots, steps: [...steps, ...shared].filter((r) => !r.current), result, shared: shared.filter((r) => r.current) };
}
/** What the flows and masses of some equations are, from the names that Python gives to its quantities. */
export function legendOf(m: UnitModel, rows: EquationRow[]): { latex: string; text: string; unit: string }[] {
  const all = rows.map((r) => r.latex).join(' '), component = (id: string) => m.components.find((c) => c.id === id)?.name ?? `component ${id}`, place = (id: string) => m.ports.find((p) => p.id === id)?.name.toLowerCase() ?? id;
  return m.report.quantities.flatMap((q) => {
    if (!all.includes(q.latex)) return [];
    const flow = /^q__(.+)__([^_]+)\(t\)$/.exec(q.name), mass = /^m__(.+)__([^_]+)\(t\)$/.exec(q.name);
    return flow ? [{ latex: q.latex, text: `${component(flow[2])}, ${place(flow[1])}`, unit: q.unit ?? '' }] : mass && m.volumes.some((v) => v.id === mass[1]) ? [{ latex: q.latex, text: `${component(mass[2])} held`, unit: q.unit ?? '' }] : [];
  });
}
