import { EDGE } from './mesh';
import { drawnAs, prepare, toWorld, type SceneObject } from './scene';
import type { DrawingStyle } from './style';
import { dot, turned, type V2, type V3 } from './vector';
import { basis, project, type View } from './view';

/** Depth of the nearest surface at a pixel of a finer picture: metres towards the eye, or -Infinity where there is none. */
export type DepthMap = { width: number; height: number; /** Pixels of the map for each pixel of the view. */ ratio: number; at: (x: number, y: number) => number };

/** The visible lines of the scene as joined paths, one list for each width. */
export function visibleLines(objects: readonly SceneObject[], view: View, map: DepthMap): Record<1 | 2 | 3, V2[][]> {
  const b = basis(view), runs: Record<1 | 2 | 3, [V2, V2][]> = { 1: [], 2: [], 3: [] }, pixel = 4 / view.scale;
  for (const o of objects) {
    const { edges } = prepare(o.parts), spin = (i: number): V3 => turned([edges[i], edges[i + 1], edges[i + 2]], o.turn ?? 0);
    for (let i = 0; i < edges.length; i += EDGE) {
      const as = drawnAs(edges[i + 12], spin(i + 6), spin(i + 9), b.toward); if (!as || (edges[i + 13] > 0 && edges[i + 13] * view.scale < 5)) continue;
      const p = toWorld(o, [edges[i], edges[i + 1], edges[i + 2]]), q = toWorld(o, [edges[i + 3], edges[i + 4], edges[i + 5]]), a = project(view, b, p), c = project(view, b, q), da = dot(p, b.toward), dc = dot(q, b.toward);
      const l = Math.hypot(c[0] - a[0], c[1] - a[1]); if (l < 1e-3) continue;
      const near = Math.min(pixel, edges[i + 14]), steps = Math.max(1, Math.ceil(l * map.ratio)), n: V2 = [-(c[1] - a[1]) / l, (c[0] - a[0]) / l], at = (t: number): V2 => [a[0] + (c[0] - a[0]) * t, a[1] + (c[1] - a[1]) * t];
      const seen = (t: number) => { const [x, y] = at(t), d = da + (dc - da) * t + near; return (near < pixel ? [0, 0.375, -0.375] : [0, 0.75, -0.75]).some((k) => map.at(Math.floor((x + n[0] * k) * map.ratio), Math.floor((y + n[1] * k) * map.ratio)) <= d); };
      let start = -1;
      for (let k = 0; k <= steps; k++) { const yes = k < steps && seen((k + 0.5) / steps); if (yes && start < 0) start = k; if (!yes && start >= 0) { if ((k - start) / map.ratio > 1.2 || k - start === steps) runs[as].push([at(start / steps), at(k / steps)]); start = -1; } }
    }
  }
  return { 1: join(runs[1]), 2: join(runs[2]), 3: join(runs[3]) };
}
/** Joins pieces that touch into long lines, so that a circle is one path. */
export function join(pieces: readonly [V2, V2][]): V2[][] {
  const key = (p: V2) => `${Math.round(p[0] * 20)},${Math.round(p[1] * 20)}`, ends = new Map<string, number[]>(), used = new Uint8Array(pieces.length), out: V2[][] = [];
  pieces.forEach((s, i) => s.forEach((p) => { const k = key(p), list = ends.get(k); if (list) list.push(i); else ends.set(k, [i]); }));
  const next = (p: V2): V2 | null => { const k = key(p), i = ends.get(k)!.find((j) => !used[j]); if (i === undefined) return null; used[i] = 1; return key(pieces[i][0]) === k ? pieces[i][1] : pieces[i][0]; };
  pieces.forEach((s, i) => { if (used[i]) return; used[i] = 1; const line: V2[] = [...s]; let p: V2 | null; while ((p = next(line.at(-1)!))) line.push(p); while ((p = next(line[0]))) line.unshift(p); out.push(line); });
  return out;
}
export function sceneSvg(objects: readonly SceneObject[], view: View, map: DepthMap, style: DrawingStyle, title: string, overlay: string): string {
  const lines = visibleLines(objects, view, map), n = (v: number) => Number(v.toFixed(2)), w = { 1: style.lines.mark, 2: style.lines.edge, 3: style.lines.outline };
  const paths = ([1, 2, 3] as const).map((k) => `<path stroke-width="${w[k]}" d="${lines[k].map((l) => `M${l.map((p) => `${n(p[0])} ${n(p[1])}`).join('L')}`).join('')}"/>`).join('\n');
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${view.width}" height="${view.height}" viewBox="0 0 ${view.width} ${view.height}">\n<title>${title.replace(/[&<>]/g, (c) => `&#${c.charCodeAt(0)};`)}</title>\n<rect width="100%" height="100%" fill="${style.background}"/>\n<g fill="none" stroke="${style.lines.color}" stroke-linecap="round" stroke-linejoin="round">\n${paths}\n</g>\n${overlay}\n</svg>\n`;
}
