import { exchanger, pipeRun } from './horizontal';
import { stirredTank } from './tank';
import { distillationColumn, flashDrum } from './towers';
import type { Equipment, EquipmentKind, Problem, Values } from './types';

export type { Nozzle } from './parts';
export type { Equipment, EquipmentKind, Field, Problem, Values } from './types';
export const EQUIPMENT: readonly EquipmentKind[] = [stirredTank, distillationColumn, exchanger, flashDrum, pipeRun];
export const kindOf = (id: string) => EQUIPMENT.find((k) => k.id === id);
export const examples = (kind: EquipmentKind): Values => Object.fromEntries(kind.fields.map((f) => [f.key, f.example]));

/** What is wrong with the dimensions, field by field. An empty list means that the piece can be drawn. */
export function check(kind: EquipmentKind, values: Values, text: (metres: number) => string = (m) => `${Number(m.toPrecision(4))} m`): Problem[] {
  const single = kind.fields.flatMap((f): Problem[] => {
    const v = values[f.key], show = (x: number) => (f.unit === 'm' ? text(x) : String(x));
    if (typeof v !== 'number' || !Number.isFinite(v)) return [{ key: f.key, message: 'Write a number.' }];
    if (f.unit === 'count' && !Number.isInteger(v)) return [{ key: f.key, message: 'Write a whole number.' }];
    if (v < f.min || v > f.max) return [{ key: f.key, message: `Write a value from ${show(f.min)} to ${show(f.max)}.` }];
    return [];
  });
  return single.length ? single : kind.check(values, text);
}
/** The piece with these dimensions, standing on the floor (y = 0). Throws when `check` finds a problem. */
export function build(kind: EquipmentKind, values: Values, options: { cutaway: boolean } = { cutaway: false }): Equipment {
  const problem = check(kind, values)[0]; if (problem) throw new Error(`${problem.key}: ${problem.message}`);
  return kind.build(values, { cutaway: options.cutaway && kind.cutaway });
}
