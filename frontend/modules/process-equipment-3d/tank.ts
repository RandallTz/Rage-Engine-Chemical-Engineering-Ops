import { along, box, cylinder, cross, empty, heading, plate, revolve, ring, shell, type Dimension, type Mesh, type Part, type V2, type V3 } from '../drawing-scene/geometry';
import { across, height } from './dims';
import { FLANGE, legs, nozzle, QUARTER, seams, vessel } from './parts';
import { count, metres, type EquipmentKind } from './types';

/** Size that the drive takes its proportions from. */
const driveSize = (radius: number) => Math.min(radius * 0.2, 0.42);

export const stirredTank: EquipmentKind = {
  id: 'stirred-tank', name: 'Stirred tank reactor', summary: 'Jacketed vessel with a turbine and its motor', cutaway: true,
  fields: [
    metres('diameter', 'Shell outside diameter', 1.6, 0.05, 20), metres('height', 'Shell height between tangent lines', 2, 0.05, 40), metres('wall', 'Shell thickness', 0.02, 0.0005, 0.5),
    metres('jacketSpace', 'Jacket space', 0.08), metres('jacketHeight', 'Jacket height above the lower tangent line', 1.45), metres('impeller', 'Impeller diameter', 0.62), metres('impellerHeight', 'Impeller height above the lower tangent line', 0.35),
    metres('shaft', 'Shaft diameter', 0.07), count('baffles', 'Baffles', 4, 0, 8), metres('baffleWidth', 'Baffle width', 0.14), metres('nozzle', 'Nozzle outside diameter', 0.17), metres('legs', 'Height of the lower tangent line above the floor', 1.05),
  ],
  check(v, t) {
    const p: { key: string; message: string }[] = [], inside = v.diameter - 2 * v.wall, say = (key: string, message: string) => p.push({ key, message });
    if (v.wall >= v.diameter / 8) { say('wall', `The thickness must be less than ${t(v.diameter / 8)}, one eighth of the shell diameter.`); return p; }
    const least = v.nozzle * 6.5; if (v.jacketHeight < least) say('jacketHeight', `The jacket must be at least ${t(least)} high, so that its nozzles clear the legs.`);
    if (v.jacketHeight >= v.height) say('jacketHeight', `The jacket must end below the upper tangent line, at ${t(v.height)}.`);
    if (v.jacketSpace > v.diameter / 2) say('jacketSpace', `The jacket space must be at most half of the shell diameter, ${t(v.diameter / 2)}.`);
    if (v.impeller >= inside - (v.baffles ? 2 * v.baffleWidth : 0)) say('impeller', `The impeller must fit ${v.baffles ? 'between the baffles' : 'inside the shell'}: less than ${t(Math.max(0, inside - (v.baffles ? 2 * v.baffleWidth : 0)))}.`);
    if (v.baffles && v.baffleWidth >= inside / 3) say('baffleWidth', `The baffles must be narrower than ${t(inside / 3)}, one third of the inside diameter.`);
    // The tips of the blades stay inside the two heads.
    const room = (v.diameter / 4 - v.wall) * Math.sqrt(Math.max(0, 1 - (v.impeller / inside) ** 2)) - v.impeller * 0.1, lowest = Math.max(0, -room), highest = v.height + Math.min(0, room);
    if (highest <= lowest) say('height', `The shell is too short for this impeller: more than ${t(-2 * room)}.`); else if (v.impellerHeight < lowest || v.impellerHeight >= highest) say('impellerHeight', `The middle of the impeller must be between ${t(lowest)} and ${t(highest)}.`);
    const thickest = Math.min(v.impeller / 3, 1.2 * driveSize(v.diameter / 2)); if (v.shaft >= thickest) say('shaft', `The shaft must be thinner than ${t(thickest)}, to fit the impeller and the drive.`);
    if (v.nozzle > v.diameter / 5) say('nozzle', `The nozzles must be at most ${t(v.diameter / 5)}, one fifth of the shell diameter.`);
    const low = v.diameter / 4 + v.jacketSpace + v.wall * 0.8 + v.nozzle * 1.2; if (v.legs < low) say('legs', `The bottom and its outlet need at least ${t(low)} above the floor.`);
    return p;
  },
  build(v, { cutaway }) {
    const R = v.diameter / 2, y0 = v.legs, y1 = y0 + v.height, { outer, inner, depth } = vessel(R, v.wall, y0, y1), Ri = R - v.wall, opening = cutaway ? { ...QUARTER, bottom: -1, top: y1 } : undefined, d = v.nozzle, r = d / 2;
    const whole = shell(outer, inner), body: Mesh[] = [{ ...(cutaway ? shell(outer, inner, opening) : whole), near: v.wall * 0.85 }, { ...empty(), lines: seams(R, y0, y1, Infinity, opening).slice(1) }];
    // Jacket: a second wall around the shell, closed at the top against it: its highest point is the stated height.
    const tj = v.wall * 0.8, Rj = R + v.jacketSpace + tj, yj = y0 + v.jacketHeight, low = depth + v.jacketSpace + tj, slope = Math.min(v.jacketSpace, v.jacketHeight * 0.15);
    const skin = (q: number, s: number): V2[] => [...Array.from({ length: 13 }, (_, i): V2 => { const a = (i / 12) * (Math.PI / 2); return [i ? q * Math.sin(a) : 0, y0 - (low - s) * Math.cos(a)]; }), [q, yj - slope - s * 0.4], [R, yj - s]];
    const jacketWhole = shell(skin(Rj, 0), skin(Rj - tj, tj)), jacket: Mesh[] = [{ ...(cutaway ? shell(skin(Rj, 0), skin(Rj - tj, tj), opening) : jacketWhole), near: tj * 0.85 }, { ...empty(), lines: [cutaway ? ring(Rj, y0, undefined, 90, 360) : ring(Rj, y0)] }];
    // Nozzles.
    const side = (id: string, name: string, angle: number, y: number) => { const h = heading(angle); return nozzle(jacketWhole, id, name, along([0, y, 0], h, Rj + d * 0.95), h, d); };
    const above = (id: string, name: string, angle: number, size: number) => { const h = heading(angle), q = R * 0.64; return nozzle(whole, id, name, [h[0] * q, y1 + depth + size * 0.55, h[2] * q], [0, 1, 0], size); };
    const made = [above('feed', 'Feed nozzle', 138, d), above('vent', 'Vapour nozzle', -48, d), side('jacket-in', 'Jacket inlet', 122, y0 + v.jacketHeight * 0.3), side('jacket-out', 'Jacket outlet', -32, y0 + v.jacketHeight * 0.82), nozzle(jacketWhole, 'outlet', 'Bottom outlet', [0, y0 - low - d * 0.75, 0], [0, -1, 0], d, v.wall * 0.85)];
    // Agitator: a disc turbine on its shaft.
    const yi = y0 + v.impellerHeight, ri = v.impeller / 2, s = v.shaft / 2, blade = v.impeller / 5, thin = Math.max(v.impeller * 0.02, 0.002), topY = y1 + depth, hub = s * 1.7;
    const blades = Array.from({ length: 6 }, (_, i) => { const h = heading(60 * i + 15), mid = ri - v.impeller / 8; return box([h[0] * mid, yi, h[2] * mid], [v.impeller / 8, blade / 2, thin / 2], h, [0, 1, 0]); });
    const agitator: Part = { id: 'agitator', name: 'Shaft and impeller', tone: 'drive', meshes: [cylinder(s, yi + blade * 0.3, topY + d, { steps: 28 }), revolve([[0, yi - blade * 0.3], [hub, yi - blade * 0.3], [hub, yi + blade * 0.3], [0, yi + blade * 0.3]], { steps: 32 }), cylinder(v.impeller * 0.36, yi - thin / 2, yi + thin / 2), ...blades] };
    // Drive: mounting flange, stand, gear box and motor, in proportion to the vessel.
    const u = driveSize(R), mount = nozzle(whole, 'drive-mount', 'Drive mounting', [0, topY + u * 0.45, 0], [0, 1, 0], u * 1.5), f = topY + u * 0.45, ribs = Array.from({ length: 28 }, (_, i) => { const h = heading((360 * i) / 28), q = u * 0.92; return { points: [[h[0] * q, f + u * 2.55, h[2] * q], [h[0] * q, f + u * 4.05, h[2] * q]] as V3[], normals: h, size: u * 0.2 }; });
    const drive: Part = { id: 'drive', name: 'Gear box and motor', tone: 'drive', meshes: [
      { ...revolve([[0, f], [u * 1.2, f], [u * 1.2, f + u * 0.16], [u * 0.78, f + u * 0.16], [u * 0.62, f + u * 1.1], [u * 1.05, f + u * 1.1], [u * 1.05, f + u * 2.05], [u * 0.85, f + u * 2.25], [u * 1.12, f + u * 2.25], [u * 1.12, f + u * 2.4], [u * 0.92, f + u * 2.4], [u * 0.92, f + u * 4.15], [u * 1, f + u * 4.15], [u * 1, f + u * 4.65], [u * 0.8, f + u * 4.85], [0, f + u * 4.85]], { steps: 48 }), lines: ribs }, box([0, f + u * 3.3, u * 1.12], [u * 0.36, u * 0.36, u * 0.24])] };
    const baffles: Mesh[] = Array.from({ length: v.baffles }, (_, i) => 110 + (360 * i) / v.baffles).filter((a) => !cutaway || a % 360 >= QUARTER.to).map((a) => { const h = heading(a), w = cross(h, [0, 1, 0]), k = Math.max(v.baffleWidth * 0.06, v.diameter * 0.002), edge = Ri - 0.0005 - k * 0.022; // Inside the flat faces that draw the round wall.
      return { ...plate([[edge - v.baffleWidth, y0], [edge, y0], [edge, y1 - v.height * 0.06], [edge - v.baffleWidth, y1 - v.height * 0.06]], [-w[0] * k / 2, 0, -w[2] * k / 2], h, [0, 1, 0], [w[0] * k, 0, w[2] * k]), near: v.wall * 0.85 }; });
    const leg = Math.min(Rj * 0.14, 0.4), out = Rj + leg, dimensions: Dimension[] = [
      height('height', 'Shell height between tangent lines', y0, y1, R, 'right', 0, out - R + d * 0.4), height('legs', 'Height of the lower tangent line', 0, y0, R, 'right', 0, out - R + d * 0.4),
      height('jacketHeight', 'Jacket height', y0, yj, R, 'left', 0, Rj - R + leg + d * 1.5), ...(cutaway ? [height('impellerHeight', 'Impeller height', y0, yi, Rj, 'left', 1, leg + d * 1.5)] : []),
      across('diameter', 'Shell outside diameter', v.diameter, 0, leg + Rj - R), ...(cutaway ? [{ id: 'impeller', name: 'Impeller diameter', value: v.impeller, kind: 'leader-diameter' as const, center: [0, yi, 0] as V3, normal: [0, 1, 0] as V3, towards: [heading(75), heading(15), heading(45), heading(-15)], reach: 0, seenFrom: heading(45) }] : []),
      { id: 'nozzle', name: 'Nozzle outside diameter', value: d, kind: 'leader-diameter', center: made[1].nozzle.position, normal: [0, 1, 0], towards: [heading(-40), heading(-10), heading(-90), heading(-130)], reach: r * (FLANGE - 1) },
    ];
    return {
      parts: [
        { id: 'shell', name: 'Shell and heads', tone: 'shell', meshes: body }, { id: 'jacket', name: 'Jacket', tone: 'jacket', meshes: jacket }, agitator, ...(baffles.length ? [{ id: 'baffles', name: 'Baffles', tone: 'internal', meshes: baffles }] : []),
        { ...mount.part, tone: 'drive' }, drive, ...made.map((m) => m.part), { id: 'legs', name: 'Legs', tone: 'support', meshes: legs(Rj, y0 + v.jacketHeight * 0.16, leg, tj * 0.85) },
      ],
      dimensions, centers: [{ from: [0, 0, 0], to: [0, f + u * 4.85, 0] }], nozzles: made.map((m) => m.nozzle),
    };
  },
};
