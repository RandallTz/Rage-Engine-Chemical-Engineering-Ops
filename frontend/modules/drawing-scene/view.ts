import { along, dot, sub, type V2, type V3 } from './vector';

/** A parallel view. Azimuth is the horizontal angle of the eye from +x towards +z; scale is in pixels per metre. */
export type View = { target: V3; azimuth: number; elevation: number; scale: number; width: number; height: number };
export type Basis = { right: V3; up: V3; /** From the object to the eye. */ toward: V3 };
export type StandardView = 'isometric' | 'front' | 'top' | 'side';
/** The true isometric angle: the three axes are shortened alike. */
export const ISOMETRIC = (Math.asin(1 / Math.sqrt(3)) * 180) / Math.PI;
export const STANDARD_VIEWS: Record<StandardView, { azimuth: number; elevation: number }> = { isometric: { azimuth: 45, elevation: ISOMETRIC }, front: { azimuth: 90, elevation: 0 }, top: { azimuth: 90, elevation: 90 }, side: { azimuth: 0, elevation: 0 } };

export function basis({ azimuth, elevation }: Pick<View, 'azimuth' | 'elevation'>): Basis {
  const a = (azimuth * Math.PI) / 180, e = (elevation * Math.PI) / 180, ca = Math.cos(a), sa = Math.sin(a), ce = Math.cos(e), se = Math.sin(e);
  return { right: [sa, 0, -ca], up: [-se * ca, ce, -se * sa], toward: [ce * ca, se, ce * sa] };
}
/** Pixels from the upper left corner. */
export function project(view: View, b: Basis, p: V3): V2 {
  const d = sub(p, view.target);
  return [view.width / 2 + dot(d, b.right) * view.scale, view.height / 2 - dot(d, b.up) * view.scale];
}
/** Moves the paper by pixels. */
export function pan(view: View, dx: number, dy: number): View {
  const b = basis(view);
  return { ...view, target: along(along(view.target, b.right, -dx / view.scale), b.up, dy / view.scale) };
}
/** Changes the scale and keeps the point under the pointer in place. */
export function zoom(view: View, factor: number, at: V2 = [view.width / 2, view.height / 2]): View {
  const scale = Math.min(20000, Math.max(0.5, view.scale * factor)), k = 1 / view.scale - 1 / scale, b = basis(view);
  return { ...view, scale, target: along(along(view.target, b.right, (at[0] - view.width / 2) * k), b.up, -(at[1] - view.height / 2) * k) };
}
export const orbit = (view: View, dAzimuth: number, dElevation: number): View => ({ ...view, azimuth: (view.azimuth + dAzimuth + 360) % 360, elevation: Math.max(-90, Math.min(90, view.elevation + dElevation)) });
/** The view that shows every point, with free pixels at each side for the dimensions. */
export function fit(view: View, points: Iterable<V3>, margin: { left: number; right: number; top: number; bottom: number }): View {
  const b = basis(view); let l = Infinity, r = -Infinity, d = Infinity, u = -Infinity;
  for (const p of points) { const x = dot(p, b.right), y = dot(p, b.up); if (x < l) l = x; if (x > r) r = x; if (y < d) d = y; if (y > u) u = y; }
  if (!(r >= l)) return view;
  const w = Math.max(view.width * 0.3, view.width - margin.left - margin.right), h = Math.max(view.height * 0.3, view.height - margin.top - margin.bottom), scale = Math.min(w / Math.max(r - l, 1e-6), h / Math.max(u - d, 1e-6));
  const x = (l + r) / 2 + (margin.right - margin.left) / 2 / scale, y = (d + u) / 2 + (margin.top - margin.bottom) / 2 / scale, depth = dot(view.target, b.toward);
  return { ...view, scale, target: [0, 1, 2].map((i) => b.right[i] * x + b.up[i] * y + b.toward[i] * depth) as unknown as V3 };
}
