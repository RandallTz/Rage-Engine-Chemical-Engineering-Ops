import type { ReactNode } from 'react';
import { number } from './Calculation';
import type { Plant } from './document/contract';
import { findBlock } from './document/edit';
import type { DisplayUnits, Measure } from './engine/displayUnits';
import { calculatedAs, type Calculated } from './engine/study';
import type { ColumnProfile } from './engine/contract';
import type { PlantResult, ResultStream } from './engine/usePlantEngine';
import { MaterialBar, Swatch } from './matter';
import System from './System';
import styles from './plants.module.css';

export const PHASE = { liquid: 'Liquid', vapour: 'Vapour', mixed: 'Liquid and vapour' } as const;
export const Value = ({ v }: { v: number | null }) => (v === null ? <span className={styles.unknown}>unknown</span> : <>{number(v)}</>);
const small = (v: number) => (v === 0 ? '0' : v.toExponential(1));
const TEXT = new Set(['From', 'To', 'Phase', 'Calculated as']);
/** `first`: the sheet already has this title, so it is only spoken. */
export function Table({ title, note, head, first, children }: { title: string; first?: boolean; note?: string; head: [ReactNode, string?][]; children: ReactNode }) {
  return <section className={styles.resultSection} aria-label={title} data-first={first}><h3 className={first ? styles.hidden : undefined}>{title}</h3>{note && <p className={styles.quiet}>{note}</p>}<div className={`${styles.materials} ${styles.materialsScroll}`}><table data-plain="true"><thead><tr>{head.map(([name, unit], i) => <th key={i} scope="col" data-text={(typeof name === 'string' && TEXT.has(name)) || undefined}>{name}{unit && <small>{unit}</small>}</th>)}</tr></thead><tbody>{children}</tbody></table></div></section>;
}
type Props = { plant: Plant; result: PlantResult; units: DisplayUnits };
const placeOf = (plant: Plant, e: ResultStream['from']) => (e.block ? findBlock(plant, e.block)?.name : plant.materials.find((m) => m.id === e.material)?.name) ?? 'outside';
const streamName = (plant: Plant, s: ResultStream) => plant.streams.find((x) => x.id === s.id)?.name ?? s.name;
/** In the order of the drawing. */
export const inOrder = (plant: Plant, result: PlantResult) => { const drawn = (s: ResultStream) => plant.streams.findIndex((x) => x.id === s.id); return [...result.streams].sort((a, b) => drawn(a) - drawn(b)); };
const shown = (units: DisplayUnits, m: Measure, v: number | null) => (v === null ? null : units.show(m, v));

/** The row of what was picked on the drawing comes into view. */
const inView = (row: HTMLTableRowElement | null) => row?.scrollIntoView({ block: 'nearest' });
const picked = (on: boolean) => (on ? { 'data-on': true, ref: inView } : {});

export function StreamTables({ plant, result, units, basis, chosen }: Props & { basis: 'mass' | 'mole'; chosen?: string }) {
  const streams = inOrder(plant, result);
  return <>
    <Table first title="Streams" head={[['Stream'], ['From'], ['To'], ['Mass flow', units.unit('massFlow')], ['Molar flow', units.unit('molarFlow')], ['Temperature', units.unit('temperature')], ['Pressure', units.unit('pressure')], ['Phase'], ['Vapour fraction']]}>{streams.map((s) => <tr key={s.id} {...picked(s.id === chosen)}><th scope="row">{streamName(plant, s)}</th><td data-text>{placeOf(plant, s.from)}</td><td data-text>{placeOf(plant, s.to)}</td><td><Value v={units.show('massFlow', s.massFlow)} /></td><td><Value v={units.show('molarFlow', s.molarFlow)} /></td><td><Value v={shown(units, 'temperature', s.temperature)} /></td><td><Value v={units.show('pressure', s.pressure)} /></td><td data-text>{s.phase ? PHASE[s.phase] : <Value v={null} />}</td><td><Value v={s.vapourFraction} /></td></tr>)}</Table>
    <Table title="Composition of the streams" note={basis === 'mass' ? 'Mass fractions.' : 'Mole fractions.'} head={[['Stream'], ...plant.substances.map((x): [ReactNode] => [<span key={x.id} className={styles.headName}><Swatch substances={plant.substances} id={x.id} />{x.name}</span>])]}>{streams.map((s) => <tr key={s.id}><th scope="row">{streamName(plant, s)}</th>{plant.substances.map((x) => { const share = s.substances.find((y) => y.substance === x.id); return <td key={x.id}><Value v={(basis === 'mass' ? share?.massFraction : share?.moleFraction) ?? null} /></td>; })}</tr>)}</Table>
  </>;
}
export function EquipmentTable({ plant, result, calculated, units, onShow, chosen }: Props & { calculated: Calculated; chosen?: string; onShow: (block: string) => void }) {
  const limits = result.limits.filter((l) => l.texts.length);
  return <>
    <Table first title="Equipment" note="Heat received is negative when the equipment gives heat away." head={[['Equipment'], ['Calculated as'], ['Heat received', units.unit('heat')], ['Temperature', units.unit('temperature')], ['Liquid volume', units.unit('volume')]]}>{result.equipment.map((e) => { const b = findBlock(plant, e.block); return <tr key={e.block} {...picked(e.block === chosen)}><th scope="row">{b ? <button type="button" className={styles.link} onClick={() => onShow(e.block)}>{b.name}</button> : e.block}</th><td data-text>{calculatedAs(calculated, e)}</td><td><Value v={units.show('heat', e.heat)} /></td><td><Value v={shown(units, 'temperature', e.temperature)} /></td><td><Value v={shown(units, 'volume', e.liquidVolume)} /></td></tr>; })}</Table>
    {result.equipment.map((e) => e.column && <ColumnTable key={e.block} plant={plant} units={units} name={findBlock(plant, e.block)?.name ?? e.block} column={e.column} />)}
    {limits.length > 0 && <section className={styles.resultSection} aria-label="What these results assume"><h3>What these results assume</h3>{limits.map((l) => <details key={l.block} className={styles.assumes}><summary>{findBlock(plant, l.block)?.name ?? l.block}</summary><ul>{l.texts.map((t) => <li key={t}>{t}</li>)}</ul></details>)}</section>}
  </>;
}
/** Each stage of a column, from the top. The condenser and the reboiler give the two duties. */
function ColumnTable({ plant, units, name, column }: { plant: Plant; units: DisplayUnits; name: string; column: ColumnProfile }) {
  const own = plant.substances.filter((s) => column.stages[0].liquid.substances.some((x) => x.substance === s.id)), share = (row: ColumnProfile['stages'][number]['liquid'], id: string) => row.substances.find((x) => x.substance === id)?.moleFraction ?? null;
  return <Table title={`Stages of ${name}`} note={`From the top. The condenser gives away ${number(-units.show('heat', column.condenserHeat))} ${units.unit('heat')} and the reboiler, stage ${column.stages.length}, receives ${number(units.show('heat', column.reboilerHeat))} ${units.unit('heat')}. The heat of the column is the difference. Fractions in moles, of what leaves each stage.`}
    head={[['Stage'], ['Temperature', units.unit('temperature')], ...own.map((s): [ReactNode, string] => [s.name, 'in the liquid']), ...own.map((s): [ReactNode, string] => [s.name, 'in the vapour']), ['Liquid', units.unit('massFlow')], ['Vapour', units.unit('massFlow')]]}>
    {column.stages.map((row) => <tr key={row.stage}><th scope="row">{row.stage}{row.stage === column.feedStage ? ', feed' : ''}{row.stage === column.stages.length ? ', reboiler' : ''}</th><td><Value v={units.show('temperature', row.temperature)} /></td>{own.map((s) => <td key={s.id}><Value v={share(row.liquid, s.id)} /></td>)}{own.map((s) => <td key={s.id}><Value v={share(row.vapour, s.id)} /></td>)}<td><Value v={units.show('massFlow', row.liquid.massFlow)} /></td><td><Value v={units.show('massFlow', row.vapour.massFlow)} /></td></tr>)}</Table>;
}
export function BalanceTables({ plant, result, units }: Props) {
  const { mass, energy, substances } = result.balance, m = (v: number) => <Value v={units.show('massFlow', v)} />, h = (v: number) => <Value v={units.show('heat', v)} />;
  return <>
    <Table title="Balances of the whole plant" note="The energy of a stream depends on a reference, so only the differences have a meaning. The error compares the difference with the feed, or with the heat exchanged." head={[['Balance'], ['Enters'], ['Heat received'], ['Leaves'], ['Difference'], ['Relative error']]}>
      <tr><th scope="row">Mass, {units.unit('massFlow')}</th><td>{m(mass.entering)}</td><td /><td>{m(mass.leaving)}</td><td>{small(units.show('massFlow', mass.difference))}</td><td>{small(mass.relative)}</td></tr>
      <tr><th scope="row">Energy, {units.unit('heat')}</th><td>{h(energy.entering)}</td><td>{h(energy.heat)}</td><td>{h(energy.leaving)}</td><td>{small(units.show('heat', energy.difference))}</td><td>{small(energy.relative)}</td></tr></Table>
    <Table title="Balance of each substance" head={[['Substance'], ['Enters', units.unit('massFlow')], ['Leaves', units.unit('massFlow')], ['Formed', units.unit('massFlow')]]}>{substances.map((s) => <tr key={s.substance}><th scope="row"><Swatch substances={plant.substances} id={s.substance} />{plant.substances.find((x) => x.id === s.substance)?.name ?? s.substance}</th><td>{m(s.entering)}</td><td>{m(s.leaving)}</td><td>{Math.abs(s.formed) <= 1e-9 * mass.entering ? small(units.show('massFlow', s.formed)) : m(s.formed)}</td></tr>)}</Table>
  </>;
}
/** What leaves the plant, at a glance, with the notices of the calculation. */
export function Products({ plant, result, units }: Props) {
  const streams = inOrder(plant, result).filter((s) => s.to.material);
  return <section className={styles.resultSection} aria-label="What leaves the plant"><h3>What leaves the plant</h3><ul className={styles.products}>{streams.map((s) => <li key={s.id}>
    <h4>{placeOf(plant, s.to)}</h4><p className={styles.big}>{number(units.show('massFlow', s.massFlow))} <small>{units.unit('massFlow')}</small></p><MaterialBar plant={plant} values={result.materials.mass.find((c) => c.id === s.id) ?? null} />
    <p>{s.phase && s.temperature !== null ? `${PHASE[s.phase]}, ${number(units.show('temperature', s.temperature))} ${units.unit('temperature')}, ${number(units.show('pressure', s.pressure))} ${units.unit('pressure')}` : s.massFlow === 0 ? 'Nothing flows' : 'Its state is not known'}</p></li>)}
    <li><h4>Heat received</h4><p className={styles.big}>{number(units.show('heat', result.balance.energy.heat))} <small>{units.unit('heat')}</small></p><p>All the equipment together</p></li></ul></section>;
}
export function ResultNotices({ plant, result }: { plant: Plant; result: PlantResult }) {
  const subject = (n: PlantResult['notices'][number]) => (n.block ? findBlock(plant, n.block)?.name : n.stream ? `Stream ${plant.streams.find((s) => s.id === n.stream)?.name ?? n.stream}` : null), reasons = result.streams.filter((s) => s.reason && !result.notices.some((n) => n.stream === s.id));
  if (!result.notices.length && !reasons.length) return null;
  return <section className={styles.resultSection} aria-label="Notices"><h3>Notices</h3>{result.notices.map((n, i) => { const name = subject(n); return <System key={i} block state="todo">{name && !n.message.startsWith(name) ? `${name}: ` : ''}{n.message}</System>; })}{reasons.map((s) => <System key={s.id} block state="todo">Stream {streamName(plant, s)}: {s.reason}</System>)}</section>;
}
