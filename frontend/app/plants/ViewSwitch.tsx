'use client';
import { WHOLE } from './document/whole';
import styles from './plants.module.css';

/** The two ways of seeing the same plant. Any of them can be the first one to be drawn. */
export default function ViewSwitch({ level, onStages, onEquipment }: { level: string | null; onStages: () => void; onEquipment: () => void }) {
  const whole = level === WHOLE;
  return <div className={styles.views} role="group" aria-label="See the plant as"><button type="button" aria-pressed={!whole} onClick={onStages}>Stages</button><button type="button" aria-pressed={whole} onClick={onEquipment}>Equipment</button></div>;
}
