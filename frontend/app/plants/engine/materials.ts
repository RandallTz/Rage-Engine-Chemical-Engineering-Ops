/** The table of materials: each place of a level with the values that Python supplies for it. Nothing is calculated here. */
import type { Plant } from '../document/contract';
import { materialSteps, type Step } from '../document/materials';
import type { MaterialValues, PlantCalculation, PlantResult } from './contract';

export type Basis = 'mass' | 'mole';
/** A place without values: `not_calculated` waits for a run, `checking` for the answer about the given data,
 *  `not_checked` when that answer did not come. */
export type MaterialColumn = Step & { values: MaterialValues | null; state: MaterialValues['state'] | 'not_calculated' | 'checking' | 'not_checked'; current: boolean };
export type MaterialSources = { calculation: PlantCalculation | null; calculationIsCurrent: boolean; calculationFailed?: boolean; result: PlantResult | null; resultIsCurrent: boolean };

/** `basis` is the wanted basis. A column that cannot be converted says its own in `values.basis`. `current` is false while the
 *  values belong to the plant before its last edit: show them as outdated or hide them. */
export function materialTable(plant: Plant, level: string | null, basis: Basis, from: MaterialSources): MaterialColumn[] {
  return materialSteps(plant, level).map((step) => {
    if (step.material !== null) {
      const values = from.calculation?.materials[basis].find((c) => c.id === step.material) ?? null;
      return { ...step, values, state: values?.state ?? (from.calculationFailed ? 'not_checked' : 'checking'), current: !!values && from.calculationIsCurrent };
    }
    const values = step.stream === null ? null : from.result?.materials[basis].find((c) => c.id === step.stream) ?? null;
    return { ...step, values, state: values?.state ?? 'not_calculated', current: !!values && from.resultIsCurrent };
  });
}
