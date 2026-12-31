/** Finished plants that a person can open as a copy of their own. They are drawn with the same operations as any other plant,
 *  and hold only what a person would write: nothing calculated, and no published unit, which the Engine proposes when one is opened. */
import type { Plant, Quantity } from './document/contract';
import { addBlock, addMaterial, addSubstance, emptyPlant, setPackage, updateBlock, updateMaterial, type Point } from './document/edit';
import { connectWhole, type Spot } from './document/whole';

export type PlantTemplate = { id: string; name: string; summary: string; build: (id: string) => Plant };
const q = (text: string, unit: string): Quantity => ({ text, unit });

/** Ethanol and water: a mixer, a heater, a flash drum and a splitter that returns half of the liquid. */
function ethanolWater(id: string): Plant {
  let p = emptyPlant(id, ETHANOL);
  const block = (parent: string | null, kind: string, at: Point) => { const made = addBlock(p, parent, kind, at); p = made.plant; return made.id; };
  const join = (from: Spot, to: Spot) => { p = connectWhole(p, from, to).plant; }, port = (b: string, name: string): Spot => ({ block: b, port: name });
  p = addSubstance(addSubstance(p, 'Ethanol', '64-17-5'), 'Water', '7732-18-5'); p = setPackage(p, { id: 'unifac-dortmund-public', version: '1' });
  const [ethanol, water] = p.substances.map((s) => s.id), material = (role: 'raw_material' | 'product', at: Point, change: Record<string, unknown>) => { const made = addMaterial(p, role, at); p = updateMaterial(made.plant, made.id, change); return { material: made.id }; };
  const feed = material('raw_material', [0, 180], { name: 'Feed', state: 'liquid', composition: { basis: 'mole', fractions: { [ethanol]: q('30', 'percent'), [water]: q('70', 'percent') } }, temperature: q('45', 'degC'), pressure: q('1.01325', 'bar'), amount: q('1800', 'kg/h') });
  const spirit = material('product', [860, 90], { name: 'Rich vapour' }), rest = material('product', [860, 270], { name: 'Lean liquid' });

  const preparation = block(null, 'preparation', [260, 120]), separation = block(null, 'separation', [560, 120]);
  const mixing = block(preparation, 'mixing', [230, 160]), heating = block(preparation, 'heating', [530, 160]), flash = block(separation, 'flash', [230, 160]), splitting = block(separation, 'splitting', [530, 240]);
  const mixer = block(mixing, 'mixer', [230, 170]), heater = block(heating, 'heater', [230, 170]), drum = block(flash, 'flash_drum', [230, 150]), splitter = block(splitting, 'splitter', [230, 170]);
  p = updateBlock(p, heater, { conditions: { temperature: q('75', 'degC') } }); p = updateBlock(p, drum, { conditions: { duty: q('200', 'kW'), pressure: q('1.01325', 'bar') } }); p = updateBlock(p, splitter, { conditions: { split_fraction: q('0.5', '1') } });
  join(feed, port(mixer, 'inlet1')); join(port(mixer, 'outlet'), port(heater, 'inlet')); join(port(heater, 'outlet'), port(drum, 'feed')); join(port(drum, 'vapour'), spirit);
  join(port(drum, 'liquid'), port(splitter, 'inlet')); join(port(splitter, 'outlet1'), rest); join(port(splitter, 'outlet2'), port(mixer, 'inlet2'));
  return p;
}
const ETHANOL = 'Ethanol and water';
export const TEMPLATES: readonly PlantTemplate[] = [{ id: 'ethanol-water', name: ETHANOL, summary: 'A flash drum separates a mixture of ethanol and water. Half of the liquid returns to the start. Its numbers are an example, not a design.', build: ethanolWater }];
