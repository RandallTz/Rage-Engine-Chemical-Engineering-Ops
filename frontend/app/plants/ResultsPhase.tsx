import { useEffect, useRef, type ReactNode } from 'react';
import { CheckProblem, Failure, isCurrent, number, RunButton, RunState, type Calculation } from './Calculation';
import { isPending, type Finding } from './document/checks';
import type { Plant } from './document/contract';
import { findBlock } from './document/edit';
import type { PlantResult, ResultStream } from './engine/usePlantEngine';
import MaterialTable from './MaterialTable';
import { Swatch } from './matter';
import System from './System';
import styles from './plants.module.css';

const PHASE = { liquid: 'Liquid', vapour: 'Vapour', mixed: 'Liquid and vapour' } as const;
const show = (v: number | null) => (v === null ? <span className={styles.unknown}>unknown</span> : number(v)), small = (v: number) => (v === 0 ? '0' : v.toExponential(1));
const TEXT = new Set(['From', 'To', 'Phase', 'Calculated as']);
function Table({ title, note, head, children }: { title: string; note?: string; head: [string, string?][]; children: ReactNode }) {
  return <section className={styles.resultSection} aria-label={title}><h3>{title}</h3>{note && <p className={styles.quiet}>{note}</p>}<div className={`${styles.materials} ${styles.materialsScroll}`}><table data-plain="true"><thead><tr>{head.map(([name, unit]) => <th key={name} scope="col" data-text={TEXT.has(name) || undefined}>{name}{unit && <small>{unit}</small>}</th>)}</tr></thead><tbody>{children}</tbody></table></div></section>;
}
function Numbers({ plant, result, onShow }: { plant: Plant; result: PlantResult; onShow: (block: string) => void }) {
  const place = (e: ResultStream['from']) => (e.block ? findBlock(plant, e.block)?.name : plant.materials.find((m) => m.id === e.material)?.name) ?? 'outside', { mass, energy, substances } = result.balance;
  const equipment = (id: string) => { const b = findBlock(plant, id); return b ? <button type="button" className={styles.link} onClick={() => onShow(id)}>{b.name}</button> : id; }, stream = (s: ResultStream) => plant.streams.find((x) => x.id === s.id)?.name ?? s.name;
  const subject = (n: PlantResult['notices'][number]) => (n.block ? findBlock(plant, n.block)?.name : n.stream ? `Stream ${plant.streams.find((s) => s.id === n.stream)?.name ?? n.stream}` : null);
  const drawn = (s: ResultStream) => plant.streams.findIndex((x) => x.id === s.id), streams = [...result.streams].sort((a, b) => drawn(a) - drawn(b));
  const reasons = result.streams.filter((s) => s.reason && !result.notices.some((n) => n.stream === s.id)), limits = result.limits.filter((l) => l.texts.length);
  return <>
    {(result.notices.length > 0 || reasons.length > 0) && <section className={styles.resultSection} aria-label="Notices"><h3>Notices</h3>{result.notices.map((n, i) => { const name = subject(n); return <System key={i} block state="todo">{name && !n.message.startsWith(name) ? `${name}: ` : ''}{n.message}</System>; })}{reasons.map((s) => <System key={s.id} block state="todo">Stream {stream(s)}: {s.reason}</System>)}</section>}
    <Table title="Streams" head={[['Stream'], ['From'], ['To'], ['Mass flow', 'kg/s'], ['Molar flow', 'mol/s'], ['Temperature', 'K'], ['Pressure', 'Pa'], ['Phase'], ['Vapour fraction']]}>{streams.map((s) => <tr key={s.id}><th scope="row">{stream(s)}</th><td data-text>{place(s.from)}</td><td data-text>{place(s.to)}</td><td>{show(s.massFlow)}</td><td>{show(s.molarFlow)}</td><td>{show(s.temperature)}</td><td>{show(s.pressure)}</td><td data-text>{s.phase ? PHASE[s.phase] : show(null)}</td><td>{show(s.vapourFraction)}</td></tr>)}</Table>
    <Table title="Equipment" head={[['Equipment'], ['Calculated as'], ['Heat received', 'W'], ['Temperature', 'K'], ['Liquid volume', 'm³']]}>{result.equipment.map((e) => <tr key={e.block}><th scope="row">{equipment(e.block)}</th><td data-text>{e.calculatedAs}</td><td>{show(e.heat)}</td><td>{show(e.temperature)}</td><td>{show(e.liquidVolume)}</td></tr>)}</Table>
    <Table title="Balances of the whole plant" note="The energy of a stream depends on a reference, so only the differences have a meaning. The error compares the difference with the feed, or with the heat exchanged." head={[['Balance'], ['Enters'], ['Heat received'], ['Leaves'], ['Difference'], ['Relative error']]}>
      <tr><th scope="row">Mass, kg/s</th><td>{show(mass.entering)}</td><td /><td>{show(mass.leaving)}</td><td>{small(mass.difference)}</td><td>{small(mass.relative)}</td></tr>
      <tr><th scope="row">Energy, W</th><td>{show(energy.entering)}</td><td>{show(energy.heat)}</td><td>{show(energy.leaving)}</td><td>{small(energy.difference)}</td><td>{small(energy.relative)}</td></tr></Table>
    <Table title="Balance of each substance" head={[['Substance'], ['Enters', 'kg/s'], ['Leaves', 'kg/s'], ['Formed', 'kg/s']]}>{substances.map((s) => <tr key={s.substance}><th scope="row"><Swatch substances={plant.substances} id={s.substance} />{plant.substances.find((x) => x.id === s.substance)?.name ?? s.substance}</th><td>{show(s.entering)}</td><td>{show(s.leaving)}</td><td>{Math.abs(s.formed) <= 1e-9 * mass.entering ? small(s.formed) : show(s.formed)}</td></tr>)}</Table>
    {limits.length > 0 && <section className={styles.resultSection} aria-label="What these results assume"><h3>What these results assume</h3>{limits.map((l) => <details key={l.block} className={styles.assumes}><summary>{findBlock(plant, l.block)?.name ?? l.block}</summary><ul>{l.texts.map((t) => <li key={t}>{t}</li>)}</ul></details>)}</section>}
  </>;
}

/** What was calculated, or why there is nothing yet. A result of the plant before an edit is always marked. */
export default function ResultsPhase({ plant, findings, engine, onOpen, onShow }: { plant: Plant; findings: Finding[]; engine: Calculation; onOpen: (phase: 'setup' | 'plant') => void; onShow: (block: string) => void }) {
  const open = findings.filter(isPending).length, stops = findings.filter((f) => f.severity === 'unavailable'), running = engine.status === 'running', current = isCurrent(engine), unreachable = engine.check === 'offline' || engine.check === 'failed';
  // The button of the run leaves when it ends: the focus goes to the state, which is announced.
  const top = useRef<HTMLElement>(null), before = useRef(engine.status);
  useEffect(() => { if (before.current === 'running' && engine.status !== 'running' && document.activeElement === document.body) top.current?.focus({ preventScroll: true }); before.current = engine.status; }, [engine.status]);
  const title = running ? 'Calculating' : engine.failed ? 'The calculation failed' : current ? null : engine.result ? 'The plant changed after this calculation' : 'Nothing has been calculated yet';
  return (
    <div className={styles.page}>
      <section ref={top} tabIndex={-1} className={styles.verdict} data-done={!title} aria-label="State of the calculation">{title && <h2>{title}</h2>}<div>
        {running ? <p>It usually takes less than a minute. You can go to another part meanwhile.</p> : engine.failed ? <Failure engine={engine} plant={plant} onShow={onShow} /> : current ? null : engine.result ? <p>These values belong to the plant before the last edit.</p>
          : unreachable ? null : engine.ready ? <p>The plant is ready.</p> : open > 0 ? <p>The Engine needs the missing data before it can calculate.</p> : stops.length > 0 ? <p>The Engine cannot calculate this plant.</p> : null}
        {!running && !current && !engine.ready && stops.length > 0 && <ul className={styles.stops}>{stops.slice(0, 6).map((f) => <li key={f.id}><System block>{f.subject}: {f.message}</System></li>)}{stops.length > 6 && <li>And {stops.length - 6} more in Plant, To complete.</li>}</ul>}
        <CheckProblem engine={engine} /><RunState engine={engine} />
        <div className={styles.addRow} data-empty={current}><RunButton engine={engine} className={styles.primary} />{!running && !current && !engine.ready && open > 0 && <button type="button" className={styles.primary} onClick={() => onOpen(findings.some((f) => isPending(f) && f.phase !== 'plant') ? 'setup' : 'plant')}>Go to what is missing ({open})</button>}</div></div></section>
      <section className={styles.resultSection} aria-label="Materials">{engine.result && <h3>Materials</h3>}<MaterialTable plant={plant} level={null} engine={engine} /></section>
      {engine.result && <div data-old={!current} className={styles.numbers}>{!current && <System state="todo" block>Outdated: before the last edit</System>}<Numbers plant={plant} result={engine.result} onShow={onShow} /></div>}
    </div>
  );
}
