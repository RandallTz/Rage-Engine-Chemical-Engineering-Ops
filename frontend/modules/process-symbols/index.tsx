import type { ReactNode, SVGProps } from 'react';

/** Process-flow-diagram symbols as SVG, with the points where pipes touch them. Sizes and points are in pixels. */
export type AnchorPoint = { x: number; y: number; side: 'left' | 'right' | 'top' | 'bottom' };
export type ProcessSymbolDefinition = { width: number; height: number; anchors: Record<string, AnchorPoint>; body: ReactNode };
type At = [number, number];
const anchors = (points: Record<string, At>): Record<string, AnchorPoint> => Object.fromEntries(Object.entries(points).map(([key, [x, y]]) => [key, { x, y, side: key.startsWith('left') ? 'left' : key.startsWith('right') ? 'right' : key === 'top' ? 'top' : 'bottom' } as AnchorPoint]));
const define = (width: number, height: number, points: Record<string, At>, body: ReactNode): ProcessSymbolDefinition => ({ width, height, anchors: anchors(points), body });

const shell = { fill: 'var(--symbol-fill, none)' };
const thin = { strokeWidth: 1.1, opacity: 0.75 };
const hot = { stroke: 'var(--symbol-hot, currentColor)' }, cold = { stroke: 'var(--symbol-cold, currentColor)' };
const zigzag = 'M6 24H14L20 14L28 34L34 24H42';
const packing = (x: number, y: number, w: number, h: number) => <path {...thin} d={`M${x} ${y}h${w}M${x} ${y + h}h${w}M${x} ${y}l${w} ${h}M${x + w} ${y}l${-w} ${h}`} />;
const impeller = <path d="M30 4V46M20 46H40M20 42V50M40 42V50" />;

export const PROCESS_SYMBOLS = {
  mixer: define(56, 56, { left: [6, 28], leftTop: [6, 14], leftBottom: [6, 42], right: [50, 28], top: [28, 16], bottom: [28, 40] }, <path {...shell} d="M6 4L50 28L6 52Z" />),
  splitter: define(56, 56, { left: [6, 28], rightTop: [50, 14], right: [50, 28], rightBottom: [50, 42], top: [28, 16], bottom: [28, 40] }, <path {...shell} d="M50 4L6 28L50 52Z" />),
  tank: define(60, 60, { left: [6, 44], right: [54, 44], top: [30, 8], bottom: [30, 54] }, <><path {...shell} d="M6 14Q30 2 54 14V54H6Z" /><path {...thin} d="M6 14H54M6 28H54" /></>),
  pump: define(48, 50, { left: [6, 24], right: [42, 24], top: [24, 6], bottom: [24, 47] }, <><path d="M14 39L9 47H39L34 39" /><circle {...shell} cx="24" cy="24" r="18" /><path d="M24 6L42 24L24 42" /></>),
  valve: define(48, 32, { left: [4, 16], right: [44, 16], top: [24, 16], bottom: [24, 16] }, <path {...shell} d="M4 5V27L44 5V27Z" />),
  compressor: define(56, 56, { left: [6, 28], right: [50, 28], top: [28, 12], bottom: [28, 44] }, <><path {...shell} d="M6 6L50 18V38L6 50Z" /><path {...thin} d="M14 28H38M32 23L38 28L32 33" /></>),
  turbine: define(56, 56, { left: [6, 28], right: [50, 28], top: [28, 12], bottom: [28, 44] }, <><path {...shell} d="M6 18L50 6V50L6 38Z" /><path {...thin} d="M14 28H38M32 23L38 28L32 33" /></>),
  heater: define(48, 48, { left: [6, 24], right: [42, 24], top: [24, 6], bottom: [24, 42] }, <><circle {...shell} cx="24" cy="24" r="18" /><path {...hot} d={zigzag} /></>),
  cooler: define(48, 48, { left: [6, 24], right: [42, 24], top: [24, 6], bottom: [24, 42] }, <><circle {...shell} cx="24" cy="24" r="18" /><path {...cold} d={zigzag} /></>),
  heat_exchanger: define(68, 52, { left: [5, 26], right: [63, 26], top: [34, 8], bottom: [34, 44] }, <><rect {...shell} x="5" y="8" width="58" height="36" rx="8" /><path {...cold} d="M5 26H14L20 18L29 34L38 18L47 34L53 26H63" /><path {...hot} {...thin} d="M34 8V14M34 38V44" /></>),
  condenser: define(68, 48, { left: [5, 24], right: [63, 24], top: [34, 7], bottom: [34, 41] }, <><rect {...shell} x="5" y="7" width="58" height="34" rx="17" /><path {...cold} d="M34 7V13H18V20H50V27H18V34H34V41" /></>),
  reboiler: define(76, 52, { left: [5, 34], top: [48, 8], right: [71, 28], bottom: [32, 44] }, <><path {...shell} d="M5 44V26H16L30 8H60Q71 8 71 26Q71 44 60 44Z" /><path {...hot} d="M5 32H42Q47 32 47 35.5T42 39H5" /><path {...thin} d="M18 24H70" /></>),
  cooker: define(60, 72, { left: [10, 36], right: [50, 36], top: [30, 8], bottom: [30, 66] }, <><path {...hot} d="M5 30V52Q5 66 18 66H42Q55 66 55 52V30" /><path {...shell} d="M10 18Q30 2 50 18V50Q50 60 40 60H20Q10 60 10 50Z" /><path {...thin} d="M10 26H50" /><path {...hot} {...thin} d="M22 52Q18 46 22 42T22 33M30 52Q26 46 30 42T30 33M38 52Q34 46 38 42T38 33" /></>),
  washer: define(68, 56, { left: [9, 28], right: [59, 28], top: [34, 4], bottom: [34, 50] }, <><path {...shell} d="M6 20H62L52 50H16Z" /><path d="M20 10H48M34 4V10" /><path {...cold} {...thin} d="M24 13V17M34 13V17M44 13V17M13 32Q20 28 27 32T41 32T55 32" /></>),
  mill: define(60, 56, { left: [14, 11], right: [54, 35], top: [30, 5], bottom: [30, 50] }, <><path {...shell} d="M10 5H50L38 21H22Z" /><circle {...shell} cx="18" cy="35" r="11" /><circle {...shell} cx="42" cy="35" r="11" /><path {...thin} d="M18 28V42M11 35H25M42 28V42M35 35H49M22 52H22.5M30 54H30.5M38 52H38.5" /></>),
  stirred_reactor: define(60, 76, { left: [8, 42], right: [52, 42], top: [30, 14], bottom: [30, 70] }, <><rect {...shell} x="8" y="14" width="44" height="56" rx="13" /><rect {...shell} x="24" y="2" width="12" height="7" rx="1" /><path {...thin} d="M8 30H52" />{impeller}</>),
  batch_reactor: define(64, 76, { left: [12, 40], right: [52, 40], top: [32, 10], bottom: [32, 71] }, <><path d="M7 32V54Q7 71 24 71H40Q57 71 57 54V32" /><path {...shell} d="M12 20Q12 10 22 10H42Q52 10 52 20V54Q52 65 40 65H24Q12 65 12 54Z" /><path {...thin} d="M12 28H52M24 10V5H34V10" /><path d="M32 28V50M23 50H41" /></>),
  tubular_reactor: define(92, 38, { left: [6, 19], right: [86, 19], top: [46, 8], bottom: [46, 30] }, <><rect {...shell} x="6" y="8" width="80" height="22" rx="11" /><path {...thin} d="M20 8V30M72 8V30M20 8L33 30L46 8L59 30L72 8M20 30L33 8L46 30L59 8L72 30" /></>),
  fermenter: define(60, 80, { left: [8, 38], right: [52, 38], top: [30, 9], bottom: [30, 74] }, <><path {...shell} d="M8 18Q30 0 52 18V54L34 74H26L8 54Z" /><path {...thin} d="M8 28H52" /><g {...thin}><circle cx="22" cy="46" r="3" /><circle cx="34" cy="38" r="2.5" /><circle cx="37" cy="52" r="3.5" /><circle cx="28" cy="59" r="2" /></g></>),
  flash_drum: define(48, 76, { left: [7, 36], right: [41, 36], top: [24, 4], bottom: [24, 72] }, <><rect {...shell} x="7" y="4" width="34" height="68" rx="14" /><path {...thin} d="M7 48H41M13 54H29M13 60H25M11 14H37" /></>),
  decanter: define(92, 44, { left: [5, 20], right: [87, 16], top: [46, 6], bottom: [30, 38] }, <><rect {...shell} x="5" y="6" width="82" height="32" rx="14" /><path {...thin} d="M5 25H64M64 13V38M11 30H26M34 30H50" /></>),
  distillation_column: define(60, 128, { left: [14, 64], rightTop: [46, 20], rightBottom: [46, 108], right: [46, 64], top: [30, 4], bottom: [30, 124] }, <><rect {...shell} x="14" y="4" width="32" height="120" rx="14" /><path {...thin} d="M14 28H38M22 38H46M14 48H38M22 58H46M14 70H38M22 80H46M14 90H38M22 100H46" /></>),
  packed_column: define(56, 112, { leftTop: [12, 18], leftBottom: [12, 94], rightTop: [44, 18], rightBottom: [44, 94], left: [12, 56], right: [44, 56], top: [28, 4], bottom: [28, 108] }, <><rect {...shell} x="12" y="4" width="32" height="104" rx="14" />{packing(12, 28, 32, 26)}{packing(12, 60, 32, 26)}</>),
  extractor: define(56, 112, { leftTop: [12, 18], leftBottom: [12, 94], rightTop: [44, 18], rightBottom: [44, 94], left: [12, 56], right: [44, 56], top: [28, 4], bottom: [28, 108] }, <><rect {...shell} x="12" y="4" width="32" height="104" rx="6" /><path {...thin} d="M28 4V88M20 30H36M20 44H36M20 58H36M20 72H36M20 86H36M12 37H17M39 37H44M12 51H17M39 51H44M12 65H17M39 65H44M12 79H17M39 79H44" /></>),
  evaporator: define(60, 80, { left: [10, 42], right: [50, 60], top: [30, 4], bottom: [30, 75] }, <><path {...shell} d="M10 16Q10 4 22 4H38Q50 4 50 16V62L38 75H22L10 62Z" /><path {...thin} d="M10 30H50" /><path {...hot} d="M18 36V58M24 36V58M30 36V58M36 36V58M42 36V58M16 36H44M16 58H44" /></>),
  crystallizer: define(60, 76, { left: [8, 30], right: [52, 30], top: [30, 10], bottom: [30, 70] }, <><path {...shell} d="M8 12H52V44L34 70H26L8 44Z" /><path {...thin} d="M8 22H52M22 32L26 37L22 42L18 37ZM36 30L41 36L36 42L31 36ZM29 46L33 51L29 56L25 51Z" /></>),
  dryer: define(96, 48, { left: [6, 24], right: [90, 24], top: [70, 8], bottom: [26, 40] }, <><rect {...shell} x="6" y="8" width="84" height="32" rx="4" /><path {...thin} d="M24 8V40M30 8V40M66 8V40M72 8V40" /><path {...hot} {...thin} d="M39 32Q35 27 39 23T39 15M48 32Q44 27 48 23T48 15M57 32Q53 27 57 23T57 15" /></>),
  filter: define(56, 56, { left: [6, 24], right: [50, 32], top: [28, 6], bottom: [20, 50] }, <><rect {...shell} x="6" y="6" width="44" height="44" rx="3" /><path strokeDasharray="4 3" d="M34 6V50" /><path {...thin} d="M24 12L28 16L24 20M24 24L28 28L24 32M24 36L28 40L24 44" /></>),
  membrane: define(68, 48, { left: [5, 16], right: [63, 16], top: [34, 6], bottom: [34, 42] }, <><rect {...shell} x="5" y="6" width="58" height="36" rx="3" /><path strokeDasharray="5 3" d="M5 26H63" /><path {...thin} d="M20 20V34M17 31L20 34L23 31M34 20V34M31 31L34 34L37 31M48 20V34M45 31L48 34L51 31" /></>),
  cyclone: define(48, 76, { left: [7, 18], right: [41, 18], top: [24, 3], bottom: [24, 72] }, <><path {...shell} d="M7 10H41V34L27 72H21L7 34Z" /><path d="M18 3V26H30V3" /><path {...thin} d="M11 38Q24 44 36 38M15 50Q24 55 32 50" /></>),
  preparation: define(28, 28, {}, <><path d="M4 5H24L17 14V22L11 24V14Z" /><path {...thin} d="M8 9H20" /></>),
  reaction: define(28, 28, {}, <><path d="M14 3L23.5 8.5V19.5L14 25L4.5 19.5V8.5Z" /><circle cx="14" cy="14" r="4" /></>),
  separation: define(28, 28, {}, <path d="M3 14H11L18 6H25M11 14L18 22H25M21 2.5L25 6L21 9.5M21 18.5L25 22L21 25.5" />),
  finishing: define(28, 28, {}, <><path d="M10 3H18V9L21 13V25H7V13L10 9Z" /><path d="M11 18.5L13.3 21L17.5 16" /></>),
  raw_material: define(28, 28, {}, <path d="M3 8H17L25 14L17 20H3Z" />),
  product: define(28, 28, {}, <path d="M3 8H25V20H3L9 14Z" />),
} satisfies Record<string, ProcessSymbolDefinition>;
export type ProcessSymbolName = keyof typeof PROCESS_SYMBOLS;

/** Drawn at its own size, or scaled to fit `fit` pixels. The colour is the current text colour. */
export function ProcessSymbol({ name, fit, ...rest }: { name: ProcessSymbolName; fit?: number } & Omit<SVGProps<SVGSVGElement>, 'name'>) {
  const { width, height, body } = PROCESS_SYMBOLS[name], scale = fit ? fit / Math.max(width, height) : 1;
  return (
    <svg width={width * scale} height={height * scale} viewBox={`0 0 ${width} ${height}`} fill="none" stroke="currentColor" strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" aria-hidden="true" {...rest}>
      {body}
    </svg>
  );
}
