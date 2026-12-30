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
export type PlantCalculation = {
  format: 'rage.plant-calculation'; version: 1; plant: string; ready: boolean;
  availability: Availability[]; findings: EngineFinding[]; model: ModeloComun | null; selection: FlowsheetSelection | null;
};

export type StreamShare = { substance: string; massFlow: number; molarFlow: number; massFraction: number | null; moleFraction: number | null };
type Place = { block: string | null; material: string | null };
/** `id` is the outermost stream of the plant (`rootStream`). `reason` is present when the package gives no state for it. */
export type ResultStream = {
  id: string; name: string; from: Place; to: Place; massFlow: number; molarFlow: number; temperature: number | null; pressure: number;
  phase: 'liquid' | 'vapour' | 'mixed' | null; vapourFraction: number | null; specificEnthalpy: number; reason: string | null; substances: StreamShare[];
};
/** `heat` in W, positive into the equipment. `work` is null: no published unit of a plant has a shaft. */
export type ResultEquipment = {
  block: string; unit: TemplateReference; calculatedAs: string; heat: number; work: number | null; temperature: number | null; liquidVolume: number | null;
  outletPhase: 'liquid' | 'vapour' | 'mixed' | null;
};
/** `difference` = entering + exchanged - leaving. `relative` compares it with the total feed (mass) or with the heat exchanged (energy).
 *  The energy of a stream has an arbitrary reference: only differences have a meaning. */
export type Balance = { entering: number; leaving: number; difference: number; relative: number };
export type ResultNotice = { code: string; block: string | null; stream: string | null; message: string };
export type PlantResult = {
  format: 'rage.plant-result'; version: 1; plant: string; mode: 'steady'; sourceSignature: string; streams: ResultStream[]; equipment: ResultEquipment[];
  balance: { mass: Balance; energy: Balance & { heat: number; work: number }; substances: { substance: string; entering: number; leaving: number; formed: number }[] };
  notices: ResultNotice[]; limits: { block: string; texts: string[] }[];
};

type Obj = Record<string, unknown>;
const object = (v: unknown): v is Obj => !!v && typeof v === 'object' && !Array.isArray(v);
const has = (v: unknown, keys: string): v is Obj => object(v) && Object.keys(v).sort().join() === keys.split(' ').sort().join();
const rows = (v: unknown, keys: string): v is Obj[] => Array.isArray(v) && v.every((row) => has(row, keys));
const numbers = (v: Obj, keys: string) => keys.split(' ').every((k) => Number.isFinite(v[k]));
function fail(): never { throw new Error('The Engine answered in a form that this screen does not know. The two may have different versions.'); }

export function readPlantCalculation(value: unknown, plant: string): PlantCalculation {
  if (!has(value, 'format version plant ready availability findings model selection') || value.format !== 'rage.plant-calculation' || value.version !== 1 || value.plant !== plant
    || typeof value.ready !== 'boolean' || !rows(value.availability, 'block status reason calculatedAs options chosen proposed')
    || !value.availability.every((row) => ['unavailable', 'choose', 'chosen'].includes(String(row.status)) && rows(row.options, 'reference title summary limits substances flow covers fits reasons'))
    || !rows(value.findings, 'severity code subject block material stream field message') || !value.findings.every((row) => ['missing', 'wrong', 'unavailable', 'note'].includes(String(row.severity)))
    || value.ready !== (object(value.model) && object(value.selection)) || value.ready !== value.findings.every((row) => row.severity === 'note')) fail();
  return value as unknown as PlantCalculation;
}
export function readPlantResult(value: unknown, plant: string): PlantResult {
  if (!has(value, 'format version plant mode sourceSignature streams equipment balance notices limits') || value.format !== 'rage.plant-result' || value.version !== 1 || value.plant !== plant || value.mode !== 'steady'
    || !rows(value.streams, 'id name from to massFlow molarFlow temperature pressure phase vapourFraction specificEnthalpy reason substances')
    || !value.streams.every((row) => numbers(row, 'massFlow molarFlow pressure specificEnthalpy') && rows(row.substances, 'substance massFlow molarFlow massFraction moleFraction') && row.substances.every((s) => numbers(s, 'massFlow molarFlow')))
    || !rows(value.equipment, 'block unit calculatedAs heat work temperature liquidVolume outletPhase') || !value.equipment.every((row) => numbers(row, 'heat'))
    || !has(value.balance, 'mass energy substances') || !has(value.balance.mass, 'entering leaving difference relative') || !numbers(value.balance.mass, 'entering leaving difference relative')
    || !has(value.balance.energy, 'entering leaving difference relative heat work') || !numbers(value.balance.energy, 'entering leaving difference relative heat work')
    || !rows(value.balance.substances, 'substance entering leaving formed') || !rows(value.notices, 'code block stream message') || !rows(value.limits, 'block texts')) fail();
  return value as unknown as PlantResult;
}
