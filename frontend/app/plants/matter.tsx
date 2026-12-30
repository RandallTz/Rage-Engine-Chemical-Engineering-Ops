/** The matter of a plant. It is the only thing with colour in these screens: one colour for each substance, the same everywhere. */
import { Fragment } from 'react';
import type { Plant, RawMaterial, Substance } from './document/contract';
import { at } from './document/contract';
import { blocksInOrder } from './document/flow';
import { plainFraction, type Share } from './document/materials';
import { ProcessSymbol, type ProcessSymbolName } from '../../modules/process-symbols';
import styles from './plants.module.css';

const TONES = 8;
/** The colour belongs to the substance: removing another one does not change it. After eight, the colours repeat as rings. */
export function toneOf(substances: readonly Substance[], id: string) {
  const number = Number(/(\d+)$/.exec(id)?.[1] ?? 0), index = number > 0 ? number - 1 : Math.max(0, substances.findIndex((s) => s.id === id));
  return { 'data-tone': index % TONES, 'data-ring': index % (2 * TONES) >= TONES };
}
export const Swatch = ({ substances, id }: { substances: readonly Substance[]; id: string }) => <i className={styles.swatch} {...toneOf(substances, id)} aria-hidden="true" />;
const percent = (x: number) => `${Number((x * 100).toPrecision(4))} %`;
/** Shares side by side. Without shares it is an empty outline: nothing is known yet. */
export function CompositionBar({ substances, shares }: { substances: readonly Substance[]; shares: readonly Pick<Share, 'substance' | 'fraction'>[] | null }) {
  const known = (shares ?? []).filter((s) => s.fraction !== null && s.fraction > 0), name = (id: string) => substances.find((s) => s.id === id)?.name ?? id;
  return <span className={styles.composition} data-empty={!known.length} role="img" aria-label={known.length ? known.map((s) => `${name(s.substance)} ${percent(s.fraction!)}`).join(', ') : 'Composition not known yet'}>
    {known.map((s) => <i key={s.substance} {...toneOf(substances, s.substance)} style={{ flexGrow: s.fraction! }} title={`${name(s.substance)}, ${percent(s.fraction!)}`} />)}</span>;
}
export const sharesOf = (plant: Plant, m: RawMaterial) => plant.substances.map((s) => ({ substance: s.id, fraction: plainFraction(at(m.composition.fractions, s.id)) }));
export function SubstanceNames({ plant, most = 6 }: { plant: Plant; most?: number }) {
  return <span className={styles.names}>{plant.substances.slice(0, most).map((s) => <span key={s.id}><Swatch substances={plant.substances} id={s.id} />{s.name}</span>)}{plant.substances.length > most && <span>and {plant.substances.length - most} more</span>}</span>;
}
/** The stages as a line of symbols. */
export function StageLine({ plant, most = 5 }: { plant: Plant; most?: number }) {
  const stages = blocksInOrder(plant, null);
  return <span className={styles.stageLine} role="img" aria-label={stages.length ? `Stages: ${stages.map((b) => b.name).join(', ')}` : 'No stages yet'}>
    {stages.slice(0, most).map((b, i) => <Fragment key={b.id}>{i > 0 && <i />}<ProcessSymbol name={b.kind as ProcessSymbolName} fit={44} /></Fragment>)}{stages.length > most && <b>+{stages.length - most}</b>}</span>;
}
