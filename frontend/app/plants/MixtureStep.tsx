'use client';
import { useEffect, useRef, useState } from 'react';
import LineChart from '../../modules/line-chart';
import { trazarDiagrama } from '../motor/servicioDiagramasEquilibrio';
import { number } from './Calculation';
import { NUMBER, type Plant, type PropertyPackage } from './document/contract';
import type { DisplayUnits } from './engine/displayUnits';
import { mixtureRequest, questionKey, readMixture, type Cut, type Mixture, type MixtureQuestion } from './engine/mixture';
import { Choice, SelectField } from './fields';
import { Swatch } from './matter';
import System from './System';
import styles from './plants.module.css';

/** Diagrams already drawn in this visit: coming back to the step does not ask for them again. */
const drawn = new Map<string, Mixture>();
const UNITS = { Txy: ['bar', 'kPa', 'Pa', 'atm'], Pxy: ['degC', 'K', 'degF'] } as const;

function Diagram({ mixture, cut, name, other, units }: { mixture: Mixture; cut: Cut; name: string; other: string; units: DisplayUnits }) {
  const measure = cut === 'Txy' ? 'temperature' : 'pressure', quantity = cut === 'Txy' ? 'Temperature' : 'Pressure', level = (v: number) => units.show(measure, v), axis = `${quantity}, ${units.unit(measure)}`;
  const share = `Mole fraction of ${name}`, { rows, twoLiquids: ll, azeotropes, three } = mixture, moved = (list: ([number, number] | null)[]) => list.map((p): [number, number] | null => p && [p[0], level(p[1])]);
  return <>
    {azeotropes.map((a) => <System key={a.x} block state="todo">Azeotrope at {number(level(a.level))} {units.unit(measure)} with {number(a.x)} of {name} in moles: distillation at this condition cannot pass it.</System>)}
    {three.map((t) => <System key={t.level} block state="todo">Two liquids and vapour together at {number(level(t.level))} {units.unit(measure)}.</System>)}
    {mixture.notes.map((n) => <System key={n} block>{n}</System>)}
    <div className={styles.charts}>
      <section aria-label={cut === 'Txy' ? 'Boiling and condensation' : 'Pressure of the vapour'}><h3>{cut === 'Txy' ? 'Boiling and condensation' : 'Pressure of the vapour'}</h3>
        <LineChart label={`${quantity} against ${share}`} height={400} x={{ label: share, range: [0, 1] }} y={{ label: axis }} format={number} marks={azeotropes.map((a) => ({ x: a.x, y: level(a.level), label: 'Azeotrope' }))}
          series={[{ id: 'liquid', label: 'Liquid', points: rows.map((r) => r && [r.x, level(r.level)]) }, { id: 'vapour', label: 'Vapour', line: 'dashed', points: rows.map((r) => r && [r.y, level(r.level)]) },
            ...(ll ? [{ id: 'a', label: `Two liquids, rich in ${other}`, line: 'dotted' as const, points: moved(ll.a) }, { id: 'b', label: `Two liquids, rich in ${name}`, line: 'dotted' as const, points: moved(ll.b) }] : [])]} /></section>
      <section aria-label="Vapour against liquid"><h3>Vapour against liquid</h3>
        <LineChart label={`${share} in the vapour against the liquid`} height={400} x={{ label: `${name} in the liquid`, range: [0, 1] }} y={{ label: `${name} in the vapour`, range: [0, 1] }} format={number} marks={azeotropes.map((a) => ({ x: a.x, y: a.x, label: 'Azeotrope' }))}
          series={[{ id: 'xy', label: 'In equilibrium', points: rows.map((r) => r && [r.x, r.y]) }, { id: 'same', label: 'Same composition', line: 'dotted', points: [[0, 0], [1, 1]] }]} /></section>
    </div>
    <details className={styles.assumes}><summary>Values of the diagram</summary><div className={`${styles.materials} ${styles.materialsScroll}`}><table data-plain="true"><thead><tr><th scope="col">{quantity}<small>{units.unit(measure)}</small></th><th scope="col">{name}, liquid<small>mole fraction</small></th><th scope="col">{name}, vapour<small>mole fraction</small></th></tr></thead>
      <tbody>{rows.filter((r) => r !== null).map((r, i) => <tr key={i}><th scope="row">{number(level(r.level))}</th><td>{number(r.x)}</td><td>{number(r.y)}</td></tr>)}</tbody></table></div></details>
  </>;
}

/** How two of the substances boil together, with the method of the plant. It changes nothing in the plant. */
export default function MixtureStep({ plant, units }: { plant: Plant; units: DisplayUnits }) {
  const known = plant.substances.filter((s) => s.cas !== null), feed = plant.materials.find((m) => m.role === 'raw_material' && m.pressure), given = feed?.role === 'raw_material' ? feed.pressure : null;
  const [axisId, setAxis] = useState<string | null>(null), [otherId, setOther] = useState<string | null>(null), [cut, setCut] = useState<Cut>('Txy');
  const [fixed, setFixed] = useState({ Txy: given && (UNITS.Txy as readonly string[]).includes(given.unit) ? given : { text: '', unit: 'bar' }, Pxy: { text: '', unit: 'degC' } });
  const [asked, setAsked] = useState<{ question: MixtureQuestion; status: 'loading' | 'failed'; message: string } | null>(null), [error, setError] = useState<string | null>(null), control = useRef<AbortController | null>(null);
  useEffect(() => () => control.current?.abort(), []);
  const axis = known.find((s) => s.id === axisId) ?? known[0], rest = known.filter((s) => s !== axis), other = rest.find((s) => s.id === otherId) ?? rest[0], pkg = plant.propertyPackage, condition = fixed[cut];
  if (!axis || !other) return <p className={styles.quiet}>Choose at least two substances with property data.</p>;
  if (!pkg) return <p className={styles.quiet}>Choose the property method first.</p>;
  const question = (model: PropertyPackage): MixtureQuestion => ({ model, axis: axis.cas!, other: other.cas!, cut, value: Number(condition.text), unit: condition.unit }), key = questionKey(question(pkg)), mixture = NUMBER.test(condition.text.trim()) ? drawn.get(key) : undefined, mine = asked && questionKey(asked.question) === key ? asked : null, loading = mine?.status === 'loading';
  const draw = async () => {
    if (!NUMBER.test(condition.text.trim()) || !Number.isFinite(Number(condition.text))) { setError(`Write the ${cut === 'Txy' ? 'pressure' : 'temperature'}, for example ${cut === 'Txy' ? '1.2' : '60'}.`); return; }
    setError(null); control.current?.abort();
    const own = control.current = new AbortController(), q = question(pkg);
    setAsked({ question: q, status: 'loading', message: '' });
    try { drawn.set(questionKey(q), readMixture(await trazarDiagrama(mixtureRequest(q), own.signal), q.cut)); if (!own.signal.aborted) setAsked(null); }
    catch (e) { if (!own.signal.aborted) setAsked({ question: q, status: 'failed', message: e instanceof TypeError ? 'The calculation service does not answer. Check that it is running and try again.' : e instanceof DOMException ? 'The Engine took too long to draw it.' : (e as Error).message }); }
  };
  const swap = (id: string) => { setAxis(id); if (id === other.id) setOther(axis.id); };
  return <div className={styles.page}>
    <form className={styles.ask} onSubmit={(e) => { e.preventDefault(); void draw(); }}>
      <SelectField label="Substance" value={axis.id} options={known.map((s) => ({ value: s.id, label: s.name }))} onChange={swap} />
      <SelectField label="With" value={other.id} options={rest.map((s) => ({ value: s.id, label: s.name }))} onChange={setOther} />
      <Choice label="At a fixed" value={cut} options={[{ value: 'Txy', label: 'Pressure' }, { value: 'Pxy', label: 'Temperature' }]} onChange={(v) => { setCut(v); setError(null); }} />
      <div className={styles.field}><label htmlFor="mixture-value">{cut === 'Txy' ? 'Pressure' : 'Temperature'}</label><div className={styles.quantity}><input id="mixture-value" inputMode="decimal" autoComplete="off" value={condition.text} aria-invalid={!!error} aria-describedby={error ? 'mixture-error' : undefined} onChange={(e) => { setFixed({ ...fixed, [cut]: { ...condition, text: e.target.value } }); setError(null); }} />
        <select aria-label="Unit" value={condition.unit} onChange={(e) => setFixed({ ...fixed, [cut]: { ...condition, unit: e.target.value } })}>{UNITS[cut].map((u) => <option key={u} value={u}>{u.replace('deg', '°')}</option>)}</select></div>{error && <p id="mixture-error" className={styles.fieldError}>{error}</p>}</div>
      <button className={styles.primary} disabled={loading}>{loading ? 'Drawing' : 'Draw'}</button>
    </form>
    {mine?.status === 'failed' && <div role="alert"><System block state="wrong">{mine.message}</System></div>}
    <p role="status" className={styles.hidden}>{loading ? 'Drawing the diagram' : mixture ? 'Diagram drawn' : ''}</p>
    {mixture ? <Diagram mixture={mixture} cut={cut} name={axis.name} other={other.name} units={units} /> : !loading && mine?.status !== 'failed' && <p className={styles.quiet}><Swatch substances={plant.substances} id={axis.id} /> {axis.name} with <Swatch substances={plant.substances} id={other.id} /> {other.name}: at what temperature it boils, what goes to the vapour, and whether there is an azeotrope or two liquids. This is only for looking: it changes nothing in the plant.</p>}
  </div>;
}
