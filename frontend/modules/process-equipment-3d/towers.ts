import { along, circle, cylinder, empty, heading, neck, pipe, place, plate, shell, tube, type Dimension, type Mesh, type Part, type V3 } from '../drawing-scene/geometry';
import { across, height } from './dims';
import { disc, flange, FLANGE, legs, nozzle, QUARTER, seams, segment, vessel } from './parts';
import { count, metres, type EquipmentKind, type Problem } from './types';

const LEFT = heading(135), FRONT = heading(45), basePlate = (radius: number) => Math.max(radius * 0.05, 0.01), trayPlate = (diameter: number) => Math.max(0.012 * diameter, 0.002);
/** The legs of the drum reach this part of the shell. */
const LEG_TOP = 0.14;

export const distillationColumn: EquipmentKind = {
  id: 'distillation-column', name: 'Distillation column', summary: 'Tray column on a skirt', cutaway: true,
  fields: [
    metres('diameter', 'Shell outside diameter', 1.5, 0.05, 20), metres('height', 'Shell height between tangent lines', 7.2, 0.1, 100), metres('wall', 'Shell thickness', 0.02, 0.0005, 0.5), metres('skirt', 'Skirt height', 1.7),
    count('trays', 'Trays', 10, 1, 120), metres('spacing', 'Tray spacing', 0.55), metres('firstTray', 'First tray above the lower tangent line', 1.1), metres('feed', 'Feed nozzle above the lower tangent line', 3.55), metres('nozzle', 'Nozzle outside diameter', 0.22),
  ],
  check(v, t) {
    const p: Problem[] = [], say = (key: string, message: string) => p.push({ key, message }), last = v.firstTray + (v.trays - 1) * v.spacing, weir = last + v.spacing * 0.12, skirt = v.diameter / 4 + v.nozzle * 2.4 + basePlate(v.diameter / 2);
    if (v.wall >= v.diameter / 8) { say('wall', `The thickness must be less than ${t(v.diameter / 8)}, one eighth of the shell diameter.`); return p; }
    if (weir >= v.height) say(v.trays > 1 ? 'trays' : 'firstTray', `The weir of the last tray would end at ${t(weir)}, above the upper tangent line at ${t(v.height)}. Use ${v.trays > 1 ? 'fewer trays' : 'a lower tray'}, a smaller spacing or a taller shell.`);
    if (v.firstTray < trayPlate(v.diameter)) say('firstTray', `The first tray must be at least ${t(trayPlate(v.diameter))} above the lower tangent line, its own thickness.`);
    if (v.height < v.nozzle * 4) say('height', `The shell must be at least ${t(v.nozzle * 4)} high to hold its nozzles.`);
    else if (v.feed + v.nozzle > v.height || v.feed < v.nozzle) say('feed', `The feed nozzle must be on the shell, between ${t(v.nozzle)} and ${t(v.height - v.nozzle)}.`);
    if (v.nozzle > v.diameter / 3) say('nozzle', `The nozzles must be at most ${t(v.diameter / 3)}, one third of the shell diameter.`);
    if (v.skirt < skirt) say('skirt', `The bottom and its outlet pipe need a skirt of at least ${t(skirt)}.`);
    if (v.spacing < 0.04 * v.diameter) say('spacing', `The spacing must be at least ${t(0.04 * v.diameter)} for this diameter, so that the trays can be told apart.`);
    return p;
  },
  build(v, { cutaway }) {
    const R = v.diameter / 2, y0 = v.skirt, y1 = y0 + v.height, { outer, inner, depth } = vessel(R, v.wall, y0, y1), Ri = R - v.wall, d = v.nozzle, opening = cutaway ? { ...QUARTER, bottom: y0, top: y1 } : undefined;
    const whole = shell(outer, inner), body: Mesh[] = [{ ...(cutaway ? shell(outer, inner, opening) : whole), near: v.wall * 0.85 }, { ...empty(), lines: seams(R, y0, y1, 2.4, opening) }];
    const side = (id: string, name: string, angle: number, y: number) => { const h = heading(angle); return nozzle(whole, id, name, along([0, y, 0], h, R + d * 0.95), h, d); };
    const made = [side('feed', 'Feed nozzle', 122, y0 + v.feed), side('reflux', 'Reflux nozzle', -32, y1 - d), side('boilup', 'Vapour return nozzle', -32, y0 + Math.min(Math.max(d, v.firstTray * 0.5), v.height - d * 2.9)), nozzle(whole, 'vapour', 'Vapour outlet', [0, y1 + depth + d * 0.8, 0], [0, 1, 0], d)];
    // Bottom outlet: a pipe that turns under the head and leaves through a collar of the skirt.
    const base = R * 1.16, plateT = basePlate(R), skirt = { ...shell([[R, plateT], [R, y0]], [[Ri, plateT], [Ri, y0]]), near: v.wall * 0.85 }, out = heading(-32), yo = y0 - depth - d * 1.2, end = along([0, yo, 0], out, R + d * 0.95), face = d * 0.17;
    const outlet: Part = { id: 'bottoms', name: 'Bottom outlet', tone: 'fitting', meshes: [pipe([[0, y0 - depth + v.wall, 0], [0, yo, 0], along(end, out, -face)], Math.min(d * 0.9, R / 2), d / 2, d * 0.42), place(flange((d / 2) * FLANGE, d * 0.42, face, d / 2), end, out)] };
    // Trays with a segment left free for the liquid, on one side and then on the other.
    const thick = trayPlate(v.diameter), cut = Ri * 0.6, holes = Math.max(4, Math.min(9, Math.round(9 - v.trays / 25)));
    const trays: Part = { id: 'trays', name: 'Trays', tone: 'internal', meshes: Array.from({ length: v.trays }, (_, i) => {
      const y = y0 + v.firstTray + i * v.spacing, k = i % 2 ? -1 : 1, u: V3 = [LEFT[0] * k, 0, LEFT[2] * k], w: V3 = [FRONT[0] * k, 0, FRONT[2] * k], floor = disc(segment(Ri - 0.0005, cut), y - thick, thick, u, w), half = Math.sqrt(Ri * Ri - cut * cut) - 0.001, drop = Math.min(v.spacing * 0.82, v.spacing - thick * 2);
      const step = (2 * Ri) / (holes + 1), hole = step * 0.25; for (let a = -holes; a <= holes; a++) for (let b = -holes; b <= holes; b++) { const x = (a + (Math.abs(b) % 2) / 2) * step, z = b * step * 0.866; if (x < cut - step * 0.6 && x > -cut + step * 0.3 && Math.hypot(x, z) < Ri - step * 0.55) floor.lines.push({ points: circle([u[0] * x + w[0] * z, y, u[2] * x + w[2] * z], [0, 1, 0], hole, 14), normals: [0, 1, 0], size: hole * 2.4 }); }
      const bottom = i === 0 ? Math.max(y - drop, y0) : y - drop, weir = plate([[-half, bottom], [half, bottom], [half, y + v.spacing * 0.12], [-half, y + v.spacing * 0.12]], [u[0] * cut, 0, u[2] * cut], w, [0, 1, 0], [u[0] * thick, 0, u[2] * thick]);
      return [floor, weir].map((m) => ({ ...m, near: v.wall * 0.85 }));
    }).flat() };
    const first = y0 + v.firstTray, lines: Dimension[] = [
      height('height', 'Shell height between tangent lines', y0, y1, R, 'right', 0, d * 1.6), height('skirt', 'Skirt height', 0, y0, R, 'right', 0, d * 1.6),
      height('feed', 'Feed nozzle height', y0, y0 + v.feed, R, 'left', 1, d * 1.2), ...(cutaway ? [height('firstTray', 'First tray height', y0, first, R, 'left', 0, d * 1.2), ...(v.trays > 1 ? [height('spacing', 'Tray spacing', first + (v.trays - 2) * v.spacing, first + (v.trays - 1) * v.spacing, R, 'left', 0, d * 1.2)] : [])] : []),
      across('diameter', 'Shell outside diameter', v.diameter, 0, base - R), { id: 'nozzle', name: 'Nozzle outside diameter', value: d, kind: 'leader-diameter', center: made[3].nozzle.position, normal: [0, 1, 0], towards: [heading(-45), heading(0), heading(90), heading(135)], reach: (d / 2) * (FLANGE - 1) },
    ];
    return {
      parts: [{ id: 'shell', name: 'Shell and heads', tone: 'shell', meshes: body }, trays, ...made.map((m) => m.part), outlet,
        { id: 'skirt', name: 'Skirt', tone: 'support', meshes: [skirt, place(flange(base, Ri * 0.9, plateT, R, 16), [0, plateT, 0]), neck(skirt, along([0, yo, 0], out, R + d * 0.12), out, d * 0.68, d * 0.5), neck(skirt, along([0, y0 * 0.45, 0], heading(75), R + d * 0.1), heading(75), Math.min(R * 0.42, y0 * 0.28), Math.min(R * 0.37, y0 * 0.25))] }],
      dimensions: lines, centers: [{ from: [0, 0, 0], to: [0, y1 + depth + d * 0.8, 0] }],
      nozzles: [...made.map((m) => m.nozzle), { id: 'bottoms', name: 'Bottom outlet', position: end, direction: out, diameter: d }],
    };
  },
};

export const flashDrum: EquipmentKind = {
  id: 'flash-drum', name: 'Vertical flash drum', summary: 'Separator with a mist eliminator, on legs', cutaway: true,
  fields: [
    metres('diameter', 'Shell outside diameter', 1.2, 0.05, 20), metres('height', 'Shell height between tangent lines', 2.6, 0.05, 60), metres('wall', 'Shell thickness', 0.016, 0.0005, 0.5), metres('feed', 'Feed nozzle above the lower tangent line', 1.35),
    metres('pad', 'Mist eliminator thickness', 0.15), metres('padDepth', 'Mist eliminator top below the upper tangent line', 0.3, 0), metres('nozzle', 'Nozzle outside diameter', 0.22), metres('legs', 'Height of the lower tangent line above the floor', 0.95),
  ],
  check(v, t) {
    const p: Problem[] = [], say = (key: string, message: string) => p.push({ key, message }), under = v.height - v.padDepth - v.pad, low = v.diameter / 4 + v.nozzle * 1.1, lowest = v.height * LEG_TOP + v.nozzle * 0.9, highest = under - v.nozzle / 2;
    if (v.wall >= v.diameter / 8) { say('wall', `The thickness must be less than ${t(v.diameter / 8)}, one eighth of the shell diameter.`); return p; }
    if (v.nozzle > v.diameter / 3) say('nozzle', `The nozzles must be at most ${t(v.diameter / 3)}, one third of the shell diameter.`);
    if (under <= 0) say('padDepth', `The mist eliminator must be inside the shell: its depth and thickness together must be less than ${t(v.height)}.`);
    else if (highest < lowest) say('height', `The shell needs at least ${t((v.nozzle * 1.4 + v.padDepth + v.pad) / (1 - LEG_TOP))} to hold the feed nozzle between the legs and the mist eliminator.`);
    else if (v.feed > highest || v.feed < lowest) say('feed', `The feed nozzle must be between ${t(lowest)}, above the legs, and ${t(highest)}, below the mist eliminator.`);
    if (v.legs < low) say('legs', `The bottom and its outlet need at least ${t(low)} above the floor.`);
    return p;
  },
  build(v, { cutaway }) {
    const R = v.diameter / 2, y0 = v.legs, y1 = y0 + v.height, { outer, inner, depth } = vessel(R, v.wall, y0, y1), Ri = R - v.wall, d = v.nozzle, opening = cutaway ? { ...QUARTER, bottom: -1, top: y1 } : undefined, whole = shell(outer, inner);
    const body: Mesh[] = [{ ...(cutaway ? shell(outer, inner, opening) : whole), near: v.wall * 0.85 }, { ...empty(), lines: seams(R, y0, y1, Infinity, opening) }], h = heading(122), leg = Math.min(R * 0.16, 0.4);
    const made = [nozzle(whole, 'feed', 'Feed nozzle', along([0, y0 + v.feed, 0], h, R + d * 0.95), h, d), nozzle(whole, 'vapour', 'Vapour outlet', [0, y1 + depth + d * 0.8, 0], [0, 1, 0], d), nozzle(whole, 'liquid', 'Liquid outlet', [0, y0 - depth - d * 0.8, 0], [0, -1, 0], d, v.wall * 0.85)];
    const top = y1 - v.padDepth, low = top - v.pad, r = Ri - 0.0005, pad = cylinder(r, low, top), rows = Math.max(2, Math.min(7, Math.round((v.pad / Ri) * 14))), turns = 48;
    // The knitted wire is shown by crossed lines around the pad.
    for (let i = 0; i < turns; i++) for (const k of [1, -1]) { const a = Array.from({ length: rows + 1 }, (_, j) => heading(((i + (k * j) / 2) * 360) / turns)); pad.lines.push({ points: a.map((n, j) => [n[0] * r, low + (v.pad * j) / rows, n[2] * r] as V3), normals: a, size: ((2 * Math.PI * r) / turns) * 0.8 }); }
    const grid = [top, low - R * 0.03].map((y) => tube(r, r * 0.93, y, y + R * 0.03)), clear = leg * 1.4 + d * 0.3;
    return {
      parts: [{ id: 'shell', name: 'Shell and heads', tone: 'shell', meshes: body }, { id: 'pad', name: 'Mist eliminator', tone: 'internal', meshes: [pad, ...grid].map((m) => ({ ...m, near: v.wall * 0.85 })) }, ...made.map((m) => m.part), { id: 'legs', name: 'Legs', tone: 'support', meshes: legs(R, y0 + v.height * LEG_TOP, leg, v.wall * 0.85) }],
      dimensions: [
        height('height', 'Shell height between tangent lines', y0, y1, R, 'right', 0, clear), height('legs', 'Height of the lower tangent line', 0, y0, R, 'right', 0, clear), height('feed', 'Feed nozzle height', y0, y0 + v.feed, R, 'left', 0, clear),
        ...(cutaway ? [height('pad', 'Mist eliminator thickness', low, top, R, 'left', 0, clear), ...(v.padDepth > 0 ? [height('padDepth', 'Mist eliminator depth', top, y1, R, 'left', 1, clear)] : [])] : []), across('diameter', 'Shell outside diameter', v.diameter, 0, clear),
        { id: 'nozzle', name: 'Nozzle outside diameter', value: d, kind: 'leader-diameter', center: made[1].nozzle.position, normal: [0, 1, 0], towards: [heading(-45), heading(0), heading(90), heading(135)], reach: (d / 2) * (FLANGE - 1) },
      ],
      centers: [{ from: [0, 0, 0], to: [0, y1 + depth + d * 0.8, 0] }], nozzles: made.map((m) => m.nozzle),
    };
  },
};
