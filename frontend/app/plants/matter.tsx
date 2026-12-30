/** The matter of a plant. It is the only thing with colour in these screens: one colour for each substance, the same everywhere. */
import { Fragment } from 'react';
import type { Plant, RawMaterial, Substance } from './document/contract';
import { at } from './document/contract';
import { compositionProblem } from './document/checks';
import { blocksInOrder } from './document/flow';
import type { MaterialValues } from './engine/usePlantEngine';
import { ProcessSymbol, type ProcessSymbolName } from '../../modules/process-symbols';
import styles from './plants.module.css';

const TONES = 8;
/** The colour belongs to the substance while it is in the plant: removing another one does not change it. After eight, the
 *  colours repeat with a pattern; after sixteen there is no colour, so two substances never look the same with a colour. */
export function toneOf(substances: readonly Substance[], id: string) {
  const number = Number(/(\d+)$/.exec(id)?.[1] ?? 0), index = number > 0 ? number - 1 : Math.max(0, substances.findIndex((s) => s.id === id));
  return index < 2 * TONES ? { 'data-tone': index % TONES, 'data-ring': index >= TONES } : { 'data-tone': 'none', 'data-ring': false };
}
export const uncoloured = (substances: readonly Substance[]) => substances.some((s) => toneOf(substances, s.id)['data-tone'] === 'none');
export const Swatch = ({ substances, id }: { substances: readonly Substance[]; id: string }) => <i className={styles.swatch} {...toneOf(substances, id)} aria-hidden="true" />;
type Problem = NonNullable<ReturnType<typeof compositionProblem>>;
const percent = (x: number) => x.toLocaleString('en', { style: 'percent', maximumSignificantDigits: 4 });
/** Shares side by side. Without shares it is an empty outline: nothing is known yet. With a `problem` it never looks like a
 *  whole: shares below one leave the rest open, and a red or dashed frame says that they are not a composition. */
export function CompositionBar({ substances, shares, problem = null }: { substances: readonly Substance[]; shares: readonly Pick<MaterialValues['shares'][number], 'substance' | 'fraction'>[] | null; problem?: Pick<Problem, 'severity' | 'short'> | null }) {
  const known = (shares ?? []).filter((s) => s.fraction !== null && s.fraction > 0), name = (id: string) => substances.find((s) => s.id === id)?.name ?? id;
  const spoken = [...known.map((s) => `${name(s.substance)} ${percent(s.fraction!)}`), ...(problem && known.length ? [problem.short] : [])].join(', ');
  return <span className={styles.composition} data-empty={!known.length} data-problem={problem?.severity} role="img" aria-label={known.length ? spoken : problem?.severity === 'unchecked' ? problem.short : 'Composition not known yet'}>
    {known.map((s) => <i key={s.substance} {...toneOf(substances, s.substance)} style={{ flexGrow: s.fraction! }} title={`${name(s.substance)}, ${percent(s.fraction!)}`} />)}</span>;
}
/** The composition of a raw material or stream, with the values of the Engine. Null: it has not answered or not calculated. */
export function MaterialBar({ plant, values }: { plant: Plant; values: MaterialValues | null }) {
  const whole = !values || values.fraction === null || Math.abs(values.fraction - 1) <= 1e-6;
  return <CompositionBar substances={plant.substances} shares={values?.shares ?? null} problem={whole ? null : { severity: values.state === 'contradictory' ? 'wrong' : 'unchecked', short: values.problems[0] ?? 'Not a whole composition' }} />;
}
/** What the person wrote, in words, for a drawing that must be read without its colours. */
export function compositionText(plant: Plant, material: RawMaterial): string {
  return plant.substances.flatMap((s) => { const q = at(material.composition.fractions, s.id); return q && Number(q.text) !== 0 ? [`${s.name} ${q.text}${q.unit === '1' ? '' : q.unit === 'percent' ? ' %' : ` ${q.unit}`}`] : []; }).join(', ');
}
export function SubstanceNames({ plant, most = 6 }: { plant: Plant; most?: number }) {
  return <span className={styles.names}>{plant.substances.slice(0, most).map((s) => <span key={s.id}><Swatch substances={plant.substances} id={s.id} />{s.name}</span>)}{plant.substances.length > most && <span>and {plant.substances.length - most} more</span>}</span>;
}
/** The stages as a line of symbols. */
export function StageLine({ plant, most = 5 }: { plant: Plant; most?: number }) {
  const stages = blocksInOrder(plant, null);
  return <span className={styles.stageLine} role="img" aria-label={stages.length ? `Stages: ${stages.map((b) => b.name).join(', ')}` : 'No stages yet'}>
    {stages.slice(0, most).map((b, i) => <Fragment key={b.id}>{i > 0 && <i />}<ProcessSymbol name={b.kind as ProcessSymbolName} fit={44} /></Fragment>)}{stages.length > most && <b>+{stages.length - most}</b>}</span>;
}
