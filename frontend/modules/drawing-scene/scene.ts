import { drawn, EDGE, MARK, SMOOTH, type Mesh } from './mesh';
import { add, dot, turned, type V3 } from './vector';
import type { CenterLine, Dimension } from './dimensions';

export type Part = { id: string; name: string; /** Chooses the colour in the styles that use colours. */ tone?: string; meshes: readonly Mesh[] };
export type SceneObject = { id: string; name: string; position?: V3; /** Degrees about the vertical axis. */ turn?: number; parts: readonly Part[]; dimensions?: readonly Dimension[]; centers?: readonly CenterLine[] };
/** A whole object, or one of its parts. */
export type Selection = { object: string; part?: string } | null;

/** An object ready to draw, in its own coordinates. */
export type Prepared = { corners: Float32Array; normals: Float32Array; /** Part number and 1 on a cut face, for each corner. */ tags: Float32Array; edges: Float32Array; edgeParts: Float32Array };
const kept = new WeakMap<readonly Part[], Prepared>();
export function prepare(parts: readonly Part[]): Prepared {
  const old = kept.get(parts); if (old) return old;
  const all = parts.flatMap((p, i) => p.meshes.map((m) => ({ i, d: drawn(m) }))), sum = (f: (d: (typeof all)[number]['d']) => number) => all.reduce((s, a) => s + f(a.d), 0), corners = sum((d) => d.corners.length), edges = sum((d) => d.edges.length);
  const out: Prepared = { corners: new Float32Array(corners), normals: new Float32Array(corners), tags: new Float32Array((corners / 3) * 2), edges: new Float32Array(edges), edgeParts: new Float32Array(edges / EDGE) };
  let c = 0, e = 0;
  for (const { i, d } of all) {
    out.corners.set(d.corners, c); out.normals.set(d.normals, c); d.section.forEach((s, k) => { out.tags[(c / 3 + k) * 2] = i; out.tags[(c / 3 + k) * 2 + 1] = s; });
    out.edges.set(d.edges, e); out.edgeParts.fill(i, e / EDGE, (e + d.edges.length) / EDGE); c += d.corners.length; e += d.edges.length;
  }
  kept.set(parts, out); return out;
}
export const toWorld = (o: SceneObject, p: V3): V3 => add(turned(p, o.turn ?? 0), o.position ?? [0, 0, 0]);
export function* points(objects: readonly SceneObject[]): Generator<V3> {
  for (const o of objects) { const { corners } = prepare(o.parts); for (let i = 0; i < corners.length; i += 3) yield toWorld(o, [corners[i], corners[i + 1], corners[i + 2]]); }
}
export function dimensionsOf(o: SceneObject): Dimension[] {
  const spin = (d: V3) => turned(d, o.turn ?? 0), move = (p: V3) => toWorld(o, p);
  return (o.dimensions ?? []).map((o): Dimension => (o.seenFrom ? { ...o, seenFrom: spin(o.seenFrom) } : o)).map((d) => ('places' in d ? { ...d, places: d.places.map((p) => ({ ...p, from: move(p.from), to: move(p.to), away: spin(p.away) })) } : { ...d, center: move(d.center), normal: spin(d.normal), towards: d.towards.map(spin) }));
}
export const centersOf = (o: SceneObject): CenterLine[] => (o.centers ?? []).map((c) => ({ from: toWorld(o, c.from), to: toWorld(o, c.to) }));

/** Whether a line is drawn from this side: 0 no, 1 mark, 2 edge, 3 outline. The graphics card applies the same rule (render.ts). */
export function drawnAs(kind: number, normal1: V3, normal2: V3, toward: V3): 0 | 1 | 2 | 3 {
  const a = dot(normal1, toward), b = dot(normal2, toward), front = a > 1e-4, other = b > 1e-4;
  if (kind === MARK) return front || dot(normal1, normal1) === 0 ? 1 : 0;
  if (front !== other) return 3;
  return kind === SMOOTH || !front ? 0 : 2;
}
