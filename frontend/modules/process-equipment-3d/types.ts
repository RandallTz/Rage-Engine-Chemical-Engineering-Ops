import type { CenterLine, Dimension, Part } from '../drawing-scene/geometry';
import type { Nozzle } from './parts';

export type Field = { key: string; name: string; /** Metres, or a whole number of pieces. */ unit: 'm' | 'count'; /** An example, not a recommendation. */ example: number; min: number; max: number };
export type Values = Readonly<Record<string, number>>;
export type Problem = { key: string; message: string };
export type Equipment = { parts: readonly Part[]; dimensions: readonly Dimension[]; centers: readonly CenterLine[]; nozzles: readonly Nozzle[] };
export type EquipmentKind = { id: string; name: string; summary: string; fields: readonly Field[]; /** Whether something inside can be shown. */ cutaway: boolean; check: (v: Values, text: (metres: number) => string) => Problem[]; build: (v: Values, options: { cutaway: boolean }) => Equipment };
export const metres = (key: string, name: string, example: number, min = 0.001, max = 100): Field => ({ key, name, unit: 'm', example, min, max });
export const count = (key: string, name: string, example: number, min: number, max: number): Field => ({ key, name, unit: 'count', example, min, max });
