import { SubstanceNames } from './matter';
import type { Plant } from './document/contract';
import type { says } from './Calculation';
import System from './System';
import type { Phase } from './PlantWorkspace';
import styles from './plants.module.css';

export const ENVIRONMENTS = [{ id: 'setup', label: 'Setup' }, { id: 'plant', label: 'Plant' }, { id: 'results', label: 'Results' }] as const;
/** The state of each environment in one phrase. */
export type Progress = Record<'setup' | 'plant' | 'results', ReturnType<typeof says>>;

/** The three environments in their order. The current one takes the room; the others wait at its sides. */
export default function Environments({ plant, current, progress, onOpen }: { progress: Progress; plant: Plant; current: Exclude<Phase, 'cover'>; onOpen: (phase: Phase) => void }) {
  return (
    <nav className={styles.environments} aria-label="Phases" data-current={current}>{ENVIRONMENTS.map((e, i) => (
      <button key={e.id} type="button" aria-current={current === e.id ? 'step' : undefined} onClick={() => onOpen(e.id)}>
        <b>{i + 1}</b><strong>{e.label}</strong>
        <span>{(e.id !== 'setup' || current !== 'plant' || progress.setup.state !== 'ok') && <System state={progress[e.id].state}>{progress[e.id].text}</System>}{e.id === 'setup' && current === 'plant' && <SubstanceNames plant={plant} most={8} />}</span>
      </button>))}</nav>
  );
}
