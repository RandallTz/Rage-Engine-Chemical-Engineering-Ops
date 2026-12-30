import type { Plant } from './document/contract';
import { StageLine, SubstanceNames } from './matter';
import { left } from './Environments';
import type { says } from './Calculation';
import System from './System';
import type { Phase } from './PlantWorkspace';
import styles from './plants.module.css';

/** The cover of a plant: its name and its three sheets. */
export default function PlantCover({ plant, count, result, onOpen }: { result: ReturnType<typeof says>; plant: Plant; count: (phase: 'setup' | 'plant') => number; onOpen: (phase: Phase) => void }) {
  const stages = plant.blocks.filter((b) => b.level === 'stage').length, state = (p: 'setup' | 'plant') => <small>{left(count(p))}</small>;
  return (
    <div className={styles.cover}>
      <h1>{plant.name}</h1>
      <nav aria-label="Phases">
        <button type="button" onClick={() => onOpen('setup')}><strong>Setup</strong><div>{plant.substances.length ? <SubstanceNames plant={plant} most={7} /> : <p>Substances, properties, feed and product.</p>}</div>{state('setup')}</button>
        <button type="button" onClick={() => onOpen('plant')}><strong>Plant</strong><div>{stages ? <StageLine plant={plant} most={4} /> : <p>Its stages, their operations and their equipment.</p>}</div>{state('plant')}</button>
        <button type="button" onClick={() => onOpen('results')}><strong>Results</strong><div><p>Each substance at each step.</p></div><small><System state={result.state}>{result.text}</System></small></button>
      </nav>
    </div>
  );
}
