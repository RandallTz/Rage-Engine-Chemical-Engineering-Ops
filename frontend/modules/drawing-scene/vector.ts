/** Points and directions in space, in metres. The vertical axis is y. */
export type V3 = readonly [number, number, number];
export type V2 = readonly [number, number];

export const add = (a: V3, b: V3): V3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
export const sub = (a: V3, b: V3): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
export const scale = (a: V3, k: number): V3 => [a[0] * k, a[1] * k, a[2] * k];
export const along = (a: V3, d: V3, k: number): V3 => [a[0] + d[0] * k, a[1] + d[1] * k, a[2] + d[2] * k];
export const dot = (a: V3, b: V3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const cross = (a: V3, b: V3): V3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
export const length = (a: V3) => Math.hypot(a[0], a[1], a[2]);
export const unit = (a: V3): V3 => { const l = length(a); return l > 0 ? scale(a, 1 / l) : [0, 0, 0]; };
/** Two directions that complete a right-handed frame with d: across × d = side. */
export const frame = (d: V3): { across: V3; side: V3 } => {
  const across = unit(cross(Math.abs(d[1]) > 0.9 ? [0, 0, 1] : [0, 1, 0], d));
  return { across, side: cross(d, across) };
};
/** Horizontal direction at an angle in degrees, from +x (0) towards +z (90). */
export const heading = (degrees: number): V3 => { const a = (degrees * Math.PI) / 180; return [Math.cos(a), 0, Math.sin(a)]; };
/** Turns a point about the vertical axis with the same sense as `heading`. */
export const turned = (p: V3, degrees: number): V3 => {
  if (!degrees) return p;
  const a = (degrees * Math.PI) / 180, c = Math.cos(a), s = Math.sin(a);
  return [p[0] * c - p[2] * s, p[1], p[0] * s + p[2] * c];
};
