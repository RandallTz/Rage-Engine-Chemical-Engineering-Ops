/** The calculated streams and equipment as a text table (CSV) for a spreadsheet, in the units shown and with every digit.
 *  A spreadsheet reads it with the settings of its computer: where decimals have a comma, columns are separated by semicolons. */
import type { Plant } from '../document/contract';
import type { PlantResult } from './contract';
import type { DisplayUnits, Measure } from './displayUnits';
import { calculatedAs } from './study';

export type Decimal = '.' | ',';
/** A name that starts like a formula would be run by a spreadsheet, so it gets an apostrophe. */
export const cell = (value: string | number | null, decimal: Decimal = '.'): string => {
  if (value === null) return '';
  if (typeof value === 'number') return String(value).replace('.', decimal);
  const text = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return /[",;\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
};
export function resultCsv(plant: Plant, result: PlantResult, units: DisplayUnits, decimal: Decimal = '.'): string {
  const block = (id: string | null) => plant.blocks.find((b) => b.id === id)?.name, material = (id: string | null) => plant.materials.find((m) => m.id === id)?.name, name = (label: string, m: Measure) => `${label}${units.unit(m) && ` (${units.unit(m)})`}`;
  const show = (m: Measure, v: number | null) => (v === null ? null : units.show(m, v)), end = (e: PlantResult['streams'][number]['from']) => block(e.block) ?? material(e.material) ?? 'outside';
  const rows: (string | number | null)[][] = [
    ['Plant', plant.name], [],
    ['Stream', 'From', 'To', name('Mass flow', 'massFlow'), name('Molar flow', 'molarFlow'), name('Temperature', 'temperature'), name('Pressure', 'pressure'), 'Phase', 'Vapour fraction', ...plant.substances.flatMap((s) => [`${s.name}, mass fraction`, `${s.name}, mole fraction`])],
    ...result.streams.map((s) => [plant.streams.find((x) => x.id === s.id)?.name ?? s.name, end(s.from), end(s.to), show('massFlow', s.massFlow), show('molarFlow', s.molarFlow), show('temperature', s.temperature), show('pressure', s.pressure), s.phase, s.vapourFraction,
      ...plant.substances.flatMap((x) => { const share = s.substances.find((y) => y.substance === x.id); return [share?.massFraction ?? null, share?.moleFraction ?? null]; })]), [],
    ['Equipment', 'Calculated as', name('Heat received', 'heat'), name('Temperature', 'temperature'), name('Liquid volume', 'volume')],
    ...result.equipment.map((e) => [block(e.block) ?? e.block, calculatedAs(plant.blocks, e), show('heat', e.heat), show('temperature', e.temperature), show('volume', e.liquidVolume)]),
    ...result.equipment.flatMap((e): (string | number | null)[][] => (!e.column ? [] : [[], [`Stages of ${block(e.block) ?? e.block}, from the top`, name('Temperature', 'temperature'), name('Liquid', 'massFlow'), name('Vapour', 'massFlow'), ...plant.substances.flatMap((s) => [`${s.name}, mole fraction in the liquid`, `${s.name}, mole fraction in the vapour`])],
      ...e.column.stages.map((row) => [row.stage, show('temperature', row.temperature), show('massFlow', row.liquid.massFlow), show('massFlow', row.vapour.massFlow), ...plant.substances.flatMap((s) => [row.liquid, row.vapour].map((v) => v.substances.find((x) => x.substance === s.id)?.moleFraction ?? null))])])),
  ];
  // The mark at the start tells spreadsheets that the text is UTF-8.
  return `\uFEFF${rows.map((r) => r.map((v) => cell(v, decimal)).join(decimal === ',' ? ';' : ',')).join('\r\n')}\r\n`;
}
