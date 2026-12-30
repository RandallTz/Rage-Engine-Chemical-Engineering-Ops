import type { Plant } from './document/contract';
import { StageLine, SubstanceNames } from './matter';
import type { Progress } from './Environments';
import System from './System';
import type { Phase } from './PlantWorkspace';
import styles from './plants.module.css';

/** The cover of a plant: its name and its three sheets. */
export default function PlantCover({ plant, progress, onOpen }: { progress: Progress; plant: Plant; onOpen: (phase: Phase) => void }) {
  const stages = plant.blocks.filter((b) => b.level === 'stage').length, state = (p: keyof Progress) => <small><System state={progress[p].state}>{progress[p].text}</System></small>;
  return (
    <div className={styles.cover}>
      <h1>{plant.name}</h1>
      <nav aria-label="Phases">
        <button type="button" onClick={() => onOpen('setup')}><strong>Setup</strong><div>{plant.substances.length ? <SubstanceNames plant={plant} most={7} /> : <p>Substances, properties, feed and product.</p>}</div>{state('setup')}</button>
        <button type="button" onClick={() => onOpen('plant')}><strong>Plant</strong><div>{stages ? <StageLine plant={plant} most={4} /> : <p>Its stages, their operations and their equipment.</p>}</div>{state('plant')}</button>
        <button type="button" onClick={() => onOpen('results')}><strong>Results</strong><div><p>Each substance at each step.</p></div>{state('results')}</button>
      </nav>
    </div>
  );
}
