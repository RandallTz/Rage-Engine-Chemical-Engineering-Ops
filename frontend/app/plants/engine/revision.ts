/** Which edits change a calculation, and the edits that this module makes to a plant. */
import type { Plant, TemplateReference } from '../document/contract';
import type { PlantCalculation } from './contract';

/** Everything that the Engine reads of a plant to describe it: all but the drawing positions. */
export const describedRevision = ({ layout: _, ...rest }: Plant): string => JSON.stringify(rest);
/** Everything that decides the numbers: also without names, so that renaming or moving something keeps a result current. */
export function numericRevision(plant: Plant): string {
  const unnamed = <T extends { name: string | null }>({ name: _, ...rest }: T) => rest;
  return JSON.stringify([plant.id, plant.propertyPackage, plant.substances.map(unnamed), plant.materials.map(unnamed), plant.blocks.map(unnamed), plant.streams.map(unnamed)]);
}
/** The plant with this published unit for one equipment, or without any (null). */
export const withUnit = (plant: Plant, block: string, template: TemplateReference | null): Plant => ({ ...plant, blocks: plant.blocks.map((b) => (b.id === block && b.level === 'equipment' ? { ...b, template } : b)) });
/** The plant with every proposal accepted where no unit is chosen yet. Equipment with several possible units is left to the person. */
export function withProposedUnits(plant: Plant, calculation: PlantCalculation): Plant {
  return calculation.availability.reduce((next, row) => (row.status === 'choose' && row.proposed && !plant.blocks.find((b) => b.id === row.block)?.template ? withUnit(next, row.block, row.proposed) : next), plant);
}
