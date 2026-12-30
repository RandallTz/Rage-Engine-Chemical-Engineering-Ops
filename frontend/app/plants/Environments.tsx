import { SubstanceNames } from './matter';
import type { Plant } from './document/contract';
import type { says } from './Calculation';
import System from './System';
import type { Phase } from './PlantWorkspace';
import styles from './plants.module.css';

export const ENVIRONMENTS = [{ id: 'setup', label: 'Setup' }, { id: 'plant', label: 'Plant' }, { id: 'results', label: 'Results' }] as const;
export const left = (n: number) => (n ? <System state="todo">{n} to complete</System> : <System state="ok">Complete</System>);

/** The three environments in their order. The current one takes the room; the others wait at its sides. */
export default function Environments({ plant, current, count, result, onOpen }: { result: ReturnType<typeof says>; plant: Plant; current: Exclude<Phase, 'cover'>; count: (phase: 'setup' | 'plant') => number; onOpen: (phase: Phase) => void }) {
  return (
    <nav className={styles.environments} aria-label="Phases" data-current={current}>{ENVIRONMENTS.map((e, i) => (
      <button key={e.id} type="button" aria-current={current === e.id ? 'step' : undefined} onClick={() => onOpen(e.id)}>
        <b>{i + 1}</b><strong>{e.label}</strong>
        <span>{e.id === 'results' ? <System state={result.state}>{result.text}</System> : e.id === 'setup' && current === 'plant' ? <>{count('setup') > 0 && left(count('setup'))}<SubstanceNames plant={plant} most={8} /></> : left(count(e.id))}</span>
      </button>))}</nav>
  );
}
