import type { Plant } from './document/contract';
import type { Finding } from './document/checks';
import styles from './plants.module.css';

/** No result exists in this version, so no number is shown. */
export default function ResultsPhase({ plant, findings, onOpen }: { plant: Plant; findings: Finding[]; onOpen: (phase: 'substances' | 'plant') => void }) {
  const open = findings.filter((f) => f.severity !== 'unavailable').length, units = plant.blocks.filter((b) => b.level === 'equipment').length;
  return (
    <div className={styles.results}><div>
      <h2>Nothing has been calculated yet</h2>
      <p>This version draws and saves the plant. It does not calculate it, so there are no flows, temperatures or energy uses to show.</p>
      <dl>
        <div><dt>Data still missing or wrong</dt><dd>{open}</dd></div>
        <div><dt>Equipment in the plant</dt><dd>{units}</dd></div>
        <div><dt>Equipment the Engine can calculate here</dt><dd>0</dd></div>
      </dl>
      <p>The results of each stream and each unit will appear here when the Engine publishes its equipment templates and this screen can run them.</p>
      <p>{open > 0 && <button className={styles.primary} onClick={() => onOpen(findings.find((f) => f.severity !== 'unavailable')!.phase)}>Go to what is missing</button>}</p>
    </div></div>
  );
}
