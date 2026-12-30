'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { Plant } from '../document/contract';
import { calculatePlant, describeError } from './client';
import { runStudy, spaced, studyRevision, variables, type Study, type Variable } from './study';

export type StudyControl = { study: Study | null; outdated: boolean; /** The plant still has the datum of the study, in the same unit: only then a value of the study can go to it. */ applies: boolean; start: (variable: Variable, from: number, to: number, count: number) => void; stop: () => void; clear: () => void };
/** One study at a time. It goes on while the person visits another part of the plant, and stops when the plant is closed. */
export function useStudy(plant: Plant): StudyControl {
  const [study, setStudy] = useState<Study | null>(null), control = useRef<AbortController | null>(null);
  const stop = useCallback(() => { control.current?.abort(); control.current = null; }, []);
  useEffect(() => stop, [stop, plant.id]);
  const start = (variable: Variable, from: number, to: number, count: number) => {
    stop();
    const own = control.current = new AbortController();
    void runStudy(plant, variable, spaced(from, to, count), (p, signal) => calculatePlant(p, signal, () => {}), describeError, own.signal, // A study that was replaced or cleared says nothing more; one that was stopped still says so.
      (next) => setStudy((old) => (control.current === own || old?.texts === next.texts ? next : old)));
  };
  const there = !!study && variables(plant).some((v) => v.id === study.variable.id && v.value.unit === study.variable.value.unit);
  return { study, applies: there, outdated: !!study && (!there || studyRevision(plant, study.variable.id) !== study.revision), start, stop, clear: () => { stop(); setStudy(null); } };
}
