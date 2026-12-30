import type { Plant } from './document/contract';
import { StageLine, SubstanceNames } from './matter';
import type { Phase } from './PlantWorkspace';
import styles from './plants.module.css';

/** The cover of a plant: its name and its three sheets. */
export default function PlantCover({ plant, count, onOpen }: { plant: Plant; count: (phase: Phase) => number; onOpen: (phase: Phase) => void }) {
  const stages = plant.blocks.filter((b) => b.level === 'stage').length, left = (p: Phase) => (count(p) ? `${count(p)} to complete` : 'Complete');
  return (
    <div className={styles.cover}>
      <h1>{plant.name}</h1>
      <nav aria-label="Phases">
        <button type="button" onClick={() => onOpen('substances')}><strong>Substances</strong><div>{plant.substances.length ? <SubstanceNames plant={plant} most={7} /> : <p>What goes through the plant.</p>}</div><small>{left('substances')}</small></button>
        <button type="button" onClick={() => onOpen('plant')}><strong>Plant</strong><div>{stages ? <StageLine plant={plant} most={4} /> : <p>Its stages, their operations and their equipment.</p>}</div><small>{left('plant')}</small></button>
        <button type="button" onClick={() => onOpen('results')}><strong>Results</strong><div><p>Each substance at each step.</p></div><small>Not calculated yet</small></button>
      </nav>
    </div>
  );
}
