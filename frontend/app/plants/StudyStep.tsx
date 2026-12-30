'use client';
import { useState } from 'react';
import LineChart from '../../modules/line-chart';
import { number, type Calculation } from './Calculation';
import type { Plant } from './document/contract';
import { printed, type DisplayUnits } from './engine/displayUnits';
import { numericRevision } from './engine/revision';
import { LEAST, MOST, outputs, rangeProblem, readOutput, variables, withValue, type StudyPoint } from './engine/study';
import type { StudyControl } from './engine/useStudy';
import { SelectField } from './fields';
import System from './System';
import type { EditPlant } from './usePlantDocument';
import styles from './plants.module.css';

const byPlace = <T extends { place: string }>(rows: T[]) => [...new Set(rows.map((r) => r.place))];

/** One datum of the plant takes several values, and the Engine calculates the whole plant for each. */
export default function StudyStep({ plant, edit, engine, units, control }: { plant: Plant; edit: EditPlant; engine: Calculation; units: DisplayUnits; control: StudyControl }) {
  const { study, outdated, applies } = control, choices = variables(plant), [varied, setVaried] = useState<string | null>(study?.variable.id ?? null), [range, setRange] = useState({ from: '', to: '', count: '5' }), [error, setError] = useState<string | null>(null), [invalid, setInvalid] = useState(false), [output, setOutput] = useState<string | null>(null);
  const variable = choices.find((v) => v.id === varied) ?? choices[0], running = study?.status === 'running', first = study?.points.find((p) => p.result)?.result;
  if (!variable) return <p className={styles.quiet}>Give the plant its data first. Then one of them can take several values here.</p>;
  const start = () => {
    const count = Number(range.count), wrong = rangeProblem(range.from, range.to, count, variable.quantity), problem = wrong ?? (engine.check === 'ready' && !engine.ready ? 'The plant is not ready to calculate. Complete it first.' : null);
    setInvalid(!!wrong); setError(problem); if (!problem) control.start(variable, Number(range.from), Number(range.to), count);
  };
  const options = first ? outputs(plant, first) : [], reading = options.find((o) => o.id === output) ?? options.find((o) => o.measure === 'temperature' && o.id.startsWith('equipment:')) ?? options[0];
  const value = (p: StudyPoint) => { const v = p.result && reading ? readOutput(p.result, reading.id) : null; return v === null ? null : units.show(reading.measure, v); };
  const use = (p: StudyPoint) => { const next = withValue(plant, study!.variable.id, p.text); if (edit(() => next) === null && !outdated) engine.adopt(p.result!, numericRevision(next), p.finishedAt); };
  const xLabel = study && `${study.variable.place}, ${study.variable.label.toLowerCase()}${printed(study.variable.value.unit) && `, ${printed(study.variable.value.unit)}`}`, yLabel = reading && `${reading.label}${units.unit(reading.measure) && `, ${units.unit(reading.measure)}`}`;
  const ends: [number, number] | undefined = study ? [Number(study.texts[0]), Number(study.texts.at(-1))] : undefined;
  return <>
    <form className={styles.ask} aria-label="New study" onSubmit={(e) => { e.preventDefault(); start(); }}>
      <SelectField label="Change" value={variable.id} options={choices.map((v) => ({ value: v.id, label: `${v.place}: ${v.label.toLowerCase()}` }))} onChange={(id) => { setVaried(id); setRange({ ...range, from: '', to: '' }); setError(null); }} />
      {(['from', 'to'] as const).map((side) => <div key={side} className={styles.field}><label htmlFor={`study-${side}`}>{side === 'from' ? 'From' : 'To'}</label><div className={styles.quantity}><input id={`study-${side}`} inputMode="decimal" autoComplete="off" value={range[side]} aria-invalid={invalid && !!error} aria-describedby={error ? 'study-error' : undefined} onChange={(e) => { setRange({ ...range, [side]: e.target.value }); setError(null); }} /><span>{printed(variable.value.unit)}</span></div></div>)}
      <div className={styles.field}><label htmlFor="study-count">Points</label><input id="study-count" type="number" min={LEAST} max={MOST} value={range.count} onChange={(e) => { setRange({ ...range, count: e.target.value }); setError(null); }} /></div>
      <button type={running ? 'button' : 'submit'} className={styles.primary} data-quiet={running || undefined} onClick={running ? (e) => { e.preventDefault(); control.stop(); } : undefined}>{running ? 'Stop' : 'Calculate the study'}</button>
      <p className={styles.quiet}>Now it is {variable.value.text} {printed(variable.value.unit)}. Each point is a complete calculation of the plant, so it takes as long as one.</p>
    </form>
    {error && <p id="study-error" className={styles.fieldError} role="alert">{error}</p>}
    {study && <section className={styles.resultSection} aria-label="Result of the study"><h3>{study.variable.place}, {study.variable.label.toLowerCase()}</h3>
      <System role="status" block state={study.problem ? 'wrong' : running ? 'idle' : study.status === 'done' && study.points.every((p) => p.result) ? 'ok' : 'todo'}>{running ? `Calculating point ${study.points.length + 1} of ${study.texts.length}` : study.problem ?? (study.status === 'done' ? study.points.every((p) => p.result) ? `${study.texts.length} points calculated` : `${study.points.filter((p) => p.result).length} of ${study.texts.length} points have a result. The table says why the others do not` : `Stopped after ${study.points.length} of ${study.texts.length} points`)}</System>
      {outdated && <System block state="todo">{applies ? 'Outdated: other data of the plant changed after this study.' : 'Outdated: the plant no longer has this value in the unit of the study, so the study cannot put its values in the plant. Calculate it again.'}</System>}
      {reading && <><div className={styles.ask}><SelectField label="Show" value={reading.place} options={byPlace(options).map((p) => ({ value: p, label: p }))} onChange={(place) => setOutput((options.find((o) => o.place === place && o.label === reading.label) ?? options.find((o) => o.place === place))!.id)} />
        <SelectField label="Its" value={reading.id} options={options.filter((o) => o.place === reading.place).map((o) => ({ value: o.id, label: o.label }))} onChange={setOutput} /></div>
        <LineChart label={`${reading.place}, ${yLabel} against ${xLabel}`} height={300} x={{ label: xLabel!, range: ends }} y={{ label: yLabel! }} format={number} series={[{ id: reading.id, label: reading.place, marks: true, points: study.points.map((p) => { const v = value(p); return v === null ? null : [Number(p.text), v]; }) }]} /></>}
      {study.points.length > 0 && <div className={`${styles.materials} ${styles.materialsScroll}`} data-old={outdated}><table data-plain="true"><thead><tr><th scope="col">{study.variable.label}<small>{printed(study.variable.value.unit)}</small></th><th scope="col">{reading ? <>{reading.label}<small>{units.unit(reading.measure)}</small></> : 'Result'}</th><th scope="col"><span className={styles.hidden}>Use it</span></th></tr></thead>
        <tbody>{study.points.map((p) => { const v = value(p), now = choices.find((c) => c.id === study.variable.id)?.value; return <tr key={p.text}><th scope="row">{p.text}</th>{p.problem ? <td colSpan={2} className={styles.reason} data-text><System state="todo">{p.problem}</System></td> : <><td>{v === null ? <span className={styles.unknown}>unknown</span> : number(v)}</td><td>{!applies ? null : now && Number(now.text) === Number(p.text) ? <System state="ok">In the plant</System> : <button type="button" className={styles.link} aria-label={`Use ${p.text} ${printed(study.variable.value.unit)} in the plant`} onClick={() => use(p)}>Use it in the plant</button>}</td></>}</tr>; })}</tbody></table></div>}
    </section>}
  </>;
}
