/** What the Engine answers about a plant: `rage.plant-calculation` v1 and `rage.plant-result` v1 (docs/contracts/plant-document.md).
 *  Python calculates every value; these readers only check that an answer has the expected form. All results are in SI. */
import type { TemplateReference } from '../document/contract';
import type { FlowsheetSelection } from '../../../motores/modelo/flowsheet';
import type { ModeloComun } from '../../../motores/modelo/contrato';

/** A published unit that can calculate one equipment. `covers`: package and substances; `fits`: also the size of the feed. */
export type UnitOption = {
  reference: TemplateReference; title: string; summary: string; limits: string[]; substances: { name: string; cas: string }[];
  flow: { minimum: number; maximum: number; unit: string }; covers: boolean; fits: boolean; reasons: string[];
};
/** `unavailable`: `reason` says why. `choose`: at least one unit fits; `proposed` is the only best one, or null when there
 *  are several. `chosen`: the plant names a published unit. `calculatedAs` says what the unit really is. */
export type Availability = {
  block: string; status: 'unavailable' | 'choose' | 'chosen'; reason: string | null; calculatedAs: string | null;
  options: UnitOption[]; chosen: TemplateReference | null; proposed: TemplateReference | null;
};
/** `missing`, `wrong` and `unavailable` stop the calculation; a `note` does not. `block`, `material` and `stream` are ids of
 *  the plant; `field` is the field of that object, for example `temperature`, `composition` or `conditions.duty`. */
export type EngineFinding = {
  severity: 'missing' | 'wrong' | 'unavailable' | 'note'; code: string; subject: string;
  block: string | null; material: string | null; stream: string | null; field: string | null; message: string;
};
/** The substances of one raw material or stream, from Python. Null is always "not known", never zero.
 *  `not_given`: neither composition nor amount; `incomplete`: something is missing; `contradictory`: it cannot be true, for
 *  example fractions that add up to 1.5 or an amount in bar; `problems` says it in words. `basis` belongs to the fractions and
 *  `unit` to the amounts. `total` is the amount of the whole; `fraction` and `percent` of the column are the sum of its shares. */
export type MaterialValues = {
  id: string; source: 'given' | 'calculated'; state: 'complete' | 'incomplete' | 'contradictory' | 'not_given'; basis: 'mass' | 'mole'; problems: string[];
  unit: string | null; total: number | null; fraction: number | null; percent: number | null;
  shares: { substance: string; amount: number | null; fraction: number | null; percent: number | null }[];
};
export type MaterialsByBasis = { mass: MaterialValues[]; mole: MaterialValues[] };
export type PlantCalculation = {
  format: 'rage.plant-calculation'; version: 1; plant: string; ready: boolean;
  availability: Availability[]; findings: EngineFinding[]; materials: MaterialsByBasis; model: ModeloComun | null; selection: FlowsheetSelection | null;
  /** Where the solver begins (`rage.flowsheet-start` v1), sent back as it came. Only a plant with a column has one. */
  start?: Record<string, unknown> | null;
};

export type StreamShare = { substance: string; massFlow: number; molarFlow: number; massFraction: number | null; moleFraction: number | null };
type Place = { block: string | null; material: string | null };
/** `id` is the outermost stream of the plant (`rootStream`). `reason` is present when the package gives no state for it, or when nothing flows: then the enthalpy is null. */
export type ResultStream = {
  id: string; name: string; from: Place; to: Place; massFlow: number; molarFlow: number; temperature: number | null; pressure: number;
  phase: 'liquid' | 'vapour' | 'mixed' | null; vapourFraction: number | null; specificEnthalpy: number | null; reason: string | null; substances: StreamShare[];
};
type ColumnFlow = { massFlow: number; molarFlow: number; substances: { substance: string; massFraction: number; moleFraction: number }[] };
/** What leaves each stage of a column. Stages are counted from the top and the last one is the reboiler; the condenser is not counted. */
export type ColumnProfile = { condenserHeat: number; reboilerHeat: number; feedStage: number; refluxRatio: number; stages: { stage: number; temperature: number; liquid: ColumnFlow; vapour: ColumnFlow }[] };
/** `heat` in W, positive into the equipment. `work` is null: no published unit of a plant has a shaft. */
export type ResultEquipment = {
  block: string; unit: TemplateReference; calculatedAs: string; heat: number; work: number | null; temperature: number | null; liquidVolume: number | null;
  /** Only for reading: an answer may leave it out, because a drum has one phase for each outlet. See the phase of its streams. */
  outletPhase?: 'liquid' | 'vapour' | 'mixed' | null;
  /** Only a distillation column has it; its `heat` is the sum of the two duties. */
  column?: ColumnProfile;
};
/** `difference` = entering + exchanged - leaving. `relative` compares it with the total feed (mass) or with the heat exchanged (energy).
 *  The energy of a stream has an arbitrary reference: only differences have a meaning. */
export type Balance = { entering: number; leaving: number; difference: number; relative: number };
export type ResultNotice = { code: string; block: string | null; stream: string | null; message: string };
export type PlantResult = {
  format: 'rage.plant-result'; version: 1; plant: string; mode: 'steady'; sourceSignature: string; streams: ResultStream[]; materials: MaterialsByBasis; equipment: ResultEquipment[];
  balance: { mass: Balance; energy: Balance & { heat: number; work: number }; substances: { substance: string; entering: number; leaving: number; formed: number }[] };
  notices: ResultNotice[]; limits: { block: string; texts: string[] }[];
};

type Obj = Record<string, unknown>;
const object = (v: unknown): v is Obj => !!v && typeof v === 'object' && !Array.isArray(v);
const has = (v: unknown, keys: string): v is Obj => object(v) && Object.keys(v).sort().join() === keys.split(' ').sort().join();
const rows = (v: unknown, keys: string): v is Obj[] => Array.isArray(v) && v.every((row) => has(row, keys));
const numbers = (v: Obj, keys: string) => keys.split(' ').every((k) => Number.isFinite(v[k]));
function fail(): never { throw new Error('The Engine answered in a form that this screen does not know. The two may have different versions.'); }

const known = (v: unknown) => v === null || Number.isFinite(v);
const columns = (v: unknown, source: string) => has(v, 'mass mole') && [v.mass, v.mole].every((list) => rows(list, 'id source state basis problems unit total fraction percent shares')
  && list.every((c) => c.source === source && ['complete', 'incomplete', 'contradictory', 'not_given'].includes(String(c.state)) && ['mass', 'mole'].includes(String(c.basis)) && Array.isArray(c.problems)
    && (c.unit === null) === (c.total === null) && [c.total, c.fraction, c.percent].every(known) && rows(c.shares, 'substance amount fraction percent') && c.shares.every((s) => [s.amount, s.fraction, s.percent].every(known))));
export function readPlantCalculation(value: unknown, plant: string): PlantCalculation {
  if (object(value) && !('start' in value)) value = { ...value, start: null };        // an answer from before the columns
  if (!has(value, 'format version plant ready availability findings materials model selection start') || !(value.start === null || object(value.start)) || value.format !== 'rage.plant-calculation' || value.version !== 1 || value.plant !== plant
    || typeof value.ready !== 'boolean' || !columns(value.materials, 'given') || !rows(value.availability, 'block status reason calculatedAs options chosen proposed')
    || !value.availability.every((row) => ['unavailable', 'choose', 'chosen'].includes(String(row.status)) && rows(row.options, 'reference title summary limits substances flow covers fits reasons'))
    || !rows(value.findings, 'severity code subject block material stream field message') || !value.findings.every((row) => ['missing', 'wrong', 'unavailable', 'note'].includes(String(row.severity)))
    || value.ready !== (object(value.model) && object(value.selection)) || value.ready !== value.findings.every((row) => row.severity === 'note')) fail();
  return value as unknown as PlantCalculation;
}
const columnFlow = (v: unknown) => has(v, 'massFlow molarFlow substances') && numbers(v, 'massFlow molarFlow') && rows(v.substances, 'substance massFraction moleFraction') && v.substances.every((s) => numbers(s, 'massFraction moleFraction'));
const columnProfile = (v: unknown) => has(v, 'condenserHeat reboilerHeat feedStage refluxRatio stages') && numbers(v, 'condenserHeat reboilerHeat feedStage refluxRatio')
  && rows(v.stages, 'stage temperature liquid vapour') && v.stages.every((s, i) => s.stage === i + 1 && numbers(s, 'temperature') && columnFlow(s.liquid) && columnFlow(s.vapour));
export function readPlantResult(value: unknown, plant: string): PlantResult {
  if (!has(value, 'format version plant mode sourceSignature streams materials equipment balance notices limits') || value.format !== 'rage.plant-result' || value.version !== 1 || value.plant !== plant || value.mode !== 'steady' || !columns(value.materials, 'calculated')
    || !rows(value.streams, 'id name from to massFlow molarFlow temperature pressure phase vapourFraction specificEnthalpy reason substances')
    || !value.streams.every((row) => numbers(row, 'massFlow molarFlow pressure') && known(row.specificEnthalpy) && rows(row.substances, 'substance massFlow molarFlow massFraction moleFraction') && row.substances.every((s) => numbers(s, 'massFlow molarFlow')))
    || !Array.isArray(value.equipment) || !rows(value.equipment.map((row) => (object(row) ? { outletPhase: null, column: null, ...row } : row)), 'block unit calculatedAs heat work temperature liquidVolume outletPhase column') || !value.equipment.every((row) => numbers(row, 'heat') && (!('column' in row) || columnProfile(row.column)))
    || !has(value.balance, 'mass energy substances') || !has(value.balance.mass, 'entering leaving difference relative') || !numbers(value.balance.mass, 'entering leaving difference relative')
    || !has(value.balance.energy, 'entering leaving difference relative heat work') || !numbers(value.balance.energy, 'entering leaving difference relative heat work')
    || !rows(value.balance.substances, 'substance entering leaving formed') || !rows(value.notices, 'code block stream message') || !rows(value.limits, 'block texts')) fail();
  return value as unknown as PlantResult;
}
