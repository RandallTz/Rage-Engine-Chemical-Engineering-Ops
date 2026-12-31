import { along, cross, dot, length, scale as times, sub, unit, type V2, type V3 } from './vector';
import { basis, project, type View } from './view';
import type { DrawingStyle } from './style';

/** One place where a dimension can be written: between two points, moved away in a direction. The two make its plane. */
export type Placement = { from: V3; to: V3; away: V3; /** Metres from the points to the free space beside the piece. */ clear?: number };
export type Dimension = { id: string; name: string; /** Metres. */ value: number; /** Side from which the thing can be seen, when it is inside: from the others its dimension is left out. */ seenFrom?: V3 } & (
  | { kind: 'linear' | 'diameter' | 'centers'; places: readonly Placement[]; /** 0 is the nearest to the piece. */ level?: number }
  /** An arrow to a circle or an arc, with its text outside. */
  | { kind: 'leader-diameter' | 'radius'; center: V3; normal: V3; /** Directions in the plane of the circle, the best first. */ towards: readonly V3[]; reach?: number });
export type CenterLine = { from: V3; to: V3 };

export type Stroke = { type: 'line'; points: V2[]; color: string; width: number; dash?: number[]; id?: string };
export type Arrow = { type: 'arrow'; points: [V2, V2, V2]; color: string; id?: string };
/** Text on its plane: x and y are the directions of its writing and of its height, on the paper. */
export type Label = { type: 'text'; text: string; at: V2; x: V2; y: V2; size: number; width: number; color: string; halo: string; id: string };
export type Mark = Stroke | Arrow | Label;

const plus = (a: V2, d: V2, k: number): V2 => [a[0] + d[0] * k, a[1] + d[1] * k], size2 = (a: V2) => Math.hypot(a[0], a[1]), minus = (a: V2, b: V2): V2 => [a[0] - b[0], a[1] - b[1]];
/** Below this the plane is seen from its edge and nothing written on it can be read. */
const FACING = 0.22, SHORT = 0.2;
export const written = (d: Dimension, format: (metres: number) => string) => `${d.kind === 'diameter' || d.kind === 'leader-diameter' ? 'Ø' : d.kind === 'radius' ? 'R' : ''}${format(d.value)}${d.kind === 'centers' ? ' (C to C)' : ''}`;

const corners = (l: Label, pad = 1): V2[] => [[-0.5, -1], [0.5, -1], [0.5, 0.12], [-0.5, 0.12]].map(([a, b]) => plus(plus(l.at, l.x, a * (l.width + 2 * pad)), l.y, b * (l.size + pad)));
const collide = (a: V2[], b: V2[]) => ![...axes(a), ...axes(b)].some((n) => { const p = a.map((v) => v[0] * n[0] + v[1] * n[1]), q = b.map((v) => v[0] * n[0] + v[1] * n[1]); return Math.max(...p) <= Math.min(...q) || Math.max(...q) <= Math.min(...p); });
const axes = (p: V2[]): V2[] => p.map((a, i) => { const b = p[(i + 1) % p.length]; return [a[1] - b[1], b[0] - a[0]]; });
/** The writing never runs backwards, upside down or mirrored, and the height is never crushed against the line. */
function writing(line: V2, up: V2): { x: V2; y: V2 } {
  let x: V2 = [line[0] / size2(line), line[1] / size2(line)];
  if (x[0] < -0.02 || (Math.abs(x[0]) <= 0.02 && x[1] > 0)) x = [-x[0], -x[1]];
  const square: V2 = [-x[1], x[0]]; let y: V2 = size2(up) > 1e-6 ? [up[0] / size2(up), up[1] / size2(up)] : square;
  if (x[0] * y[1] - x[1] * y[0] < 0) y = [-y[0], -y[1]];
  if (x[0] * y[1] - x[1] * y[0] < 0.6) y = square;
  return { x, y };
}

/** The dimensions and centre lines of a scene as marks on the paper. Pure: the same view gives the same drawing. */
export function layout(view: View, dimensions: readonly Dimension[], centers: readonly CenterLine[], style: DrawingStyle, format: (metres: number) => string, measure: (text: string, size: number) => number): Mark[] {
  const b = basis(view), at = (p: V3) => project(view, b, p), seen = (d: V3): V2 => [dot(d, b.right), -dot(d, b.up)], marks: Mark[] = [], taken: V2[][] = [], px = 1 / view.scale;
  const { color, width, size, arrow: head, text: ink } = style.dimensions;
  for (const c of centers) {
    const d = unit(sub(c.to, c.from)), s = seen(d); if (size2(s) < 0.05) continue;
    marks.push({ type: 'line', points: [at(along(c.from, d, (-12 * px) / size2(s))), at(along(c.to, d, (12 * px) / size2(s)))], color: style.centerLines.color, width: style.centerLines.width, dash: [16, 3, 3, 3] });
  }
  const line = (id: string, ...points: V2[]) => marks.push({ type: 'line', points, color, width, id });
  const arrow = (id: string, tip: V2, d: V2) => { const n: V2 = [-d[1], d[0]], back = plus(tip, d, -head); marks.push({ type: 'arrow', points: [tip, plus(back, n, head * 0.19), plus(back, n, -head * 0.19)], color, id }); };
  const label = (id: string, text: string, middle: V2, x: V2, y: V2): Label => ({ type: 'text', id, text, at: plus(middle, y, -4), x, y, size, width: measure(text, size), color: ink, halo: style.background });
  const free = (l: Label) => { const box = corners(l, 2); return !taken.some((o) => collide(o, box)); };
  const keep = (l: Label) => { taken.push(corners(l, 2)); marks.push(l); };

  for (const d of dimensions) {
    if (d.seenFrom && dot(unit(d.seenFrom), b.toward) < 0.35) continue;
    const text = written(d, format);
    if (!('places' in d)) {
      const facing = Math.abs(dot(unit(d.normal), b.toward)); if (facing < FACING) continue;
      const radius = d.kind === 'radius' ? d.value : d.value / 2;
      if (radius * view.scale < 2) continue;
      for (const w of d.towards) {
        const s = seen(unit(w)), l = size2(s); if (l < 0.4) continue;
        const rim = along(d.center, unit(w), radius), tip = at(rim), u: V2 = [s[0] / l, s[1] / l], need = measure(text, size) + 10, start = Math.max(head * 1.8, (d.reach ?? 0) * view.scale * l), end = plus(tip, u, start + need);
        const { x, y } = writing(u, seen(cross(unit(d.normal), unit(w)))), l0 = label(d.id, text, plus(tip, u, start + need / 2), x, y);
        if (!free(l0)) continue;
        if (d.kind === 'radius') { line(d.id, at(d.center), end); arrow(d.id, tip, u); } else { line(d.id, tip, end); arrow(d.id, tip, [-u[0], -u[1]]); }
        keep(l0); break;
      }
      continue;
    }
    // The plane that faces the eye best; on a tie, the one nearer to the eye, and then the order given.
    const places = d.places.map((p, i) => { const run = unit(sub(p.to, p.from)), away = unit(p.away); return { ...p, run, away, facing: Math.abs(dot(cross(run, away), b.toward)), flat: size2(seen(run)), fall: size2(seen(away)), rank: i }; })
      .filter((p) => p.facing > FACING && p.flat > SHORT && p.fall > SHORT).sort((p, q) => q.facing + 0.3 * dot(q.away, b.toward) - 0.02 * q.rank - (p.facing + 0.3 * dot(p.away, b.toward) - 0.02 * p.rank));
    search: for (const p of places) for (let extra = 0; extra < 3; extra++) {
      const shift = (p.clear ?? 0) + ((26 + 25 * ((d.level ?? 0) + extra)) * px) / Math.max(p.fall, 0.45);
      const a = at(along(p.from, p.away, shift)), c = at(along(p.to, p.away, shift)), span = size2(minus(c, a)), away = seen(p.away), e: V2 = [away[0] / p.fall, away[1] / p.fall];
      if (span < 5) break;
      const u: V2 = [(c[0] - a[0]) / span, (c[1] - a[1]) / span], { x, y } = writing(u, away), need = measure(text, size) + 8, inside = span > need + 2 * head, tight = span < 3.2 * head;
      const spots = inside ? [0.5, 0.34, 0.66, 0.2, 0.8].filter((t) => t * span > need / 2 + head && (1 - t) * span > need / 2 + head).map((t) => plus(a, u, t * span)) : [plus(c, u, 2 * head + need / 2), plus(a, u, -2 * head - need / 2)];
      for (const spot of spots.length ? spots : [plus(a, u, span / 2)]) {
        const l = label(d.id, text, spot, x, y); if (!free(l)) continue;
        for (const [q, end] of [[p.from, a], [p.to, c]] as [V3, V2][]) { const start = plus(at(q), e, 4); line(d.id, start, plus(end, e, 6)); }
        const beyond = !inside ? minus(spot, a)[0] * u[0] + minus(spot, a)[1] * u[1] > span / 2 : null, tail = head * 2 + need;
        if (tight || !inside) line(d.id, plus(a, u, beyond === false ? -tail : tight ? -2 * head : 0), plus(c, u, beyond ? tail : tight ? 2 * head : 0)); else line(d.id, a, c);
        arrow(d.id, a, tight ? u : [-u[0], -u[1]]); arrow(d.id, c, tight ? [-u[0], -u[1]] : u);
        keep(l); break search;
      }
    }
  }
  return marks;
}

export function bounds(marks: readonly Mark[]): { left: number; right: number; top: number; bottom: number } | null {
  const p = marks.flatMap((m) => (m.type === 'text' ? corners(m) : m.points)); if (!p.length) return null;
  return { left: Math.min(...p.map((v) => v[0])), right: Math.max(...p.map((v) => v[0])), top: Math.min(...p.map((v) => v[1])), bottom: Math.max(...p.map((v) => v[1])) };
}
/** The dimension whose text is under a point of the paper. */
export const dimensionAt = (marks: readonly Mark[], point: V2) => marks.find((m): m is Label => m.type === 'text' && collide(corners(m, 5), [point, [point[0] + 0.1, point[1]], [point[0], point[1] + 0.1]]))?.id ?? null;

export function paint(context: CanvasRenderingContext2D, marks: readonly Mark[], ratio: number, font: string) {
  context.setTransform(ratio, 0, 0, ratio, 0, 0); context.lineCap = 'butt'; context.lineJoin = 'round';
  for (const m of marks) if (m.type === 'line') {
    context.strokeStyle = m.color; context.lineWidth = m.width; context.setLineDash(m.dash ?? []); context.beginPath(); m.points.forEach((p, i) => (i ? context.lineTo(...p) : context.moveTo(...p))); context.stroke();
  } else if (m.type === 'arrow') { context.fillStyle = m.color; context.beginPath(); m.points.forEach((p, i) => (i ? context.lineTo(...p) : context.moveTo(...p))); context.fill(); }
  context.setLineDash([]); context.textAlign = 'center'; context.textBaseline = 'alphabetic';
  for (const m of marks) if (m.type === 'text') {
    context.setTransform(m.x[0] * ratio, m.x[1] * ratio, m.y[0] * ratio, m.y[1] * ratio, m.at[0] * ratio, m.at[1] * ratio);
    context.font = `500 ${m.size}px ${font}`; context.strokeStyle = m.halo; context.lineWidth = 4; context.fillStyle = m.color; context.strokeText(m.text, 0, 0); context.fillText(m.text, 0, 0);
  }
  context.setTransform(1, 0, 0, 1, 0, 0);
}
const n = (v: number) => Number(v.toFixed(2)), safe = (t: string) => t.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
export const toSvg = (marks: readonly Mark[], font: string) => [...marks].sort((a, b) => Number(a.type === 'text') - Number(b.type === 'text')).map((m) => (m.type === 'text'
  ? `<text transform="matrix(${[...m.x, ...m.y, ...m.at].map(n).join(' ')})" text-anchor="middle" font-family="${safe(font)}" font-weight="500" font-size="${m.size}" fill="${m.color}" stroke="${m.halo}" stroke-width="4" paint-order="stroke">${safe(m.text)}</text>`
  : m.type === 'arrow' ? `<path d="M${m.points.map((p) => p.map(n).join(' ')).join('L')}Z" fill="${m.color}"/>`
    : `<path d="M${m.points.map((p) => p.map(n).join(' ')).join('L')}" fill="none" stroke="${m.color}" stroke-width="${m.width}"${m.dash ? ` stroke-dasharray="${m.dash.join(' ')}"` : ''}/>`)).join('\n');
export const distance = (a: V3, b: V3) => length(sub(a, b));
export const middle = (a: V3, b: V3): V3 => times([a[0] + b[0], a[1] + b[1], a[2] + b[2]], 0.5);
