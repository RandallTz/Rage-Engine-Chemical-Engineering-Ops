import { build, examples, EQUIPMENT, type Values } from '../../modules/process-equipment-3d';
import type { SceneObject } from '../../modules/drawing-scene';

/** Places on the floor, in metres to the right and towards the viewer of the isometric view. */
const PLACES: Record<string, [number, number]> = { 'distillation-column': [-3.7, 0.4], 'stirred-tank': [-1.2, 0.6], 'flash-drum': [0.9, -0.6], 'shell-and-tube-exchanger': [1.7, 2.1], pipe: [3, -2.6] };
/** Every kind of equipment together, repeated in rows when there is more than one copy. */
export function yard(values: Record<string, Values>, cutaway: boolean, copies = 1): SceneObject[] {
  const kinds = EQUIPMENT.map((kind) => ({ kind, piece: build(kind, values[kind.id] ?? examples(kind), { cutaway }) }));
  return Array.from({ length: copies }, (_, row) => kinds.map(({ kind, piece }): SceneObject => {
    const [right, near] = PLACES[kind.id], n = near - row * 7, c = Math.SQRT1_2;
    return { id: row ? `${kind.id}-${row + 1}` : kind.id, name: row ? `${kind.name} ${row + 1}` : kind.name, position: [(right + n) * c, 0, (n - right) * c], ...piece };
  })).flat();
}
