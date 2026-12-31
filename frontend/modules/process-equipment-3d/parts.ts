import { along, box, circle, cylinder, dome, heading, neck, place, plate, ring, scale, tube, type Mesh, type Opening, type Part, type V2, type V3 } from '../drawing-scene/geometry';

/** Where a pipe can be joined: the middle of the flange face and the direction out of the equipment. */
export type Nozzle = { id: string; name: string; position: V3; direction: V3; /** Outside diameter of its pipe, metres. */ diameter: number };

/** The quarter that a cutaway takes out: the one that faces the isometric view, with its faces in the isometric planes. */
export const QUARTER = { from: 0, to: 90 } as const;

/** A flange about the vertical axis with its face at height 0. Its bolt holes are marks: they have no stated dimension. */
export function flange(radius: number, bore: number, thickness: number, hub: number, bolts = 8): Mesh {
  const m = bore > 0 ? tube(radius, bore, -thickness, 0, { steps: 48 }) : cylinder(radius, -thickness, 0, { steps: 48 }), mid = (radius + hub) / 2, r = Math.min((radius - hub) * 0.26, (mid * Math.PI) / bolts / 2);
  for (let i = 0; i < bolts; i++) { const d = heading((360 * (i + 0.5)) / bolts); m.lines.push({ points: circle([d[0] * mid, 0, d[2] * mid], [0, 1, 0], r, 16), normals: [0, 1, 0], size: r * 2 }); }
  if (bore > 0) m.lines.push({ points: circle([0, 0, 0], [0, 1, 0], (hub + bore) / 2 + (hub - bore) * 0.6, 40), normals: [0, 1, 0], size: (radius - bore) * 0.6 });
  return m;
}
export const FLANGE = 1.75, FLANGE_THICK = 0.17;
/** A pipe stub with a flange, joined to the surface of `target` along the true curve between the two. */
export function nozzle(target: Mesh, id: string, name: string, face: V3, direction: V3, diameter: number, near = diameter * 0.05): { part: Part; nozzle: Nozzle } {
  const r = diameter / 2, bore = r * 0.84, thick = diameter * FLANGE_THICK;
  return { part: { id, name, tone: 'fitting', meshes: [{ ...neck(target, along(face, direction, -thick), direction, r, bore), near }, place(flange(r * FLANGE, bore, thick, r), face, direction)] }, nozzle: { id, name, position: face, direction, diameter } };
}

/** Outer and inner profile of a vertical vessel with two 2:1 elliptical heads. Heights are those of its two tangent lines. */
export function vessel(radius: number, wall: number, bottom: number, top: number): { outer: V2[]; inner: V2[]; depth: number } {
  const profile = (r: number, depth: number): V2[] => [...dome(r, depth, bottom, false).reverse(), ...dome(r, depth, top, true)];
  return { outer: profile(radius, radius / 2), inner: profile(radius - wall, radius / 2 - wall), depth: radius / 2 };
}
/** The seams between the shell and its heads, and those between the plates of a long shell. */
export function seams(radius: number, bottom: number, top: number, every = Infinity, opening?: Opening) {
  const n = Math.max(1, Math.round((top - bottom) / every)), at = Array.from({ length: n + 1 }, (_, i) => bottom + ((top - bottom) * i) / n);
  return at.map((y) => (opening && y > opening.bottom && y < opening.top ? ring(radius, y, undefined, opening.to, opening.from + 360) : ring(radius, y)));
}
/** Three round legs beside a vessel, from the floor, with their base plates. The two at the front stand beside the quarter of the cutaway. */
export function legs(radius: number, top: number, thickness: number, near: number): Mesh[] {
  return [-15, 105, 225].flatMap((a) => {
    const d = heading(a), c = scale(d, radius + thickness / 2), foot = thickness * 0.14;
    return [{ ...place(cylinder(thickness / 2, foot, top, { steps: 28 }), [c[0], 0, c[2]]), near }, box([c[0], foot / 2, c[2]], [thickness * 0.85, foot / 2, thickness * 0.85], d, [0, 1, 0])];
  });
}
/** Part of a disc: the whole one, or what is left beyond a straight cut at a distance from the middle. */
export function segment(radius: number, cut: number | null, steps = 72): V2[] {
  if (cut === null) return Array.from({ length: steps }, (_, i) => { const a = (i * 2 * Math.PI) / steps; return [radius * Math.cos(a), radius * Math.sin(a)]; });
  const edge = Math.acos(Math.max(-1, Math.min(1, cut / radius))), from = edge, to = 2 * Math.PI - edge;
  return Array.from({ length: steps + 1 }, (_, i) => { const a = from + ((to - from) * i) / steps; return [radius * Math.cos(a), radius * Math.sin(a)]; });
}
export const disc = (polygon: readonly V2[], y: number, thickness: number, u: V3 = [1, 0, 0], v: V3 = [0, 0, 1]) => plate(polygon, [0, y, 0], u, v, [0, thickness, 0]);
