'use client';
/** The units in which results are shown. The Engine answers in SI; the factors come from its units service, not from here. */
import { useCallback, useEffect, useMemo, useState } from 'react';

export type Measure = 'temperature' | 'pressure' | 'massFlow' | 'molarFlow' | 'heat' | 'volume' | 'fraction';
export type UnitSet = 'plant' | 'si';
export const SI: Record<Measure, string> = { temperature: 'K', pressure: 'Pa', massFlow: 'kg/s', molarFlow: 'mol/s', heat: 'W', volume: 'm3', fraction: '1' };
export const UNIT_SETS: Record<UnitSet, { label: string; units: Record<Measure, string> }> = {
  plant: { label: 'Plant units', units: { temperature: 'degC', pressure: 'bar', massFlow: 'kg/h', molarFlow: 'kmol/h', heat: 'kW', volume: 'L', fraction: '1' } },
  si: { label: 'SI', units: SI },
};
/** value in SI = factor · value + offset, as the units service publishes it. */
export type Factor = { factor: number; offset: number };
export type Factors = ReadonlyMap<string, Factor>;
/** A unit as it is printed. */
export const printed = (unit: string) => (unit === '1' ? '' : unit.replace('degC', '°C').replace('degF', '°F').replace(/m3\b/, 'm³').replace(/m2\b/, 'm²'));

export type DisplayUnits = {
  set: UnitSet; choose: (set: UnitSet) => void;
  /** The service has not answered: everything stays in SI, and says so. */
  waiting: boolean;
  unit: (m: Measure) => string; show: (m: Measure, value: number) => number;
  /** The same amount in another unit of its kind, or null while the service has not given its factors. */
  convert: (value: number, from: string, to: string) => number | null;
};
export function displayUnits(set: UnitSet, factors: Factors, choose: (set: UnitSet) => void): DisplayUnits {
  const units = UNIT_SETS[set].units, ready = Object.values(units).every((u) => factors.has(u) || (Object.values(SI) as string[]).includes(u));
  const of = (m: Measure) => (ready ? units[m] : SI[m]);
  const factor = (u: string) => factors.get(u) ?? ((Object.values(SI) as string[]).includes(u) ? { factor: 1, offset: 0 } : null);
  const convert = (value: number, from: string, to: string) => { const a = factor(from), b = factor(to); return from === to ? value : a && b ? (value * a.factor + a.offset - b.offset) / b.factor : null; };
  return { set, choose, convert, waiting: !ready, unit: (m) => printed(of(m)), show: (m, value) => { const u = of(m), f = u === SI[m] ? null : factors.get(u)!; return f ? (value - f.offset) / f.factor : value; } };
}
export function readFactors(body: unknown): Factors {
  const rows = (body as { resultados?: { unidad: string; valida: boolean; factor?: number; desplazamiento?: number }[] })?.resultados ?? [];
  return new Map(rows.filter((r) => r.valida && Number.isFinite(r.factor) && r.factor !== 0 && Number.isFinite(r.desplazamiento)).map((r) => [r.unidad, { factor: r.factor!, offset: r.desplazamiento! }]));
}
const KEY = 'rage.plants.units', NONE: Factors = new Map();
const kept = (): UnitSet => { try { return localStorage.getItem(KEY) === 'si' ? 'si' : 'plant'; } catch { return 'plant'; } };
export function useDisplayUnits(): DisplayUnits {
  const [set, setSet] = useState(kept), [factors, setFactors] = useState(NONE), [turn, setTurn] = useState(0);
  useEffect(() => {
    const stop = new AbortController(), unidades = Object.values(UNIT_SETS.plant.units).filter((u) => u !== '1');
    fetch(`${process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8004'}/unidades/interpretar`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ unidades }), signal: stop.signal })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error()))).then((body) => setFactors(readFactors(body)), () => { /* Values stay in SI. */ });
    return () => stop.abort();
  }, [turn]);
  useEffect(() => { const again = () => setTurn((n) => n + 1); window.addEventListener('api-reconectada', again); return () => window.removeEventListener('api-reconectada', again); }, []);
  const choose = useCallback((next: UnitSet) => { setSet(next); try { localStorage.setItem(KEY, next); } catch { /* Only for this visit. */ } }, []);
  return useMemo(() => displayUnits(set, factors, choose), [set, factors, choose]);
}
