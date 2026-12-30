import { isPending, type Finding, type UnitReading } from './document/checks';
import type { Plant } from './document/contract';
import MaterialTable from './MaterialTable';
import styles from './plants.module.css';

/** No result exists in this version, so the only numbers shown are the ones that the person gave. */
export default function ResultsPhase({ plant, findings, units, onOpen }: { plant: Plant; findings: Finding[]; units: ReadonlyMap<string, UnitReading>; onOpen: (phase: 'substances' | 'plant') => void }) {
  const open = findings.filter(isPending).length;
  return (
    <div className={styles.page}>
      <header className={styles.sheetHead}><h2>Results</h2><p>Each substance from the raw material to the product.</p></header>
      <section className={styles.verdict}><strong>Nothing has been calculated yet</strong>
        <p>This version draws and saves the plant. The Engine has no published equipment that this screen can run, so there are no flows, temperatures or energy uses to show.</p>
        {open > 0 && <button className={styles.primary} onClick={() => onOpen(findings.find(isPending)!.phase)}>Go to what is missing ({open})</button>}</section>
      <MaterialTable plant={plant} level={null} units={units} />
    </div>
  );
}
