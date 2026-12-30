/** Arithmetic of the drawing: limits, ticks and positions. It never changes the data. */
export type Point = readonly [number, number];
/** Both numbers can be drawn. A point without this is not known, like null. */
export const drawable = (p: Point | null | undefined): p is Point => !!p && Number.isFinite(p[0]) && Number.isFinite(p[1]);
export type Series = {
  id: string; label: string;
  /** Joined in this order. Null, or a value that is not finite, leaves a gap: nothing is drawn across what is not known. */
  points: readonly (Point | null)[];
  line?: 'solid' | 'dashed' | 'dotted' | 'none'; marks?: boolean;
  /** A CSS colour. Without it the line has the ink of the chart. */
  color?: string;
};
export type Mark = { x: number; y: number; label: string };

const STEPS = [1, 2, 2.5, 5, 10];
/** Round ticks that cover the values. One value, or none, still gives a drawable range. */
export function ticks(low: number, high: number, about = 5): number[] {
  if (!Number.isFinite(low) || !Number.isFinite(high)) return [0, 1];
  if (high < low) [low, high] = [high, low];
  // A difference below the rounding of the values is not a variation to show.
  if (high - low <= 1e-9 * Math.max(Math.abs(low), Math.abs(high))) { const room = Math.abs(low) * 0.05 || 1; low -= room; high += room; }
  const raw = (high - low) / Math.max(1, about), power = 10 ** Math.floor(Math.log10(raw)), step = STEPS.find((s) => s * power >= raw * 0.999)! * power;
  const first = Math.floor(low / step + 1e-9), last = Math.ceil(high / step - 1e-9);
  return Array.from({ length: last - first + 1 }, (_, i) => Number(((first + i) * step).toPrecision(12)));
}
export const values = (series: readonly Series[], marks: readonly Mark[], axis: 0 | 1) => [...series.flatMap((s) => s.points.flatMap((p) => (drawable(p) ? [p[axis]] : []))), ...marks.flatMap((m) => (drawable([m.x, m.y]) ? [axis ? m.y : m.x] : []))];
export const extent = (list: readonly number[]): [number, number] => (list.length ? [list.reduce((a, b) => Math.min(a, b)), list.reduce((a, b) => Math.max(a, b))] : [NaN, NaN]);

/** One SVG path with a new start after each gap. */
export function path(points: Series['points'], at: (p: Point) => Point): string {
  let open = false;
  return points.map((p) => { if (!drawable(p)) { open = false; return ''; } const [x, y] = at(p), move = open ? 'L' : 'M'; open = true; return `${move}${x.toFixed(2)} ${y.toFixed(2)}`; }).join('');
}
export type Hit = { series: number; index: number };
/** The point drawn closest to a place of the drawing, or null when there is none. */
export function nearest(series: readonly Series[], at: (p: Point) => Point, [x, y]: Point): Hit | null {
  let best: Hit | null = null, least = Infinity;
  series.forEach((s, i) => s.points.forEach((p, index) => { if (!drawable(p)) return; const q = at(p), d = (q[0] - x) ** 2 + (q[1] - y) ** 2; if (d < least) { least = d; best = { series: i, index }; } }));
  return best;
}
/** The next point of the same series for the arrow keys; it passes over the gaps. */
export function step(series: readonly Series[], from: Hit | null, by: 1 | -1): Hit | null {
  const at = from ?? { series: series.findIndex((s) => s.points.some(drawable)), index: by > 0 ? -1 : Infinity }, points = series[at.series]?.points;
  if (!points) return null;
  for (let i = Math.min(at.index, points.length) + by; i >= 0 && i < points.length; i += by) if (drawable(points[i])) return { series: at.series, index: i };
  return from;
}
