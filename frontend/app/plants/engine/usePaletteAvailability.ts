'use client';
/** What the Engine can calculate of the equipment that can be drawn, before any of it is drawn. It is asked with a plant that has
 *  one of each kind and the substances and property method of this one, so the answer is that of a drawn plant. */
import { useEffect, useMemo, useState } from 'react';
import { addBlock, emptyPlant } from '../document/edit';
import { EQUIPMENT } from '../document/kinds';
import type { Plant } from '../document/contract';
import { requestCalculation } from './client';
import type { PlantCalculation } from './contract';

/** `none`: the Engine has no unit for it that can be used now. `setup`: it has, but not for the substances or the property method of this plant. */
export type Unavailable = { why: 'none' | 'setup'; reason: string };
/** By kind of equipment, only what cannot be calculated. Null: the Engine has not answered, so nothing can be said. */
export type PaletteAvailability = Readonly<Record<string, Unavailable>> | null;

/** One of each kind, with nothing else. */
export function samplePlant(plant: Pick<Plant, 'substances' | 'propertyPackage'>): { plant: Plant; kinds: Record<string, string> } {
  const stage = addBlock({ ...emptyPlant('sample', 'Sample'), substances: plant.substances, propertyPackage: plant.propertyPackage }, null, 'preparation', [0, 0]), operation = addBlock(stage.plant, stage.id, 'mixing', [0, 0]), kinds: Record<string, string> = {}; let next = operation.plant;
  for (const kind of Object.keys(EQUIPMENT)) { const made = addBlock(next, operation.id, kind, [0, 0]); next = made.plant; kinds[made.id] = kind; }
  return { plant: next, kinds };
}
export function unavailableKinds(calculation: PlantCalculation, kinds: Record<string, string>): NonNullable<PaletteAvailability> {
  return Object.fromEntries(calculation.availability.flatMap((row) => (row.status !== 'unavailable' || !kinds[row.block] ? [] : [[kinds[row.block], { why: row.options.length ? 'setup' as const : 'none' as const, reason: row.reason ?? '' }]])));
}
export function usePaletteAvailability(plant: Plant, shown: boolean): PaletteAvailability {
  const asked = useMemo(() => JSON.stringify([plant.substances, plant.propertyPackage]), [plant.substances, plant.propertyPackage]), [known, setKnown] = useState<{ asked: string; rows: PaletteAvailability } | null>(null), [turn, setTurn] = useState(0);
  useEffect(() => {
    if (!shown) return; const stop = new AbortController(), [substances, propertyPackage] = JSON.parse(asked), sample = samplePlant({ substances, propertyPackage });
    requestCalculation(sample.plant, stop.signal).then((c) => { if (!stop.signal.aborted) setKnown({ asked, rows: unavailableKinds(c, sample.kinds) }); }, () => { if (!stop.signal.aborted) setKnown(null); });
    return () => stop.abort();
  }, [asked, shown, turn]);
  useEffect(() => { const again = () => setTurn((n) => n + 1); window.addEventListener('api-reconectada', again); return () => window.removeEventListener('api-reconectada', again); }, []);
  return known?.asked === asked ? known.rows : null;
}
