'use client';
import { useState } from 'react';
import { isPending, type Finding } from './document/checks';
import type { Plant } from './document/contract';
import { addMaterial, remove, updateMaterial } from './document/edit';
import { CheckProblem, MaterialNotes, progress, type Calculation } from './Calculation';
import { packageName } from './catalogText';
import { TextField } from './fields';
import MixtureStep from './MixtureStep';
import type { DisplayUnits } from './engine/displayUnits';
import { MaterialBar } from './matter';
import { nextMaterialPosition } from './plantDiagram';
import { RawMaterialProperties } from './PlantProperties';
import { PackageStep, SubstancesStep } from './SubstancesPhase';
import System, { type State } from './System';
import type { EngineCatalog } from './useEngine';
import type { EditPlant } from './usePlantDocument';
import styles from './plants.module.css';

type Step = 'substances' | 'package' | 'mixture' | 'materials';
export const Notices = ({ findings }: { findings: Finding[] }) => <>{findings.map((f) => <System key={f.id} block state={f.severity === 'wrong' ? 'wrong' : f.severity === 'missing' ? 'todo' : 'idle'}>{f.message}</System>)}</>;

/** What enters and what leaves, before there is any stage. The same elements appear in the drawing of the plant. */
function MaterialsStep({ plant, edit, calculation, findings }: { plant: Plant; calculation: Calculation; edit: EditPlant; findings: Finding[] }) {
  const add = (role: 'raw_material' | 'product') => edit((p) => addMaterial(p, role, nextMaterialPosition(p, role)).plant);
  return <div className={styles.inout}>{(['raw_material', 'product'] as const).map((role) => {
    const raw = role === 'raw_material', rows = plant.materials.filter((m) => m.role === role);
    return <section key={role} aria-label={raw ? 'What enters' : 'What leaves'}>
      <header><h3>{raw ? 'What enters' : 'What leaves'}</h3><button type="button" className={rows.length ? styles.button : styles.primary} onClick={() => add(role)}>{raw ? 'Add raw material' : 'Add product'}</button></header>
      {!rows.length && <System state="todo" block>{raw ? 'No raw material yet.' : 'No product yet.'}</System>}
      {rows.map((m) => <article key={m.id} aria-label={m.name}>
        <div><TextField label="Name" value={m.name} onCommit={(name) => edit((p) => updateMaterial(p, m.id, { name }))} />
          {m.role === 'raw_material' && plant.substances.length > 0 && <MaterialBar plant={plant} values={calculation.material(m.id, m.composition.basis)} />}
          <Notices findings={findings.filter((f) => f.select === m.id && f.phase === 'materials')} />
          <MaterialNotes engine={calculation} id={m.id} />
          <button type="button" className={styles.textButton} onClick={() => edit((p) => remove(p, [m.id]))}>Delete {m.name}</button></div>
        {m.role === 'raw_material' && <RawMaterialProperties plant={plant} edit={edit} m={m} />}
      </article>)}</section>;
  })}</div>;
}

/** The first environment: everything that a simulation needs before the plant is drawn. */
export default function SetupPhase({ plant, edit, engine, calculation, findings, units, onNext }: { plant: Plant; units: DisplayUnits; edit: EditPlant; engine: EngineCatalog; calculation: Calculation; findings: Finding[]; onNext: () => void }) {
  const [step, setStep] = useState<Step>('substances');
  const open = (of: (f: Finding) => boolean) => findings.filter((f) => isPending(f) && of(f)), chosen = plant.substances.length, pkg = plant.propertyPackage;
  const refused = open((f) => f.phase === 'substances' && f.severity === 'wrong'), fed = progress(findings.filter((f) => f.phase === 'materials'), calculation);
  const steps: { id: Step; title: string; about: string; state: State; says: string }[] = [
    { id: 'substances', title: 'Substances', about: 'Everything that goes through the plant. Each one has the same colour in every sheet.', state: chosen ? 'ok' : 'todo', says: chosen ? `${chosen} chosen` : 'Choose them' },
    { id: 'package', title: 'Properties', about: 'The method that calculates the properties of these substances.', state: !pkg ? 'todo' : refused.length ? 'wrong' : 'ok', says: !pkg ? 'Choose a method' : refused.length ? 'Does not fit' : packageName(pkg.id) },
    { id: 'mixture', title: 'Behaviour', about: 'How two of the substances boil together with this method.', state: 'idle', says: 'Optional' },
    { id: 'materials', title: 'Feed and product', about: 'What enters the plant, with its condition and composition, and what leaves it.', state: fed.state, says: fed.text }];
  const at = steps.findIndex((s) => s.id === step), next = steps[at + 1], pending = open((f) => f.phase !== 'plant').length, whole = progress(findings.filter((f) => f.phase !== 'plant'), calculation);
  return (
    <div className={styles.setup}>
      <nav className={styles.steps} aria-label="Setup steps">{steps.map((s) => <button key={s.id} type="button" aria-current={s.id === step ? 'true' : undefined} onClick={() => setStep(s.id)}><strong>{s.title}</strong><System state={s.state}>{s.says}</System></button>)}</nav>
      <section className={styles.step} aria-label={steps[at].title}>
        <header><h2>{steps[at].title}</h2><p>{steps[at].about}</p></header>
        {step === 'substances' && <SubstancesStep plant={plant} edit={edit} engine={engine} />}
        {step === 'package' && <PackageStep plant={plant} edit={edit} engine={engine} />}
        {step === 'mixture' && <MixtureStep key={`${pkg?.id}:${pkg?.version}`} plant={plant} units={units} />}
        {step === 'materials' && <div className={styles.page}><CheckProblem engine={calculation} /><MaterialsStep plant={plant} edit={edit} calculation={calculation} findings={findings} /></div>}
      </section>
      <footer className={styles.foot}><div>{pending ? <System state="todo">{pending} to complete in Setup. You can come back at any time.</System> : <System state={whole.state}>{whole.state === 'ok' ? 'Setup is complete' : whole.text}</System>}</div>
        <button type="button" className={styles.next} onClick={() => (next ? setStep(next.id) : onNext())}>{next ? `Next: ${next.title}` : 'Enter the plant'}</button></footer>
    </div>
  );
}
