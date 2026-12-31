import type { Dimension, Placement, V3 } from '../drawing-scene/geometry';

const SIDES: V3[] = [[1, 0, 0], [0, 0, 1], [-1, 0, 0], [0, 0, -1]];
/** A height beside a round vessel. `first` chooses the side where it is written when several are equally good. */
export const height = (id: string, name: string, from: number, to: number, radius: number, side: 'right' | 'left', level = 0, clear = 0): Dimension => ({
  id, name, value: to - from, kind: 'linear', level,
  places: (side === 'right' ? [0, 3, 2, 1] : [1, 2, 3, 0]).filter((_, i) => i < 2).map((k): Placement => { const d = SIDES[k], p = (y: number): V3 => [d[0] * radius, y, d[2] * radius]; return { from: p(from), to: p(to), away: d, clear }; }),
});
/** The diameter of an upright cylinder, written on the floor in front of it. */
export const across = (id: string, name: string, diameter: number, y: number, clear: number, level = 0): Dimension => {
  const r = diameter / 2;
  return { id, name, value: diameter, kind: 'diameter', level, places: [SIDES[1], SIDES[0], SIDES[2], SIDES[3]].map((d): Placement => { const s: V3 = [Math.abs(d[2]), 0, Math.abs(d[0])], p = (k: number): V3 => [d[0] * r + s[0] * r * k, y, d[2] * r + s[2] * r * k]; return { from: p(-1), to: p(1), away: d, clear }; }).concat([1, -1].map((k): Placement => ({ from: [-r, y, 0], to: [r, y, 0], away: [0, -k, 0], clear: 0 }))) };
};
