'use client';
/** A small table on the drawing for each stream: every substance and the total, in the unit that the person chooses. A stream
 *  leaves one element and enters the next, so its table says both. The values come from the Engine. */
import { useCallback, useMemo, useState } from 'react';
import type { DiagramEdge } from '../../modules/block-diagram';
import type { Plant } from './document/contract';
import { rootStream } from './document/edit';
import type { DisplayUnits } from './engine/displayUnits';
import { printed } from './engine/displayUnits';
import type { Basis, MaterialValues } from './engine/usePlantEngine';
import { isCurrent, type Calculation } from './Calculation';
import { Swatch } from './matter';
import { useRoomy } from './useWide';
import styles from './plants.module.css';

export const TABLE_UNITS = {
  'kg/h': { label: 'kg/h', basis: 'mass', show: 'amount' }, 'kg/s': { label: 'kg/s', basis: 'mass', show: 'amount' },
  'kmol/h': { label: 'kmol/h', basis: 'mole', show: 'amount' }, 'mol/s': { label: 'mol/s', basis: 'mole', show: 'amount' },
  'percent-mass': { label: '% by mass', basis: 'mass', show: 'percent' }, 'percent-mole': { label: '% by moles', basis: 'mole', show: 'percent' },
  'fraction-mass': { label: 'Mass fraction', basis: 'mass', show: 'fraction' }, 'fraction-mole': { label: 'Mole fraction', basis: 'mole', show: 'fraction' },
} as const satisfies Record<string, { label: string; basis: Basis; show: 'amount' | 'percent' | 'fraction' }>;
export type TableUnit = keyof typeof TABLE_UNITS;
/** `on`: they are drawn. `fits`: the window has room to read them; when it has not, they are never drawn. */
export type StreamTables = { on: boolean; fits: boolean; unit: TableUnit; setOn: (on: boolean) => void; choose: (unit: TableUnit) => void };
const KEY = 'rage.plants.tables', isUnit = (v: unknown): v is TableUnit => typeof v === 'string' && Object.hasOwn(TABLE_UNITS, v);
function kept(): { on: boolean; unit: TableUnit } { try { const v = JSON.parse(localStorage.getItem(KEY) ?? '{}'); return { on: v?.on !== false, unit: isUnit(v?.unit) ? v.unit : 'kg/h' }; } catch { return { on: true, unit: 'kg/h' }; } }
/** Whether the tables are shown, and their unit: the same in Plant and in Results, and the next time. */
export function useStreamTables(): StreamTables {
  const [state, setState] = useState(kept), change = useCallback((next: Partial<typeof state>) => setState((s) => { const all = { ...s, ...next }; try { localStorage.setItem(KEY, JSON.stringify(all)); } catch { /* Only for this visit. */ } return all; }), []);
  const fits = useRoomy();
  return useMemo(() => ({ ...state, on: state.on && fits, fits, setOn: (on) => change({ on }), choose: (unit) => change({ unit }) }), [state, fits, change]);
}

/** What a stream carries: the current result, or what was given when it leaves a raw material. Null: not calculated. */
export function streamValues(plant: Plant, id: string, basis: Basis, engine: Pick<Calculation, 'result' | 'outdated' | 'calculation'>): MaterialValues | null {
  const stream = plant.streams.find((s) => s.id === id); if (!stream) return null;
  const root = rootStream(plant, stream), from = 'material' in root.from ? root.from.material : null, found = isCurrent(engine as Calculation) ? engine.result!.materials[basis].find((c) => c.id === root.id) : null;
  return found ?? (from ? engine.calculation?.materials[basis].find((c) => c.id === from) ?? null : null);
}
export type Row = { id: string; name: string; value: number | null };
/** The table in a unit. `unit` is the one really used: data that cannot be converted keep their own. */
export function streamRows(plant: Plant, values: MaterialValues | null, chosen: TableUnit, convert: DisplayUnits['convert']): { unit: string; other: boolean; rows: Row[]; total: number | null } {
  const { basis, show, label } = TABLE_UNITS[chosen], share = (id: string) => values?.shares.find((s) => s.substance === id);
  const rate = show === 'amount' && !!values?.unit?.endsWith('/h') && values.basis === basis, can = rate && convert(1, values!.unit!, chosen) !== null;
  const turn = (v: number | null | undefined) => (v === null || v === undefined ? null : can ? convert(v, values!.unit!, chosen) : v);
  const other = !!values && (show === 'amount' ? !!values.unit && values.unit !== chosen && !can : values.basis !== basis);
  const unit = !other ? label : show === 'amount' ? printed(values!.unit!) : TABLE_UNITS[`${show}-${values!.basis}`].label;
  return { unit, other, rows: plant.substances.map((s) => ({ id: s.id, name: s.name, value: turn(share(s.id)?.[show]) })), total: turn(show === 'amount' ? values?.total : values?.[show]) };
}
const brief = (x: number) => Number(x.toPrecision(4)).toLocaleString('en', { maximumFractionDigits: 6 });
const MOST = 6, WIDTH = 178, HEAD = 30, ROW = 21, FOOT = 25;

function StreamTable({ plant, name, outdated, values, tables, units, onPick }: { plant: Plant; name: string; /** There is a result, of before the last edit. */ outdated: boolean; values: MaterialValues | null; tables: StreamTables; units: DisplayUnits; onPick: () => void }) {
  const { unit, other, rows, total } = streamRows(plant, values, tables.unit, units.convert), more = rows.length - MOST, shown = more > 0 ? rows.slice(0, MOST - 1) : rows;
  const old = !values && outdated, none = values ? 'Not known' : old ? 'The result is outdated' : 'Not calculated yet';
  const cell = (v: number | null) => (v !== null ? brief(v) : <span className={styles.pending} title={none}><span className={styles.hidden}>{none}</span></span>);
  return <div className={styles.streamTable} role="group" aria-label={`Contents of stream ${name}`}>
    <header><button type="button" className="nopan" aria-label={`Select stream ${name}`} onClick={onPick}>{name}</button>
      <select className="nopan nodrag nowheel" aria-label={`Unit of the tables, at stream ${name}`} title="Change the unit of all the tables" value={tables.unit} onChange={(e) => tables.choose(e.target.value as TableUnit)}>{Object.entries(TABLE_UNITS).map(([id, u]) => <option key={id} value={id}>{u.label}</option>)}</select></header>
    <table><tbody>{shown.map((r) => <tr key={r.id}><th scope="row" title={r.name}><Swatch substances={plant.substances} id={r.id} />{r.name}</th><td>{cell(r.value)}</td></tr>)}{more > 0 && <tr><th scope="row" colSpan={2}>and {rows.length - shown.length} more in Materials</th></tr>}</tbody>
      <tfoot><tr><th scope="row">Total{other && <small> in {unit}</small>}{old && <small> outdated</small>}</th><td>{cell(total)}</td></tr></tfoot></table></div>;
}
/** The streams of a drawing with their tables beside them. */
export function withTables(plant: Plant, edges: DiagramEdge[], engine: Calculation, tables: StreamTables, units: DisplayUnits, onPick: (id: string) => void): DiagramEdge[] {
  if (!tables.on || !plant.substances.length) return edges;
  const height = HEAD + ROW * Math.min(MOST, plant.substances.length) + FOOT + 4, { basis } = TABLE_UNITS[tables.unit];
  return edges.map((e) => (e.kind !== 'material' ? e : { ...e, card: { width: WIDTH, height, content: <StreamTable plant={plant} outdated={!!engine.result && !isCurrent(engine)} name={e.label ?? ''} values={streamValues(plant, e.id, basis, engine)} tables={tables} units={units} onPick={() => onPick(e.id)} /> } }));
}
/** In a narrow window the tables could not be read, so they are left out and this says where the same numbers are. */
export const TablesButton = ({ tables, className, instead }: { tables: StreamTables; className?: string; instead: string }) => (!tables.fits ? <span className={styles.noTables}>{instead}</span> : <button type="button" className={className} onClick={() => tables.setOn(!tables.on)}>{tables.on ? 'Hide tables' : 'Show tables'}</button>);
