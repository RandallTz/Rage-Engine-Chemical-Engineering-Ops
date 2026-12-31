/** Free places beside the lines for the cards of a diagram, for example a small table for each line. Drawing coordinates. */
export type Rect = { x: number; y: number; width: number; height: number };
export type Point = [number, number];
/** A card and the point of its line that it belongs to. */
export type CardWish = { id: string; at: Point; width: number; height: number };
const GAP = 10, STEP = 14, SIDE = 20, FAR = 34;

/** The corners of a line written with M, L, H, V and Q. */
export function corners(path: string): Point[] {
  const out: Point[] = []; let x = 0, y = 0;
  for (const [, letter, rest] of path.matchAll(/([MLHVQ])([^MLHVQ]*)/g)) {
    const n = (rest.match(/-?\d*\.?\d+(?:e-?\d+)?/gi) ?? []).map(Number);
    if (letter === 'H') x = n[0]; else if (letter === 'V') y = n[0]; else { x = n[n.length - 2]; y = n[n.length - 1]; }
    out.push([x, y]);
  }
  return out;
}
const meet = (a: Rect, b: Rect, gap: number) => a.x < b.x + b.width + gap && a.x + a.width + gap > b.x && a.y < b.y + b.height + gap && a.y + a.height + gap > b.y;
/** Whether a straight piece passes through a box. */
export function crosses([ax, ay]: Point, [bx, by]: Point, r: Rect): boolean {
  let from = 0, to = 1;
  for (const [start, way, low, high] of [[ax, bx - ax, r.x, r.x + r.width], [ay, by - ay, r.y, r.y + r.height]]) {
    if (way === 0) { if (start <= low || start >= high) return false; continue; }
    const p = (low - start) / way, q = (high - start) / way; from = Math.max(from, Math.min(p, q)); to = Math.min(to, Math.max(p, q));
  }
  return from < to;
}
/** The point of a box nearest to another point: the end of the thread between a card and its line. */
export const nearest = (r: Rect, [x, y]: Point): Point => [Math.min(r.x + r.width, Math.max(r.x, x)), Math.min(r.y + r.height, Math.max(r.y, y))];
/** The nearest place for each card that covers nothing solid and no other card, and if possible no line either. */
export function placeCards(wishes: readonly CardWish[], solid: readonly Rect[], lines: readonly (readonly Point[])[]): Map<string, Rect> {
  const placed = new Map<string, Rect>(), pieces = lines.flatMap((l) => l.slice(1).map((p, i) => [l[i], p] as const));
  for (const w of [...wishes].sort((a, b) => a.at[0] - b.at[0] || a.at[1] - b.at[1] || (a.id < b.id ? -1 : 1))) {
    const taken = [...placed.values()]; let best: Rect | null = null, least = Infinity;
    for (let i = -SIDE; i <= SIDE; i++) for (let j = 1; j <= FAR; j++) for (const up of [true, false]) {
      const r = { x: w.at[0] - w.width / 2 + i * STEP, y: up ? w.at[1] - j * STEP - w.height : w.at[1] + j * STEP, width: w.width, height: w.height };
      const end = nearest(r, w.at); let cost = Math.hypot(end[0] - w.at[0], end[1] - w.at[1]) + Math.abs(i) * STEP * 0.3 + (up ? 0 : 6);
      if (cost >= least || solid.some((s) => meet(r, s, GAP)) || taken.some((s) => meet(r, s, GAP))) continue;
      for (const [a, b] of pieces) if (crosses(a, b, r)) cost += 160;
      for (const s of [...solid, ...taken]) if (crosses(w.at, end, s) && !(w.at[0] > s.x && w.at[0] < s.x + s.width && w.at[1] > s.y && w.at[1] < s.y + s.height)) cost += 120;
      if (cost < least) { least = cost; best = r; }
    }
    placed.set(w.id, best ?? { x: w.at[0] - w.width / 2, y: Math.max(...[...solid, ...taken].map((s) => s.y + s.height), w.at[1]) + GAP + STEP, width: w.width, height: w.height });
  }
  return placed;
}
export function around(rects: readonly Rect[]): Rect {
  const x = Math.min(...rects.map((r) => r.x)), y = Math.min(...rects.map((r) => r.y));
  return { x, y, width: Math.max(...rects.map((r) => r.x + r.width)) - x, height: Math.max(...rects.map((r) => r.y + r.height)) - y };
}
