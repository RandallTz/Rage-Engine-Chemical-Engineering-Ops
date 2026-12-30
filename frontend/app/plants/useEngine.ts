'use client';
/** What the Engine's service publishes for this screen: its property catalog and its reading of units. */
import { useCallback, useEffect, useState } from 'react';
import { catalogoMotor } from '../motor/servicioCatalogo';
import type { CatalogoMotor } from '../motor/contratoCatalogo';
import type { UnitReading } from './document/checks';

const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8004';
/** Fired by ConexionProvider when the service answers again. */
const RECONNECTED = 'api-reconectada';
export type EngineCatalog = { status: 'loading' | 'ready' | 'offline'; catalog: CatalogoMotor | null; retry: () => void };

export function useEngineCatalog(): EngineCatalog {
  const [state, setState] = useState<{ status: EngineCatalog['status']; catalog: CatalogoMotor | null }>({ status: 'loading', catalog: null }), [turn, setTurn] = useState(0);
  const retry = useCallback(() => { setState((s) => (s.status === 'offline' ? { ...s, status: 'loading' } : s)); setTurn((n) => n + 1); }, []);
  useEffect(() => {
    const stop = new AbortController();
    catalogoMotor(stop.signal).then((catalog) => setState({ status: 'ready', catalog }), () => { if (!stop.signal.aborted) setState((s) => ({ status: 'offline', catalog: s.catalog })); });
    return () => stop.abort();
  }, [turn]);
  useEffect(() => { window.addEventListener(RECONNECTED, retry); return () => window.removeEventListener(RECONNECTED, retry); }, [retry]);
  return { ...state, retry };
}

/** Readings of the units service for these spellings. Spellings without an answer are absent: not checked. */
export function useUnitReadings(units: string[]): { readings: ReadonlyMap<string, UnitReading>; unchecked: number } {
  const [readings, setReadings] = useState<ReadonlyMap<string, UnitReading>>(new Map()), [turn, setTurn] = useState(0);
  const pending = units.filter((u) => !readings.has(u)), wanted = JSON.stringify(pending);
  useEffect(() => {
    const list = JSON.parse(wanted) as string[];
    if (!list.length) return;
    const stop = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const r = await fetch(`${API}/unidades/interpretar`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ unidades: list.slice(0, 500) }), signal: AbortSignal.any([stop.signal, AbortSignal.timeout(20000)]) });
        if (!r.ok) return;
        const body = await r.json() as { resultados: { unidad: string; valida: boolean; magnitudes?: string[] }[] };
        setReadings((old) => new Map([...old, ...body.resultados.map((x) => [x.unidad, { valid: x.valida, magnitudes: x.magnitudes ?? [] }] as const)]));
      } catch { /* The status bar says that these units are not checked. */ }
    }, 250);
    return () => { clearTimeout(timer); stop.abort(); };
  }, [wanted, turn]);
  useEffect(() => { const again = () => setTurn((n) => n + 1); window.addEventListener(RECONNECTED, again); return () => window.removeEventListener(RECONNECTED, again); }, []);
  return { readings, unchecked: pending.length };
}
