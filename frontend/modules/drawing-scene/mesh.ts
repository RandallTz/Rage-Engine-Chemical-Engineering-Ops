import { add, along, cross, dot, frame, scale, sub, unit, type V2, type V3 } from './vector';

/** A line drawn on a surface: a weld seam, the edge of a hole. With a normal it is hidden when it faces away. */
export type SurfaceLine = { points: readonly V3[]; normals?: V3 | readonly V3[]; /** Metres; the line disappears when this is too small to read. */ size?: number };
/**
 * Triangles with outward normals. Edges sharper than `crease` degrees are drawn always; the others only when they are the
 * outline from the present view.
 */
export type Mesh = { positions: V3[]; triangles: [number, number, number][]; /** Triangles that belong to a cut through the material. */ section: boolean[]; crease: number; lines: SurfaceLine[]; /** Metres; the edges disappear when this is too small to read. */ size?: number; /** Metres; how far behind another surface its lines must already hide. Needed inside thin walls. */ near?: number };

const STEP = 5;
export const empty = (crease = 24): Mesh => ({ positions: [], triangles: [], section: [], crease, lines: [] });
const point = (m: Mesh, p: V3) => m.positions.push(p) - 1;
function triangle(m: Mesh, a: number, b: number, c: number, section = false) {
  const p = m.positions, n = cross(sub(p[b], p[a]), sub(p[c], p[a]));
  if (dot(n, n) < 1e-22) return;
  m.triangles.push([a, b, c]); m.section.push(section);
}
/** Two triangles; with `towards`, turned so that they face that direction. */
function quad(m: Mesh, a: number, b: number, c: number, d: number, towards?: V3, section = false) {
  if (towards) {
    const p = m.positions, n = add(cross(sub(p[b], p[a]), sub(p[c], p[a])), cross(sub(p[c], p[a]), sub(p[d], p[a])));
    if (dot(n, towards) < 0) [b, d] = [d, b];
  }
  triangle(m, a, b, c, section); triangle(m, a, c, d, section);
}
export function transform(mesh: Mesh, move: (p: V3) => V3, rotate: (d: V3) => V3 = (d) => d): Mesh {
  return { ...mesh, positions: mesh.positions.map(move), lines: mesh.lines.map((l) => ({ ...l, points: l.points.map(move), normals: !l.normals ? undefined : typeof l.normals[0] === 'number' ? rotate(l.normals as V3) : (l.normals as readonly V3[]).map(rotate) })) };
}
/** Carries a mesh built around the vertical axis to another origin and axis. */
export function place(mesh: Mesh, origin: V3, axis: V3 = [0, 1, 0]): Mesh {
  if (axis[1] === 1) return transform(mesh, (p) => add(p, origin));
  const y = unit(axis), { across: x } = frame(y), z = cross(x, y), rotate = (p: V3): V3 => add(add(scale(x, p[0]), scale(y, p[1])), scale(z, p[2]));
  return transform(mesh, (p) => add(rotate(p), origin), rotate);
}
export const circle = (center: V3, normal: V3, radius: number, steps = 48): V3[] => {
  const { across, side } = frame(normal);
  return Array.from({ length: steps + 1 }, (_, i) => { const a = ((i % steps) * 2 * Math.PI) / steps; return along(along(center, across, radius * Math.cos(a)), side, radius * Math.sin(a)); });
};
/** Line around the vertical axis, hidden where it faces away. */
export const ring = (radius: number, y: number, size?: number, from = 0, to = 360): SurfaceLine => {
  const n = Math.max(1, Math.round((to - from) / STEP)), at = Array.from({ length: n + 1 }, (_, i) => { const a = ((from + ((to - from) * i) / n) * Math.PI) / 180; return [Math.cos(a), 0, Math.sin(a)] as V3; });
  return { points: at.map((d) => [d[0] * radius, y, d[2] * radius]), normals: at, size };
};

/**
 * Solid of revolution about the vertical axis. The profile [radius, height] starts and ends on the axis, or is a closed loop
 * (last point equal to the first); going up it leaves the material on the side of the axis.
 */
export function revolve(profile: readonly V2[], { steps = 72, crease = 24 } = {}): Mesh {
  const m = empty(crease), rows = profile.map(([r, y]) => (Math.abs(r) < 1e-9 ? [point(m, [0, y, 0])] : Array.from({ length: steps }, (_, j) => { const a = (j * 2 * Math.PI) / steps; return point(m, [r * Math.cos(a), y, r * Math.sin(a)]); })));
  for (let i = 0; i + 1 < rows.length; i++) for (let j = 0; j < steps; j++) {
    const at = (row: number[], k: number) => row[k % row.length], a = at(rows[i], j), b = at(rows[i + 1], j), c = at(rows[i + 1], j + 1), d = at(rows[i], j + 1);
    triangle(m, a, b, c); triangle(m, a, c, d);
  }
  return m;
}
export const cylinder = (radius: number, from: number, to: number, options?: { steps?: number; crease?: number }) => revolve([[0, from], [radius, from], [radius, to], [0, to]], options);
export const tube = (outer: number, inner: number, from: number, to: number, options?: { steps?: number; crease?: number }) => revolve([[inner, from], [outer, from], [outer, to], [inner, to], [inner, from]], options);

/** Points of an elliptical head, from its edge to its pole. */
export const dome = (radius: number, depth: number, y: number, up: boolean, steps = 12): V2[] =>
  Array.from({ length: steps + 1 }, (_, i) => { const a = (i / steps) * (Math.PI / 2); return [i === steps ? 0 : radius * Math.cos(a), y + (up ? 1 : -1) * depth * Math.sin(a)]; });

export type Opening = { /** Degrees, multiples of 5. */ from: number; to: number; /** Heights. */ bottom: number; top: number };
/** A wall of revolution between two profiles with the same number of points, both going up, with one part cut out to see inside. */
export function shell(outer: readonly V2[], inner: readonly V2[], opening?: Opening, crease = 24): Mesh {
  if (outer.length !== inner.length) throw new Error('The two profiles need the same number of points.');
  let out = [...outer], inn = [...inner];
  for (const y of opening ? [opening.bottom, opening.top] : []) {
    const i = out.findIndex((p, k) => k > 0 && out[k - 1][1] < y - 1e-9 && p[1] > y + 1e-9);
    if (i < 0) continue;
    const mix = (a: V2, b: V2): V2 => { const t = (y - a[1]) / (b[1] - a[1]); return [a[0] + (b[0] - a[0]) * t, y]; };
    const extra = inn[i][1] > y && inn[i - 1][1] < y ? mix(inn[i - 1], inn[i]) : inn[i - 1];
    out = [...out.slice(0, i), mix(out[i - 1], out[i]), ...out.slice(i)]; inn = [...inn.slice(0, i), extra, ...inn.slice(i)];
  }
  const m = empty(crease), n = 360 / STEP, last = out.length - 1, at = (j: number): V3 => { const a = ((j % n) * STEP * Math.PI) / 180; return [Math.cos(a), 0, Math.sin(a)]; };
  const grid = (p: readonly V2[]) => p.map(([r, y]) => Array.from({ length: n }, (_, j) => point(m, [r * at(j)[0], y, r * at(j)[2]])));
  const O = grid(out), I = grid(inn), sweep = opening ? (((opening.to - opening.from) % 360) + 360) % 360 || 360 : 0;
  const has = (i: number, j: number) => {
    if (i < 0 || i >= last) return false;
    if (!opening) return true;
    const y = (out[i][1] + out[i + 1][1]) / 2, a = ((((j + 0.5) * STEP - opening.from) % 360) + 360) % 360;
    return !(y > opening.bottom && y < opening.top && a < sweep);
  };
  for (let i = 0; i < last; i++) for (let j = 0; j < n; j++) {
    if (!has(i, j)) continue;
    // Each face runs its shared edge against its neighbour, so that every normal points out of the material.
    const k = (j + 1) % n;
    quad(m, O[i][j], O[i + 1][j], O[i + 1][k], O[i][k]);
    quad(m, I[i][j], I[i][k], I[i + 1][k], I[i + 1][j]);
    if (!has(i - 1, j)) quad(m, O[i][j], O[i][k], I[i][k], I[i][j], undefined, i > 0);
    if (!has(i + 1, j)) quad(m, O[i + 1][k], O[i + 1][j], I[i + 1][j], I[i + 1][k], undefined, i + 1 < last);
    if (!has(i, (j + n - 1) % n)) quad(m, O[i + 1][j], O[i][j], I[i][j], I[i + 1][j], undefined, true);
    if (!has(i, k)) quad(m, O[i][k], O[i + 1][k], I[i + 1][k], I[i][k], undefined, true);
  }
  return m;
}

/** Triangles of a simple polygon given counter-clockwise. */
export function triangulate(polygon: readonly V2[]): [number, number, number][] {
  const left = polygon.map((_, i) => i), out: [number, number, number][] = [], turn = (a: V2, b: V2, c: V2) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
  while (left.length > 3) {
    const at = left.findIndex((_, i) => {
      const [a, b, c] = [left.at(i - 1)!, left[i], left[(i + 1) % left.length]].map((k) => polygon[k]);
      return turn(a, b, c) > 0 && !left.some((k) => { const p = polygon[k]; return p !== a && p !== b && p !== c && turn(a, b, p) >= 0 && turn(b, c, p) >= 0 && turn(c, a, p) >= 0; });
    });
    if (at < 0) { left.splice(0, 1); continue; }
    out.push([left.at(at - 1)!, left[at], left[(at + 1) % left.length]]); left.splice(at, 1);
  }
  return left.length === 3 ? [...out, [left[0], left[1], left[2]]] : out;
}
/** A plate: a polygon in the plane of u and v, pushed along `depth`. */
export function plate(polygon: readonly V2[], origin: V3, u: V3, v: V3, depth: V3, crease = 24): Mesh {
  let area = 0; polygon.forEach((p, i) => { const q = polygon[(i + 1) % polygon.length]; area += p[0] * q[1] - p[1] * q[0]; });
  const face = area < 0 ? [...polygon].reverse() : polygon, m = empty(crease), n = face.length, same = dot(cross(u, v), depth) > 0;
  const near = face.map(([a, b]) => point(m, along(along(origin, u, a), v, b))), far = near.map((k) => point(m, add(m.positions[k], depth)));
  for (const [a, b, c] of triangulate(face)) {
    triangle(m, ...((same ? [near[c], near[b], near[a]] : [near[a], near[b], near[c]]) as [number, number, number]));
    triangle(m, ...((same ? [far[a], far[b], far[c]] : [far[c], far[b], far[a]]) as [number, number, number]));
  }
  for (let i = 0; i < n; i++) { const k = (i + 1) % n; if (same) quad(m, near[i], near[k], far[k], far[i]); else quad(m, near[k], near[i], far[i], far[k]); }
  return m;
}
/** Box from its middle, its half sizes and two of its directions. */
export const box = (center: V3, half: V3, u: V3 = [1, 0, 0], v: V3 = [0, 1, 0]): Mesh => {
  const w = cross(u, v);
  return plate([[-half[0], -half[1]], [half[0], -half[1]], [half[0], half[1]], [-half[0], half[1]]], along(center, w, -half[2]), u, v, scale(w, 2 * half[2]));
};

/** A round pipe along straight runs joined by bends of one radius. The bends are marked with their two seams. */
export function pipe(path: readonly V3[], bend: number, outer: number, inner = 0, steps = 48): Mesh {
  const m = empty(), stations: { c: V3; across: V3; side: V3; seam?: boolean }[] = [];
  let t = unit(sub(path[1], path[0])), { across, side } = frame(t);
  stations.push({ c: path[0], across, side });
  for (let i = 1; i + 1 < path.length; i++) {
    const next = unit(sub(path[i + 1], path[i])), angle = Math.acos(Math.max(-1, Math.min(1, dot(t, next))));
    if (angle < 1e-6) continue;
    const axis = unit(cross(t, next)), inward = cross(axis, t), start = along(path[i], t, -bend * Math.tan(angle / 2)), center = along(start, inward, bend), n = Math.max(2, Math.round((angle * 180) / Math.PI / 7.5));
    const spin = (d: V3, a: number): V3 => add(add(scale(d, Math.cos(a)), scale(cross(axis, d), Math.sin(a))), scale(axis, dot(axis, d) * (1 - Math.cos(a))));
    for (let k = 0; k <= n; k++) { const a = (angle * k) / n; stations.push({ c: along(center, spin(inward, a), -bend), across: spin(across, a), side: spin(side, a), seam: k === 0 || k === n }); }
    across = spin(across, angle); side = spin(side, angle); t = next;
  }
  stations.push({ c: path.at(-1)!, across, side });
  const round = (s: (typeof stations)[number], r: number, j: number) => { const a = (j * 2 * Math.PI) / steps; return along(along(s.c, s.across, r * Math.cos(a)), s.side, r * Math.sin(a)); };
  const rows = (r: number) => stations.map((s) => Array.from({ length: steps }, (_, j) => point(m, round(s, r, j)))), O = rows(outer), I = inner > 0 ? rows(inner) : null;
  for (let i = 0; i + 1 < stations.length; i++) for (let j = 0; j < steps; j++) {
    const k = (j + 1) % steps;
    quad(m, O[i][j], O[i][k], O[i + 1][k], O[i + 1][j]);
    if (I) quad(m, I[i][j], I[i + 1][j], I[i + 1][k], I[i][k]);
  }
  for (const [i, dir] of [[0, scale(unit(sub(path[1], path[0])), -1)], [stations.length - 1, t]] as [number, V3][]) {
    const c = I ? -1 : point(m, stations[i].c);
    for (let j = 0; j < steps; j++) { const k = (j + 1) % steps; if (I) quad(m, O[i][j], O[i][k], I[i][k], I[i][j], dir); else quad(m, O[i][j], O[i][k], c, c, dir); }
  }
  for (const s of stations) if (s.seam) { const at = Array.from({ length: steps + 1 }, (_, j) => j % steps); m.lines.push({ points: at.map((j) => round(s, outer, j)), normals: at.map((j) => unit(sub(round(s, outer, j), s.c))) }); }
  return m;
}

/** Distance along a ray to the first triangle of a mesh, or null. */
export function cast(mesh: Mesh, origin: V3, direction: V3): number | null {
  let best = Infinity;
  for (const [i, j, k] of mesh.triangles) {
    const a = mesh.positions[i], e1 = sub(mesh.positions[j], a), e2 = sub(mesh.positions[k], a), p = cross(direction, e2), det = dot(e1, p);
    if (Math.abs(det) < 1e-14) continue;
    const s = sub(origin, a), u = dot(s, p) / det; if (u < -1e-7 || u > 1 + 1e-7) continue;
    const q = cross(s, e1), v = dot(direction, q) / det; if (v < -1e-7 || u + v > 1 + 1e-7) continue;
    const t = dot(e2, q) / det; if (t > 1e-9 && t < best) best = t;
  }
  return Number.isFinite(best) ? best : null;
}
/** A round neck from `end` back to the surface of another mesh, with the true curve where the two meet. */
export function neck(target: Mesh, end: V3, direction: V3, outer: number, inner = 0, steps = 36): Mesh {
  const m = empty(), { across, side } = frame(direction), back = scale(direction, -1), P = target.positions;
  // Only the triangles that come near the axis of the neck can be met.
  const close: Mesh = { ...target, triangles: target.triangles.filter(([i, j, k]) => {
    const c = scale(add(add(P[i], P[j]), P[k]), 1 / 3), size = Math.sqrt(Math.max(...[i, j, k].map((q) => { const d = sub(P[q], c); return dot(d, d); }))), d = sub(c, end), l = dot(d, direction);
    return dot(d, d) - l * l <= (outer * 1.001 + size) ** 2;
  }) };
  const rows = (r: number) => {
    const top: number[] = [], root: number[] = [];
    for (let j = 0; j < steps; j++) { const a = (j * 2 * Math.PI) / steps, p = along(along(end, across, r * Math.cos(a)), side, r * Math.sin(a)); top.push(point(m, p)); root.push(point(m, along(p, back, cast(close, p, back) ?? 0))); }
    return { top, root };
  };
  const O = rows(outer), I = inner > 0 ? rows(inner) : null;
  for (let j = 0; j < steps; j++) {
    const k = (j + 1) % steps;
    quad(m, O.root[j], O.root[k], O.top[k], O.top[j]);
    if (I) { quad(m, I.root[j], I.top[j], I.top[k], I.root[k]); quad(m, O.top[j], O.top[k], I.top[k], I.top[j], direction); }
  }
  return m;
}

/** What is drawn of a mesh: corners for the surfaces and lines with the normals of the faces at their two sides. */
export const SMOOTH = 0, CREASE = 1, MARK = 2;
export type Drawn = { /** 3 numbers for each corner. */ corners: number[]; normals: number[]; section: number[]; /** x1 y1 z1 x2 y2 z2, normal 1, normal 2, kind, size, near: 15 numbers for each line. */ edges: number[] };
export const EDGE = 15;
export function drawn(mesh: Mesh): Drawn {
  const keys = new Map<string, number>(), weld = mesh.positions.map((p) => { const k = `${Math.round(p[0] * 1e6)},${Math.round(p[1] * 1e6)},${Math.round(p[2] * 1e6)}`; let i = keys.get(k); if (i === undefined) keys.set(k, (i = keys.size)); return i; });
  const P = mesh.positions, area = mesh.triangles.map(([a, b, c]) => cross(sub(P[b], P[a]), sub(P[c], P[a]))), face = area.map(unit), limit = Math.cos((mesh.crease * Math.PI) / 180), size = mesh.size ?? 0, near = mesh.near ?? 1e3;
  const around = new Map<number, number[]>(), sides = new Map<number, { f: number[]; a: number; b: number; opposite: number }>(), count = keys.size;
  mesh.triangles.forEach((t, f) => t.forEach((v, i) => {
    const a = weld[v], b = weld[t[(i + 1) % 3]], key = a < b ? a * count + b : b * count + a, side = sides.get(key), list = around.get(a);
    if (list) list.push(f); else around.set(a, [f]);
    if (side) { side.f.push(f); if (side.f.length === 2) side.opposite = t[(i + 2) % 3]; } else if (a !== b) sides.set(key, { f: [f], a: v, b: t[(i + 1) % 3], opposite: -1 });
  }));
  const out: Drawn = { corners: [], normals: [], section: [], edges: [] };
  mesh.triangles.forEach((t, f) => t.forEach((v) => {
    let n: V3 = [0, 0, 0]; for (const g of around.get(weld[v])!) if (dot(face[f], face[g]) >= limit) n = add(n, area[g]);
    out.corners.push(...P[v]); out.normals.push(...unit(n)); out.section.push(mesh.section[f] ? 1 : 0);
  }));
  for (const { f, a, b, opposite } of sides.values()) {
    const n1 = face[f[0]], n2 = f.length > 1 ? face[f[1]] : n1, c = dot(n1, n2), open = f.length === 1;
    if (!open && c > 0.999995) continue;
    const sharp = open || c < limit;
    if (!sharp && dot(n1, sub(P[opposite], P[a])) > 0) continue; // An inner corner is never an outline.
    out.edges.push(...P[a], ...P[b], ...n1, ...n2, sharp ? CREASE : SMOOTH, size, near);
  }
  for (const { points, normals, size: own } of mesh.lines) for (let i = 0; i + 1 < points.length; i++) {
    const n = !normals ? ([0, 0, 0] as V3) : typeof normals[0] === 'number' ? (normals as V3) : unit(add((normals as readonly V3[])[i], (normals as readonly V3[])[i + 1]));
    out.edges.push(...points[i], ...points[i + 1], ...n, ...n, MARK, own ?? size, near);
  }
  return out;
}
