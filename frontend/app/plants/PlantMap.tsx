'use client';
import { useMemo, useState } from 'react';
import { BlockDiagram } from '../../modules/block-diagram';
import { isCurrent, type Calculation } from './Calculation';
import type { Plant } from './document/contract';
import { findBlock, pathTo, rootStream } from './document/edit';
import type { DisplayUnits } from './engine/displayUnits';
import { WHOLE } from './document/whole';
import { documentId, isTerminal, namesOf, plantDiagram } from './plantDiagram';
import { TablesButton, useStreamTables, withTables } from './StreamTable';
import ViewSwitch from './ViewSwitch';
import styles from './plants.module.css';

const brief = (x: number) => Number(x.toPrecision(4)).toLocaleString('en', { maximumFractionDigits: 6 });
/** What was picked on the drawing: a calculated stream or an equipment. */
export type Picked = { kind: 'stream' | 'equipment'; id: string };
/** The same drawing as in Plant, only to read it: the values of a current result are written on its streams and equipment. */
export default function PlantMap({ plant, level, engine, units, onLevel, onPick }: { plant: Plant; level: string | null; engine: Calculation; units: DisplayUnits; onLevel: (id: string | null) => void; onPick: (picked: Picked) => void }) {
  const tables = useStreamTables(), [selection, setSelection] = useState<string[]>([]), result = isCurrent(engine) ? engine.result : null, given = engine.calculation?.materials;
  const drawing = useMemo(() => plantDiagram(plant, level, [], (id) => {
    const m = plant.materials.find((x) => x.id === id); if (m?.role === 'raw_material') return given?.[m.composition.basis].find((c) => c.id === id) ?? null;
    const s = m ? plant.streams.find((x) => 'material' in x.to && x.to.material === id) : null, root = m ? s && rootStream(plant, s).id : id; return result?.materials.mass.find((c) => c.id === root) ?? null;
  }, !!result, result && {
    stream: (id) => { const s = result.streams.find((x) => x.id === id); return s && [...(tables.on ? [] : [`${brief(units.show('massFlow', s.massFlow))} ${units.unit('massFlow')}`]), ...(s.temperature === null ? [] : [`${brief(units.show('temperature', s.temperature))} ${units.unit('temperature')}`])]; },
    equipment: (id) => { const e = result.equipment.find((x) => x.block === id); return e ? `${brief(units.show('heat', e.heat))} ${units.unit('heat')}${e.column ? ' net' : ''}${e.temperature === null ? '' : `, ${brief(units.show('temperature', e.temperature))} ${units.unit('temperature')}`}` : null; },
  }), [plant, level, result, given, units, tables.on]);
  // Wider and taller than in Plant, so the values of a stream fit between two elements.
  const nodes = useMemo(() => drawing.nodes.map((n) => ({ ...n, position: [n.position[0] * 1.5, n.position[1] * 1.3] as [number, number] })), [drawing]), { edges } = drawing;
  const select = (ids: string[]) => {
    setSelection(ids); if (ids.length !== 1) return;
    const id = documentId(ids[0]), material = plant.materials.some((m) => m.id === id), stream = plant.streams.find((s) => (material ? [s.from, s.to].some((e) => 'material' in e && e.material === id) : s.id === id));
    if (stream) onPick({ kind: 'stream', id: rootStream(plant, stream).id }); else if (!isTerminal(ids[0]) && findBlock(plant, id)?.level === 'equipment') onPick({ kind: 'equipment', id });
  };
  const lines = withTables(plant, edges, engine, tables, units, (id) => select([id]));
  const enter = (id: string | null) => { setSelection([]); onLevel(id); };
  return <section className={styles.map} data-tables={tables.on && plant.substances.length > 0} aria-label="The plant with its results"><BlockDiagram label={`${plant.name}, to read`} ground={{ pattern: 'lines', gap: 16 }} headroom={46} footroom={50} nodes={nodes} edges={lines} reserved={namesOf(nodes)} path={level === WHOLE ? [{ id: WHOLE, label: 'Equipment' }] : [{ id: null, label: 'Stages' }, ...pathTo(plant, level).map((b) => ({ id: b.id, label: b.name }))]}
    selection={selection} onSelect={select} onEnter={enter} onLeave={enter} empty={<p>The plant has no drawing yet.</p>} /><div className={styles.mapTools}><TablesButton tables={tables} instead="The numbers are in Streams" className={styles.button} /><ViewSwitch level={level} onStages={() => enter(null)} onEquipment={() => enter(WHOLE)} /></div></section>;
}
