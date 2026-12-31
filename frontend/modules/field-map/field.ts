/** Geometry and colour of a field on a rectangular mesh. Nothing here extrapolates or changes a value. */
export type Point = [number, number];
/** `edges` has one entry more than the cells of that direction, increasing. */
export type FieldAxis = { label: string; edges: readonly number[] };
/** `values[i][j]` is the value of the cell i along x and j along y. */
export type Values = readonly (readonly (number | null)[])[];
export type Contour = { level: number; segments: [Point, Point][] };
export type Scale = 'sequential' | 'diverging';

const SEQUENTIAL = ['#cce3fd', '#b6d5f8', '#9dc8f7', '#84b9f3', '#6aabf1', '#519ced', '#338ced', '#257de0', '#2370cd', '#1b64be', '#1757ac', '#0f4a96', '#0e3d7e'];
const DIVERGING = ['#0e3d7e', '#2370cd', '#84b9f3', '#efefef', '#f0a19c', '#cf3b36', '#7f1714'];
const channels = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const STOPS = { sequential: SEQUENTIAL.map(channels), diverging: DIVERGING.map(channels) };

export const isValue = (v: number | null | undefined): v is number => typeof v === 'number' && Number.isFinite(v);
export const centres = (edges: readonly number[]) => edges.slice(1).map((e, i) => (e + edges[i]) / 2);

/** Smallest and largest value that is a number, or null when there is none. */
export function range(values: Values): [number, number] | null {
  let low = Infinity, high = -Infinity;
  for (const row of values) for (const v of row) if (isValue(v)) { if (v < low) low = v; if (v > high) high = v; }
  return low <= high ? [low, high] : null;
}
/** The limits of the colours. A diverging scale is symmetric, so zero always has the neutral colour. */
export function limits([low, high]: [number, number], scale: Scale): [number, number] {
  if (scale === 'sequential') return [low, high];
  const most = Math.max(Math.abs(low), Math.abs(high));
  return [-most, most];
}
/** Red, green and blue of a value. One uniform value takes the middle of the scale. */
export function colour(value: number, [low, high]: [number, number], scale: Scale): [number, number, number] {
  const stops = STOPS[scale], part = high > low ? Math.min(1, Math.max(0, (value - low) / (high - low))) : 0.5;
  const at = part * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(at)), f = at - i;
  return [0, 1, 2].map((c) => Math.round(stops[i][c] + (stops[i + 1][c] - stops[i][c]) * f)) as [number, number, number];
}
/** Round values strictly between two limits, about `count` of them. A range below the precision of the values has none. */
export function levels(low: number, high: number, count: number): number[] {
  const span = high - low;
  if (!(count > 0) || !(span > 1e-9 * Math.max(Math.abs(low), Math.abs(high)))) return [];
  const raw = span / count, power = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw * 0.999)!;
  const found: number[] = [];
  for (let n = Math.floor(low / step) + 1; n * step < high; n++) if (n * step > low) found.push(Number((n * step).toPrecision(12)));
  return found;
}
/** Lines of equal value between the cell centres, by linear interpolation. A square with a missing value has no line. */
export function contours(x: readonly number[], y: readonly number[], values: Values, at: readonly number[]): Contour[] {
  return at.map((level) => {
    const segments: [Point, Point][] = [];
    for (let i = 0; i + 1 < x.length; i++) for (let j = 0; j + 1 < y.length; j++) {
      const corners = [values[i][j], values[i + 1][j], values[i + 1][j + 1], values[i][j + 1]];
      if (!corners.every(isValue)) continue;
      const v = corners as number[], place: Point[] = [[x[i], y[j]], [x[i + 1], y[j]], [x[i + 1], y[j + 1]], [x[i], y[j + 1]]];
      const cut: Point[] = [];
      for (let k = 0; k < 4; k++) {
        const m = (k + 1) % 4;
        if (v[k] >= level === v[m] >= level) continue;
        const f = (level - v[k]) / (v[m] - v[k]);
        cut.push([place[k][0] + f * (place[m][0] - place[k][0]), place[k][1] + f * (place[m][1] - place[k][1])]);
      }
      if (cut.length === 2) segments.push([cut[0], cut[1]]);
      // Four crossings: the mean of the corners says which opposite corners are connected.
      else if (cut.length === 4) (((v[0] + v[1] + v[2] + v[3]) / 4 >= level) === (v[0] >= level) ? [[0, 1], [2, 3]] : [[3, 0], [1, 2]]).forEach(([a, b]) => segments.push([cut[a], cut[b]]));
    }
    return { level, segments };
  });
}
/** The cell that holds a coordinate; null outside the mesh. */
export function cellAt(edges: readonly number[], value: number): number | null {
  if (!(value >= edges[0] && value <= edges[edges.length - 1])) return null;
  let low = 0, high = edges.length - 1;
  while (high - low > 1) { const mid = (low + high) >> 1; if (edges[mid] <= value) low = mid; else high = mid; }
  return low;
}
/** Drawing size with the true proportions of the body, until it would be too thin or too tall to read. */
export function plotSize(x: readonly number[], y: readonly number[], width: number, least: number, most: number) {
  const true_ = width * (y[y.length - 1] - y[0]) / (x[x.length - 1] - x[0]);
  if (true_ > most) { const narrow = width * most / true_; return narrow >= least ? { width: narrow, height: most, toScale: true } : { width: least, height: most, toScale: false }; }
  return true_ < least ? { width, height: least, toScale: false } : { width, height: true_, toScale: true };
}
/** One place for the text of each contour, away from the frame and from the texts already placed. */
export function labelPlaces(lines: readonly Contour[], at: (p: Point) => Point, [w, h]: [number, number], gap = 46): { level: number; place: Point }[] {
  const placed: { level: number; place: Point }[] = [];
  for (const { level, segments } of lines) {
    const step = Math.max(1, Math.floor(segments.length / 60));
    let best: Point | null = null, room = -1;
    for (let k = 0; k < segments.length; k += step) {
      const [a, b] = segments[k].map(at), p: Point = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      if (p[0] < 26 || p[0] > w - 26 || p[1] < 12 || p[1] > h - 12) continue;
      const near = Math.min(...placed.map((q) => Math.hypot(q.place[0] - p[0], 1.6 * (q.place[1] - p[1]))), Math.hypot(p[0] - w / 2, p[1] - h / 2) / -50 + 1e4);
      if (near > room) { room = near; best = p; }
    }
    if (best && room >= gap) placed.push({ level, place: best });
  }
  return placed;
}
