/** Closed vocabularies of the plant document (`rage.plant` v1): purposes, operations, equipment and quantities.
 *
 * Nothing here is a model. An equipment kind only names the ports a drawing needs; its equations come from a
 * published Engine template. `backend/plant_units.py` says which kinds have one and what each condition gives to it.
 */

/** A quantity is defined by its dimension. `magnitudes` are names published by the units service (core/unidades);
 *  `suggested` are spellings offered in the form. Any other unit with an accepted dimension is valid. */
export const QUANTITIES = {
  temperature: { label: 'Temperature', magnitudes: ['temperatura'], suggested: ['degC', 'K', 'degF'] },
  pressure: { label: 'Pressure', magnitudes: ['presion'], suggested: ['bar', 'kPa', 'Pa', 'atm', 'psi'] },
  amount: { label: 'Amount', magnitudes: ['caudal_masico', 'caudal_molar', 'masa', 'cantidad'], suggested: ['kg/h', 't/day', 'kmol/h', 'mol/s', 'kg'] },
  length: { label: 'Size', magnitudes: ['longitud'], suggested: ['mm', 'cm', 'um', 'm'] },
  fraction: { label: 'Fraction', magnitudes: ['adimensional'], suggested: ['1', 'percent'] },
  energy_use: { label: 'Energy use', magnitudes: ['energia_especifica', 'potencia'], suggested: ['kWh/t', 'kJ/kg', 'kW'] },
  power: { label: 'Power', magnitudes: ['potencia'], suggested: ['kW', 'W', 'MW'] },
  volume: { label: 'Volume', magnitudes: ['volumen'], suggested: ['m3', 'L'] },
  area: { label: 'Area', magnitudes: ['area'], suggested: ['m2'] },
  heat_transfer: { label: 'Heat transfer', magnitudes: ['conductancia_termica'], suggested: ['W/K', 'kW/K'] },
  time: { label: 'Time', magnitudes: ['tiempo'], suggested: ['h', 'min', 's', 'day'] },
  number: { label: 'Number', magnitudes: ['adimensional'], suggested: ['1'] },
  mass_flow: { label: 'Mass flow', magnitudes: ['caudal_masico'], suggested: ['kg/h', 't/day', 'kg/s'] },
} as const satisfies Record<string, { label: string; magnitudes: readonly string[]; suggested: readonly string[] }>;
export type QuantityId = keyof typeof QUANTITIES;

export const CONDITIONS = {
  temperature: { label: 'Temperature', quantity: 'temperature' },
  pressure: { label: 'Pressure', quantity: 'pressure' },
  pressure_drop: { label: 'Pressure drop', quantity: 'pressure' },
  outlet_pressure: { label: 'Outlet pressure', quantity: 'pressure' },
  duty: { label: 'Heat duty', quantity: 'power' },
  power: { label: 'Shaft power', quantity: 'power' },
  volume: { label: 'Volume', quantity: 'volume' },
  area: { label: 'Area', quantity: 'area' },
  split_fraction: { label: 'Fraction to outlet 2', quantity: 'fraction' },
  cross_section: { label: 'Vessel cross-section', quantity: 'area' },
  jacket_temperature: { label: 'Jacket temperature', quantity: 'temperature' },
  heat_transfer: { label: 'Jacket heat transfer (UA)', quantity: 'heat_transfer' },
  time: { label: 'Time', quantity: 'time' },
  outlet_size: { label: 'Outlet piece size', quantity: 'length' },
  stages: { label: 'Stages, with the reboiler', quantity: 'number' },
  feed_stage: { label: 'Feed stage, from the top', quantity: 'number' },
  reflux_ratio: { label: 'Reflux ratio', quantity: 'number' },
  distillate_flow: { label: 'Distillate flow rate', quantity: 'mass_flow' },
  distillate_purity: { label: 'Distillate purity, in moles', quantity: 'fraction' },
} as const satisfies Record<string, { label: string; quantity: QuantityId }>;
export type ConditionId = keyof typeof CONDITIONS;

export const PURPOSES = {
  preparation: { label: 'Preparation', hint: 'Bring the raw material to the state the process needs: clean it, cut it, mix it, heat it.' },
  reaction: { label: 'Reaction', hint: 'Turn the prepared material into the substances wanted.' },
  separation: { label: 'Separation', hint: 'Take the product apart from everything else.' },
  finishing: { label: 'Finishing', hint: 'Give the product its final composition and condition.' },
} as const;
export type PurposeId = keyof typeof PURPOSES;

export type PortKind = 'material' | 'heat' | 'work';
/** Heat and work ports are drawn with a direction (positive into the unit for `in`); the Engine's port has none. */
export type Port = { id: string; label: string; direction: 'in' | 'out'; kind: PortKind; required: boolean; anchor: string; /** The Engine refuses it, so it is offered only where a kept plant already uses it. */ closed?: true };
const material = (id: string, label: string, direction: 'in' | 'out', anchor: string, required = true): Port => ({ id, label, direction, kind: 'material', required, anchor });
const energy = (id: 'heat' | 'work', label: string, direction: 'in' | 'out', anchor: string): Port => ({ id, label, direction, kind: id, required: false, anchor });
const through = (inlet = 'Inlet', outlet = 'Outlet'): Port[] => [material('inlet', inlet, 'in', 'left'), material('outlet', outlet, 'out', 'right')];

/** `tag` is the letter of the equipment name (P-101); `symbol` is a name of the process-symbols module. */
export const EQUIPMENT = {
  mixer: { label: 'Mixer', tag: 'M', symbol: 'mixer', ports: [material('inlet1', 'Inlet 1', 'in', 'leftTop', false), material('inlet2', 'Inlet 2', 'in', 'leftBottom', false), material('inlet3', 'Inlet 3', 'in', 'left', false), material('outlet', 'Outlet', 'out', 'right')], conditions: ['pressure', 'cross_section'] },
  splitter: { label: 'Splitter', tag: 'X', symbol: 'splitter', ports: [material('inlet', 'Inlet', 'in', 'left'), material('outlet1', 'Outlet 1', 'out', 'rightTop'), material('outlet2', 'Outlet 2', 'out', 'rightBottom'), { ...material('outlet3', 'Outlet 3', 'out', 'right', false), closed: true }], conditions: ['split_fraction', 'pressure', 'cross_section'] },
  tank: { label: 'Storage tank', tag: 'TK', symbol: 'tank', ports: through(), conditions: ['temperature', 'volume', 'time'] },
  pump: { label: 'Pump', tag: 'P', symbol: 'pump', ports: [...through('Suction', 'Discharge'), energy('work', 'Shaft work', 'in', 'bottom')], conditions: ['outlet_pressure', 'power'] },
  valve: { label: 'Valve', tag: 'V', symbol: 'valve', ports: through(), conditions: ['outlet_pressure', 'pressure_drop'] },
  compressor: { label: 'Compressor', tag: 'K', symbol: 'compressor', ports: [...through('Suction', 'Discharge'), energy('work', 'Shaft work', 'in', 'bottom')], conditions: ['outlet_pressure', 'power'] },
  turbine: { label: 'Turbine', tag: 'KT', symbol: 'turbine', ports: [...through(), energy('work', 'Shaft work', 'out', 'bottom')], conditions: ['outlet_pressure', 'power'] },
  heater: { label: 'Heater', tag: 'H', symbol: 'heater', ports: [...through(), energy('heat', 'Heat supplied', 'in', 'bottom')], conditions: ['temperature', 'duty', 'pressure', 'cross_section', 'pressure_drop'] },
  cooler: { label: 'Cooler', tag: 'C', symbol: 'cooler', ports: [...through(), energy('heat', 'Heat removed', 'out', 'bottom')], conditions: ['temperature', 'duty', 'pressure_drop'] },
  heat_exchanger: { label: 'Heat exchanger', tag: 'E', symbol: 'heat_exchanger', ports: [material('hot_in', 'Hot inlet', 'in', 'top'), material('hot_out', 'Hot outlet', 'out', 'bottom'), material('cold_in', 'Cold inlet', 'in', 'left'), material('cold_out', 'Cold outlet', 'out', 'right')], conditions: ['area', 'duty'] },
  condenser: { label: 'Condenser', tag: 'E', symbol: 'condenser', ports: [...through('Vapour', 'Condensate'), energy('heat', 'Heat removed', 'out', 'top')], conditions: ['temperature', 'pressure', 'duty'] },
  reboiler: { label: 'Reboiler', tag: 'E', symbol: 'reboiler', ports: [material('inlet', 'Liquid', 'in', 'left'), material('vapour', 'Vapour', 'out', 'top'), material('liquid', 'Bottoms', 'out', 'right'), energy('heat', 'Heat supplied', 'in', 'bottom')], conditions: ['pressure', 'duty'] },
  cooker: { label: 'Cooker', tag: 'CK', symbol: 'cooker', ports: [...through(), energy('heat', 'Heat supplied', 'in', 'bottom')], conditions: ['temperature', 'duty', 'pressure', 'cross_section', 'time', 'volume'] },
  washer: { label: 'Washer', tag: 'W', symbol: 'washer', ports: [material('solid_in', 'Solid', 'in', 'left'), material('water_in', 'Water', 'in', 'top'), material('solid_out', 'Clean solid', 'out', 'right'), material('water_out', 'Used water', 'out', 'bottom')], conditions: ['temperature', 'time'] },
  mill: { label: 'Mill', tag: 'ML', symbol: 'mill', ports: [...through('Solid', 'Ground solid'), energy('work', 'Drive power', 'in', 'bottom')], conditions: ['outlet_size', 'power'] },
  stirred_reactor: { label: 'Stirred reactor', tag: 'R', symbol: 'stirred_reactor', ports: [...through('Feed', 'Product'), energy('heat', 'Heat supplied', 'in', 'bottom')], conditions: ['jacket_temperature', 'heat_transfer', 'pressure', 'cross_section', 'temperature', 'volume', 'duty'] },
  batch_reactor: { label: 'Batch reactor', tag: 'R', symbol: 'batch_reactor', ports: [...through('Charge', 'Discharge'), energy('heat', 'Heat supplied', 'in', 'bottom')], conditions: ['temperature', 'pressure', 'volume', 'time'] },
  tubular_reactor: { label: 'Tubular reactor', tag: 'R', symbol: 'tubular_reactor', ports: [...through('Feed', 'Product'), energy('heat', 'Heat supplied', 'in', 'bottom')], conditions: ['temperature', 'pressure', 'volume'] },
  fermenter: { label: 'Fermenter', tag: 'F', symbol: 'fermenter', ports: [material('inlet', 'Mash', 'in', 'left'), material('outlet', 'Fermented liquid', 'out', 'right'), material('gas', 'Gas', 'out', 'top'), energy('heat', 'Heat removed', 'out', 'bottom')], conditions: ['temperature', 'pressure', 'duty', 'cross_section', 'volume', 'time'] },
  flash_drum: { label: 'Flash drum', tag: 'D', symbol: 'flash_drum', ports: [material('feed', 'Feed', 'in', 'left'), material('vapour', 'Vapour', 'out', 'top'), material('liquid', 'Liquid', 'out', 'bottom')], conditions: ['temperature', 'pressure', 'duty', 'cross_section'] },
  decanter: { label: 'Decanter', tag: 'D', symbol: 'decanter', ports: [material('feed', 'Feed', 'in', 'left'), material('light', 'Light liquid', 'out', 'right'), material('heavy', 'Heavy liquid', 'out', 'bottom')], conditions: ['temperature', 'time'] },
  distillation_column: { label: 'Distillation column', tag: 'T', symbol: 'distillation_column', ports: [material('feed', 'Feed', 'in', 'left'), material('distillate', 'Distillate', 'out', 'rightTop'), material('bottoms', 'Bottoms', 'out', 'rightBottom')], conditions: ['stages', 'feed_stage', 'reflux_ratio', 'distillate_flow', 'distillate_purity', 'duty', 'pressure'] },
  absorber: { label: 'Absorber', tag: 'T', symbol: 'packed_column', ports: [material('gas_in', 'Gas inlet', 'in', 'leftBottom'), material('liquid_in', 'Solvent', 'in', 'leftTop'), material('gas_out', 'Clean gas', 'out', 'rightTop'), material('liquid_out', 'Rich solvent', 'out', 'rightBottom')], conditions: ['temperature', 'pressure'] },
  stripper: { label: 'Stripper', tag: 'T', symbol: 'packed_column', ports: [material('liquid_in', 'Liquid', 'in', 'leftTop'), material('gas_in', 'Stripping gas', 'in', 'leftBottom'), material('gas_out', 'Loaded gas', 'out', 'rightTop'), material('liquid_out', 'Stripped liquid', 'out', 'rightBottom')], conditions: ['temperature', 'pressure'] },
  extractor: { label: 'Extractor', tag: 'T', symbol: 'extractor', ports: [material('feed', 'Feed', 'in', 'leftTop'), material('solvent', 'Solvent', 'in', 'leftBottom'), material('extract', 'Extract', 'out', 'rightTop'), material('raffinate', 'Raffinate', 'out', 'rightBottom')], conditions: ['temperature'] },
  evaporator: { label: 'Evaporator', tag: 'EV', symbol: 'evaporator', ports: [material('feed', 'Feed', 'in', 'left'), material('vapour', 'Vapour', 'out', 'top'), material('concentrate', 'Concentrate', 'out', 'right'), energy('heat', 'Heat supplied', 'in', 'bottom')], conditions: ['pressure', 'duty', 'area'] },
  crystallizer: { label: 'Crystallizer', tag: 'CR', symbol: 'crystallizer', ports: [...through('Solution', 'Slurry'), energy('heat', 'Heat removed', 'out', 'bottom')], conditions: ['temperature', 'time', 'volume'] },
  dryer: { label: 'Dryer', tag: 'DR', symbol: 'dryer', ports: [material('solid_in', 'Wet solid', 'in', 'left'), material('gas_in', 'Drying gas', 'in', 'bottom'), material('solid_out', 'Dry solid', 'out', 'right'), material('gas_out', 'Humid gas', 'out', 'top')], conditions: ['temperature', 'time'] },
  filter: { label: 'Filter', tag: 'FL', symbol: 'filter', ports: [material('feed', 'Feed', 'in', 'left'), material('filtrate', 'Filtrate', 'out', 'right'), material('solids', 'Solids', 'out', 'bottom')], conditions: ['area', 'pressure_drop'] },
  membrane: { label: 'Membrane', tag: 'MB', symbol: 'membrane', ports: [material('feed', 'Feed', 'in', 'left'), material('retentate', 'Retentate', 'out', 'right'), material('permeate', 'Permeate', 'out', 'bottom')], conditions: ['area', 'pressure_drop', 'temperature'] },
  cyclone: { label: 'Cyclone', tag: 'CY', symbol: 'cyclone', ports: [material('feed', 'Feed', 'in', 'left'), material('gas', 'Gas', 'out', 'top'), material('solids', 'Solids', 'out', 'bottom')], conditions: ['pressure_drop'] },
} as const satisfies Record<string, { label: string; tag: string; symbol: string; ports: Port[]; conditions: ConditionId[] }>;
export type EquipmentId = keyof typeof EQUIPMENT;
/** Equipment that takes one of the two: Python finds the heat duty of a wanted outlet temperature. */
export const DUTY_OR_TEMPERATURE: readonly string[] = ['heater', 'cooker', 'flash_drum'] satisfies EquipmentId[];
/** A mixer joins two or three streams, by any of its inlets. */
export const LEAST_MIXED = 2;

/** `purposes` and `equipment` order the palette; they never forbid a choice. */
export const OPERATIONS = {
  washing: { label: 'Washing', purposes: ['preparation'], equipment: ['washer', 'filter', 'tank'], conditions: ['temperature', 'time'] },
  size_reduction: { label: 'Size reduction', purposes: ['preparation'], equipment: ['mill'], conditions: ['outlet_size', 'power'] },
  mixing: { label: 'Mixing', purposes: ['preparation', 'finishing'], equipment: ['mixer', 'tank'], conditions: ['temperature', 'pressure'] },
  splitting: { label: 'Splitting', purposes: ['separation', 'finishing'], equipment: ['splitter'], conditions: [] },
  cooking: { label: 'Cooking', purposes: ['preparation'], equipment: ['cooker', 'heater'], conditions: ['temperature', 'pressure', 'time'] },
  heating: { label: 'Heating', purposes: ['preparation', 'finishing'], equipment: ['heater', 'heat_exchanger'], conditions: ['temperature', 'duty'] },
  cooling: { label: 'Cooling', purposes: ['preparation', 'finishing'], equipment: ['cooler', 'heat_exchanger', 'condenser'], conditions: ['temperature', 'duty'] },
  pressure_change: { label: 'Pressure change', purposes: ['preparation', 'finishing'], equipment: ['pump', 'valve', 'compressor', 'turbine'], conditions: ['outlet_pressure', 'power'] },
  chemical_reaction: { label: 'Chemical reaction', purposes: ['reaction'], equipment: ['stirred_reactor', 'tubular_reactor', 'batch_reactor'], conditions: ['temperature', 'pressure', 'time'] },
  fermentation: { label: 'Fermentation', purposes: ['reaction'], equipment: ['fermenter', 'batch_reactor', 'cooler'], conditions: ['temperature', 'time'] },
  flash: { label: 'Flash separation', purposes: ['separation'], equipment: ['flash_drum', 'heater', 'valve'], conditions: ['temperature', 'pressure'] },
  distillation: { label: 'Distillation', purposes: ['separation'], equipment: ['distillation_column', 'condenser', 'reboiler', 'heat_exchanger'], conditions: ['pressure'] },
  absorption: { label: 'Absorption', purposes: ['separation'], equipment: ['absorber', 'stripper'], conditions: ['temperature', 'pressure'] },
  extraction: { label: 'Extraction', purposes: ['separation'], equipment: ['extractor', 'decanter'], conditions: ['temperature'] },
  decanting: { label: 'Decanting', purposes: ['separation'], equipment: ['decanter'], conditions: ['temperature', 'time'] },
  filtration: { label: 'Filtration', purposes: ['separation', 'finishing', 'preparation'], equipment: ['filter', 'membrane', 'cyclone'], conditions: ['pressure_drop'] },
  evaporation: { label: 'Evaporation', purposes: ['separation'], equipment: ['evaporator', 'condenser'], conditions: ['pressure', 'temperature'] },
  crystallization: { label: 'Crystallization', purposes: ['separation'], equipment: ['crystallizer', 'filter'], conditions: ['temperature', 'time'] },
  drying: { label: 'Drying', purposes: ['separation', 'finishing'], equipment: ['dryer', 'cyclone'], conditions: ['temperature', 'time'] },
  storage: { label: 'Storage and ageing', purposes: ['finishing', 'preparation'], equipment: ['tank'], conditions: ['temperature', 'time'] },
} as const satisfies Record<string, { label: string; purposes: PurposeId[]; equipment: EquipmentId[]; conditions: ConditionId[] }>;
export type OperationId = keyof typeof OPERATIONS;

export const STATES = { solid: 'Solid', liquid: 'Liquid', gas: 'Gas', mixed: 'Mixed' } as const;
export type MaterialState = keyof typeof STATES;

export const equipmentPorts = (kind: string): readonly Port[] => EQUIPMENT[kind as EquipmentId].ports;
export const LEVELS = ['stage', 'operation', 'equipment'] as const;
export type Level = (typeof LEVELS)[number];
export const kindsOf = (level: Level): Record<string, { label: string }> => (level === 'stage' ? PURPOSES : level === 'operation' ? OPERATIONS : EQUIPMENT);
export const conditionsOf = (level: Level, kind: string): readonly ConditionId[] =>
  level === 'stage' ? [] : level === 'operation' ? OPERATIONS[kind as OperationId].conditions : EQUIPMENT[kind as EquipmentId].conditions;
