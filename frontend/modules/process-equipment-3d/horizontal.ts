import { along, box, circle, cylinder, dome, neck, pipe, place, plate, revolve, shell, type Dimension, type Mesh, type Part, type V2, type V3 } from '../drawing-scene/geometry';
import { flange, FLANGE, nozzle, segment } from './parts';
import { count, metres, type EquipmentKind, type Problem } from './types';

/** Middles of the tubes in a triangular pattern, in the plane across the exchanger. */
export function bundle(radius: number, tubeDiameter: number, pitch: number): V2[] {
  const out: V2[] = [], n = Math.ceil(radius / pitch) + 1, limit = radius - tubeDiameter / 2 - pitch * 0.15;
  for (let row = -2 * n; row <= 2 * n; row++) for (let i = -2 * n; i <= 2 * n; i++) { const x = (i + (Math.abs(row) % 2) / 2) * pitch, y = row * pitch * (Math.sqrt(3) / 2); if (Math.hypot(x, y) <= limit) out.push([x, y]); }
  return out;
}
const MOST = 900, /** Marks of tube holes: above this only those of the outer tubes, which are the ones that can be seen. */ HOLES = 1500;
/** What is drawn in proportion and must not meet: flange thickness, places of the shell nozzles and half length of a saddle. */
const layout = (diameter: number, nozzleDiameter: number) => { const flangeT = Math.max(diameter * 0.055, 0.006), shellNozzle = flangeT + nozzleDiameter * 1.05; return { flangeT, shellNozzle, open: flangeT + nozzleDiameter * 2.1, saddle: diameter * 0.13, baffle: Math.max(diameter * 0.012, 0.002), clear: shellNozzle + nozzleDiameter * 0.95 + diameter * 0.13 }; };

export const exchanger: EquipmentKind = {
  id: 'shell-and-tube-exchanger', name: 'Shell-and-tube exchanger', summary: 'Straight tubes, segmental baffles, two saddles', cutaway: true,
  fields: [
    metres('diameter', 'Shell outside diameter', 0.8, 0.03, 10), metres('length', 'Tube length', 3.6, 0.1, 40), metres('wall', 'Shell thickness', 0.014, 0.0005, 0.3), metres('tube', 'Tube outside diameter', 0.05), metres('pitch', 'Tube pitch', 0.075),
    count('baffles', 'Baffles', 7, 0, 60), metres('channel', 'Channel length', 0.42), metres('saddles', 'Distance between saddles', 2.1), metres('axis', 'Height of the axis above the floor', 0.95), metres('nozzle', 'Nozzle outside diameter', 0.18),
  ],
  check(v, t) {
    const p: Problem[] = [], say = (key: string, message: string) => p.push({ key, message }), inside = v.diameter - 2 * v.wall, at = layout(v.diameter, v.nozzle), nearest = v.diameter * 0.4, farthest = v.length - 2 * at.clear, shortest = Math.max(v.nozzle * 8, nearest + 2 * at.clear), most = Math.floor((v.length - 2 * at.open) / (at.baffle * 3));
    if (v.wall >= v.diameter / 8) { say('wall', `The thickness must be less than ${t(v.diameter / 8)}, one eighth of the shell diameter.`); return p; }
    if (v.pitch <= v.tube) say('pitch', `The pitch must be larger than the tube diameter, ${t(v.tube)}.`);
    else if (v.tube > inside / 4) say('tube', `The tubes must be at most ${t(inside / 4)}, one quarter of the inside diameter.`);
    else if (v.pitch > (inside - v.tube) / 2.3) say('pitch', `The pitch must be at most ${t((inside - v.tube) / 2.3)}, so that a ring of tubes fits around the middle one.`);
    else if ((0.9 * inside * inside) / (v.pitch * v.pitch) > MOST) say('pitch', `This pitch gives more than ${MOST} tubes, too many to draw. Use at least ${t(inside * Math.sqrt(0.9 / MOST))}.`);
    if (v.nozzle > v.diameter / 2.5) say('nozzle', `The nozzles must be at most ${t(v.diameter / 2.5)}, two fifths of the shell diameter.`);
    if (v.channel < v.nozzle * 1.9) say('channel', `The channel must be at least ${t(v.nozzle * 1.9)} long to hold its nozzles.`);
    if (v.length < shortest) say('length', `The tubes must be at least ${t(shortest)} long, so that the shell nozzles and the saddles fit.`);
    else {
      if (v.saddles > farthest || v.saddles < nearest) say('saddles', `The distance between saddles must be from ${t(nearest)} to ${t(farthest)}, so that they clear each other and the shell nozzles.`);
      if (v.baffles > most) say('baffles', `At most ${most} baffles can be told apart in this shell.`);
    }
    const low = Math.max(v.diameter / 2 + v.nozzle * 1.15, v.diameter * 0.62); if (v.axis < low) say('axis', `The lower nozzles and the flanges need the axis at least ${t(low)} above the floor.`);
    return p;
  },
  build(v, { cutaway }) {
    const R = v.diameter / 2, Ri = R - v.wall, L = v.length, y = v.axis, d = v.nozzle, X: V3 = [1, 0, 0], lay = (m: Mesh) => place(m, [0, y, 0], X), plan = layout(v.diameter, d);
    // About the axis of the shell, 180 is the front (+z) and 270 is the top: the quarter between them is taken out.
    const a = plan.open, b = L - plan.open, opening = cutaway ? { from: 180, to: 270, bottom: a, top: b } : undefined, wall = (r: number): V2[] => [[r, 0], [r, L]], whole = lay(shell(wall(R), wall(Ri))), body = { ...lay(shell(wall(R), wall(Ri), opening)), near: v.wall * 0.85 };
    const tf = plan.flangeT, Rf = R * 1.2, C = v.channel, headDepth = R / 2;
    const profile = (r: number, depth: number, k: number): V2[] => [[r, 0], ...dome(r, depth, C, true).map((q): V2 => q)].map(([q, h]): V2 => [q, k * h]);
    // A channel grows away from its tube sheet; the left one is the same shape seen from the other side.
    const channel = (x: number, k: 1 | -1) => { const o = profile(R, headDepth, k), i = profile(Ri, headDepth - v.wall, k), m = k > 0 ? shell(o, i) : shell([...o].reverse(), [...i].reverse()); m.lines.push({ points: circle([0, k * C, 0], [0, 1, 0], R, 72), normals: circle([0, 0, 0], [0, 1, 0], 1, 72) }); return place(m, [x, y, 0], X); };
    const left = channel(-2 * tf, -1), right = channel(L + 2 * tf, 1), bolts = 20;
    const rings = (x: number, k: 1 | -1): Mesh[] => { const face = flange(Rf, 0, tf, R * 1.02, bolts); return [place(face, [x, y, 0], [k, 0, 0]), place(flange(Rf, 0, tf, R * 1.02, bolts), [x - k * (2 * tf), y, 0], [-k, 0, 0])]; };
    // Each pair of flanges holds the tube sheet; its joint shows as the line between them.
    const sheets: Mesh[] = [...rings(tf, 1).slice(0, 1), place(flange(Rf, 0, tf, R * 1.02, bolts), [-2 * tf, y, 0], [-1, 0, 0]), place(flange(Rf, 0, tf, R * 1.02, bolts), [L - tf, y, 0], [-1, 0, 0]), place(flange(Rf, 0, tf, R * 1.02, bolts), [L + 2 * tf, y, 0], X), lay(cylinder(Rf * 0.93, -tf, 0)), lay(cylinder(Rf * 0.93, L, L + tf))];
    const at = bundle(Ri, v.tube, v.pitch), tubes: Mesh[] = at.map(([z, h]) => ({ ...place(cylinder(v.tube / 2, tf, L - tf, { steps: 16, crease: 40 }), [0, y + h, z], X), size: v.tube, near: v.wall * 0.85 }));
    const few = at.length * v.baffles <= HOLES, holes = few ? at : at.filter(([z, h]) => Math.hypot(z, h) > Ri - v.tube / 2 - v.pitch * 1.1), round = few ? 16 : 8, thick = plan.baffle, cut = Ri * 0.5, baffles: Mesh[] = Array.from({ length: v.baffles }, (_, i) => {
      const x = a + ((b - a) * (i + 0.5)) / v.baffles, k = i % 2 ? -1 : 1, m = plate(segment(Ri - 0.0005, cut), [x - thick / 2, y, 0], [0, k, 0], [0, 0, 1], [thick, 0, 0]); m.near = v.wall * 0.85;
      for (const [z, h] of holes) if (h * k < cut) m.lines.push({ points: circle([x + thick / 2, y + h, z], X, v.tube / 2, round), normals: X, size: v.tube });
      return m;
    });
    const up = (target: Mesh, id: string, name: string, x: number, k: 1 | -1) => nozzle(target, id, name, [x, y + k * (R + d * 0.95), 0], [0, k, 0], d), xc = 2 * tf + C * 0.5;
    const made = [up(whole, 'shell-in', 'Shell inlet', L - plan.shellNozzle, 1), up(whole, 'shell-out', 'Shell outlet', plan.shellNozzle, -1), up(left, 'tubes-in', 'Tube inlet', -xc, -1), up(right, 'tubes-out', 'Tube outlet', L + xc, 1)];
    // Saddles: a web that follows the shell, a base plate and two end ribs.
    const w = R * 0.86, web = Math.max(v.diameter * 0.035, 0.004), deep = plan.saddle * 2, foot = Math.max(v.diameter * 0.035, 0.004), arc = Math.asin(w / R), top = y - Math.sqrt(R * R - w * w), xs = [L / 2 - v.saddles / 2, L / 2 + v.saddles / 2];
    const saddle = (x: number): Mesh[] => [plate([[-w, foot], [w, foot], ...Array.from({ length: 25 }, (_, i): V2 => { const q = arc - (2 * arc * i) / 24; return [R * Math.sin(q), y - R * Math.cos(q)]; })], [x - web / 2, 0, 0], [0, 0, 1], [0, 1, 0], [web, 0, 0]), box([x, foot / 2, 0], [deep / 2, foot / 2, w * 1.08]), ...[-1, 1].map((k) => box([x, (foot + top) / 2, k * (w + web / 2)], [deep / 2, (top - foot) / 2, web / 2]))].map((m) => ({ ...m, near: web * 0.4 }));
    const end = L + 2 * tf + C + headDepth, dimensions: Dimension[] = [
      { id: 'length', name: 'Tube length', value: L, kind: 'linear', level: 0, places: [{ from: [0, y + Rf, 0], to: [L, y + Rf, 0], away: [0, 1, 0], clear: d }, { from: [0, y, Rf], to: [L, y, Rf], away: [0, 0, 1] }, { from: [0, y, -Rf], to: [L, y, -Rf], away: [0, 0, -1] }] },
      { id: 'saddles', name: 'Distance between saddles', value: v.saddles, kind: 'centers', places: [{ from: [xs[0], 0, w * 1.08], to: [xs[1], 0, w * 1.08], away: [0, 0, 1] }, { from: [xs[0], 0, 0], to: [xs[1], 0, 0], away: [0, -1, 0] }, { from: [xs[0], 0, -w * 1.08], to: [xs[1], 0, -w * 1.08], away: [0, 0, -1] }] },
      { id: 'diameter', name: 'Shell outside diameter', value: v.diameter, kind: 'diameter', places: [{ from: [end, y - R, 0], to: [end, y + R, 0], away: X, clear: R * 0.5 }, { from: [L, y - R, 0], to: [L, y + R, 0], away: [0, 0, 1], clear: Rf }, { from: [L, y, -R], to: [L, y, R], away: X, clear: end - L }] },
      { id: 'axis', name: 'Height of the axis', value: y, kind: 'linear', level: 1, places: [{ from: [-2 * tf - C - headDepth, 0, 0], to: [-2 * tf - C - headDepth, y, 0], away: [-1, 0, 0] }, { from: [0, 0, 0], to: [0, y, 0], away: [0, 0, 1], clear: Rf }] },
      { id: 'nozzle', name: 'Nozzle outside diameter', value: d, kind: 'leader-diameter', center: made[3].nozzle.position, normal: [0, 1, 0], towards: [[1, 0, 0], [0, 0, 1], [0, 0, -1], [-1, 0, 0]], reach: (d / 2) * (FLANGE - 1) },
    ];
    const parts: Part[] = [{ id: 'shell', name: 'Shell', tone: 'shell', meshes: [body] }, ...(cutaway ? [{ id: 'tubes', name: 'Tubes', tone: 'internal', meshes: tubes }, ...(baffles.length ? [{ id: 'baffles', name: 'Baffles', tone: 'support', meshes: baffles }] : [])] : []), { id: 'channel-left', name: 'Inlet channel', tone: 'jacket', meshes: [left] }, { id: 'channel-right', name: 'Outlet channel', tone: 'jacket', meshes: [right] }, { id: 'tube-sheets', name: 'Flanges and tube sheets', tone: 'fitting', meshes: sheets }, ...made.map((m) => m.part), { id: 'saddles', name: 'Saddles', tone: 'support', meshes: xs.flatMap(saddle) }];
    return { parts, dimensions, centers: [{ from: [-2 * tf - C - headDepth, y, 0], to: [end, y, 0] }], nozzles: made.map((m) => m.nozzle) };
  },
};

export const pipeRun: EquipmentKind = {
  id: 'pipe', name: 'Pipe with a valve', summary: 'Three runs, two elbows, flanges and a gate valve', cutaway: false,
  fields: [
    metres('diameter', 'Pipe outside diameter', 0.22, 0.005, 5), metres('wall', 'Pipe thickness', 0.012, 0.0003, 0.2), metres('run', 'First run, to the middle of the elbow', 2.3), metres('rise', 'Rise between the middles of the elbows', 1.5), metres('last', 'Last run, from the middle of the elbow', 1.2),
    metres('bend', 'Elbow radius', 0.33), metres('flange', 'Flange diameter', 0.38), metres('valve', 'Middle of the valve from the first flange', 1.05), metres('face', 'Valve length between faces', 0.44), metres('axis', 'Height of the first run above the floor', 0.45),
  ],
  check(v, t) {
    const p: Problem[] = [], say = (key: string, message: string) => p.push({ key, message }), thick = v.flange * 0.09;
    if (v.wall >= v.diameter / 3) { say('wall', `The thickness must be less than ${t(v.diameter / 3)}, one third of the pipe diameter.`); return p; }
    if (v.bend <= v.diameter / 2) say('bend', `The elbow radius must be larger than half of the pipe diameter, ${t(v.diameter / 2)}.`);
    if (v.rise <= 2 * v.bend) say('rise', `Two elbows of this radius need a rise larger than ${t(2 * v.bend)}.`);
    if (v.last <= v.bend + thick) say('last', `The last run must be longer than the elbow radius and its flange, ${t(v.bend + thick)}.`);
    if (v.flange <= v.diameter * 1.15) say('flange', `The flange must be larger than ${t(v.diameter * 1.15)}, so that it stands out of the pipe.`);
    const shortest = Math.max(v.diameter * 1.2, thick * 4.5, v.flange > v.diameter * 1.8 ? v.diameter * 1.5 + 2 * thick : 0); if (v.face < shortest) say('face', `The valve must be at least ${t(shortest)} long for this pipe and its flanges.`);
    const from = v.face / 2 + 3 * thick, to = v.run - v.bend - v.face / 2 - 2 * thick; if (to < from) say('run', `The first run is too short for the valve and the elbow: at least ${t(v.bend + v.face + 5 * thick)}.`); else if (v.valve < from || v.valve > to) say('valve', `The middle of the valve must be between ${t(from)} and ${t(to)}.`);
    const reach = Math.max(v.flange / 2, v.diameter * 0.75) + thick; if (v.last < reach && v.run - v.flange / 2 < v.valve + v.face / 2 + thick) say('last', `The last run must be at least ${t(reach)}, so that its flange clears the valve.`);
    if (v.axis < v.flange / 2) say('axis', `The flange needs the pipe at least ${t(v.flange / 2)} above the floor.`);
    return p;
  },
  build(v) {
    const r = v.diameter / 2, bore = r - v.wall, y = v.axis, F = v.flange / 2, thick = v.flange * 0.09, X: V3 = [1, 0, 0], Z: V3 = [0, 0, 1], xv = v.valve, half = v.face / 2, back: V3 = [-1, 0, 0];
    const end: V3 = [v.run, y + v.rise, v.last], stop = xv - half - thick, start = xv + half + thick, rim = (at: V3, dir: V3) => place(flange(F, bore, thick, r), at, dir);
    const first = pipe([[thick, y, 0], [stop, y, 0]], v.bend, r, bore), rest = pipe([[start, y, 0], [v.run, y, 0], [v.run, y + v.rise, 0], along(end, Z, -thick)], v.bend, r, bore);
    // Gate valve: two flanged ends, a body, a bonnet, a yoke and a hand wheel, in proportion to the pipe.
    const core = r * 1.3, body = place(revolve([[0, -half], [F, -half], [F, -half + thick], [r * 1.12, -half + thick], [r * 1.12, -half * 0.55], [core, -half * 0.42], [core, half * 0.42], [r * 1.12, half * 0.55], [r * 1.12, half - thick], [F, half - thick], [F, half], [0, half]], { steps: 60 }), [xv, y, 0], X);
    const up = y + core + r * 0.55, B = r * 1.45, bonnet = [neck(body, [xv, up, 0], [0, 1, 0], r * 1.02), place(flange(B, 0, r * 0.22, r * 0.9, 8), [xv, up + r * 0.22, 0]), place(flange(B, 0, r * 0.22, r * 0.62, 8), [xv, up + r * 0.45, 0]), place(revolve([[0, 0], [r * 0.62, 0], [r * 0.4, r * 1.1], [r * 0.4, r * 1.3], [r * 0.55, r * 1.3], [r * 0.55, r * 1.55], [0, r * 1.55]], { steps: 40 }), [xv, up + r * 0.45, 0])];
    const wheel = up + r * 3.1, W = r * 1.35, g = r * 0.11, torus: V2[] = Array.from({ length: 13 }, (_, i) => { const a = -(i / 12) * 2 * Math.PI; return [W - g * Math.cos(a), g * -Math.sin(a)]; });
    const hand = [place(revolve([...torus].reverse(), { steps: 60, crease: 50 }), [xv, wheel, 0]), place(cylinder(r * 0.13, up + r * 1.9, wheel + r * 0.9, { steps: 24 }), [xv, 0, 0]), place(cylinder(r * 0.27, wheel - r * 0.16, wheel + r * 0.18, { steps: 28 }), [xv, 0, 0]), ...[0, 1, 2, 3].map((i) => { const a = (i * Math.PI) / 2 + Math.PI / 4, h: V3 = [Math.cos(a), 0, Math.sin(a)]; return place(cylinder(g * 0.7, r * 0.2, W - g * 0.6, { steps: 16, crease: 40 }), [xv, wheel, 0], h); })];
    const sideways = (from: number, to: number, base: number) => [{ from: [from, y, base] as V3, to: [to, y, base] as V3, away: Z }, { from: [from, y - base, 0] as V3, to: [to, y - base, 0] as V3, away: [0, -1, 0] as V3 }, { from: [from, y, -base] as V3, to: [to, y, -base] as V3, away: [0, 0, -1] as V3 }];
    const c = Math.SQRT1_2, dimensions: Dimension[] = [
      { id: 'valve', name: 'Middle of the valve', value: v.valve, kind: 'linear', level: 0, places: sideways(0, xv, F) }, { id: 'face', name: 'Valve length between faces', value: v.face, kind: 'linear', level: 1, places: sideways(xv - half, xv + half, F) }, { id: 'run', name: 'First run', value: v.run, kind: 'linear', level: 2, places: sideways(0, v.run, F) },
      { id: 'rise', name: 'Rise between elbows', value: v.rise, kind: 'centers', places: [{ from: [v.run, y, 0], to: [v.run, y + v.rise, 0], away: X, clear: r }, { from: [v.run, y, 0], to: [v.run, y + v.rise, 0], away: [0, 0, -1], clear: r }] },
      { id: 'last', name: 'Last run', value: v.last, kind: 'linear', places: [{ from: [v.run, y + v.rise, 0], to: [v.run, y + v.rise, v.last], away: X, clear: F }, { from: [v.run, y + v.rise, 0], to: [v.run, y + v.rise, v.last], away: [0, 1, 0], clear: F }] },
      { id: 'bend', name: 'Elbow radius', value: v.bend, kind: 'radius', center: [v.run - v.bend, y + v.bend, 0], normal: Z, towards: [[c, -c, 0], [0.94, -0.34, 0], [0.34, -0.94, 0]], reach: r },
      { id: 'flange', name: 'Flange diameter', value: v.flange, kind: 'diameter', places: [{ from: [v.run, y + v.rise - F, v.last], to: [v.run, y + v.rise + F, v.last], away: X, clear: F }, { from: [v.run, y + v.rise - F, v.last], to: [v.run, y + v.rise + F, v.last], away: back, clear: F }, { from: [v.run - F, y + v.rise, v.last], to: [v.run + F, y + v.rise, v.last], away: [0, -1, 0], clear: F }] },
      { id: 'diameter', name: 'Pipe outside diameter', value: v.diameter, kind: 'leader-diameter', center: [0, y, 0], normal: X, towards: [[0, 0.5, 0.866], [0, 0.866, 0.5], [0, 0, 1], [0, 1, 0]], reach: F - r },
      { id: 'axis', name: 'Height of the first run', value: v.axis, kind: 'linear', places: [{ from: [0, 0, 0], to: [0, y, 0], away: back, clear: r }, { from: [0, 0, 0], to: [0, y, 0], away: Z, clear: F }] },
    ];
    return {
      parts: [{ id: 'first-run', name: 'First run', tone: 'shell', meshes: [first] }, { id: 'riser', name: 'Riser and elbows', tone: 'shell', meshes: [rest] }, { id: 'flanges', name: 'Flanges', tone: 'fitting', meshes: [rim([0, y, 0], back), rim([xv - half, y, 0], X), rim([xv + half, y, 0], back), rim(end, Z)] }, { id: 'valve-body', name: 'Valve', tone: 'jacket', meshes: [body, ...bonnet] }, { id: 'hand-wheel', name: 'Hand wheel', tone: 'drive', meshes: hand }],
      dimensions, centers: [{ from: [0, y, 0], to: [v.run, y, 0] }, { from: [v.run, y, 0], to: [v.run, y + v.rise, 0] }, { from: [v.run, y + v.rise, 0], to: end }],
      nozzles: [{ id: 'start', name: 'Start of the pipe', position: [0, y, 0], direction: back, diameter: v.diameter }, { id: 'end', name: 'End of the pipe', position: end, direction: Z, diameter: v.diameter }],
    };
  },
};
