'use client';
import { useState, type ReactNode } from 'react';
import { setDiagramItem } from '../../modules/block-diagram';
import { ProcessSymbol, type ProcessSymbolName } from '../../modules/process-symbols';
import { EQUIPMENT, OPERATIONS, PURPOSES, type EquipmentId, type Level, type OperationId, type PurposeId } from './document/kinds';
import type { Block, Plant } from './document/contract';
import { usePaletteAvailability } from './engine/usePaletteAvailability';
import { homeOf } from './document/whole';
import { symbolOf } from './plantDiagram';
import styles from './plants.module.css';

/** What can be added to the level shown, as a catalogue. `item` is a kind of that level, or `raw_material` / `product` at plant level. */
export default function PlantPalette({ plant, level, parent, whole = false, onAdd }: { plant: Plant; level: Level; parent: Block | null; /** All the equipment of the plant, whatever its stage. */ whole?: boolean; onAdd: (item: string) => void }) {
  const [filter, setFilter] = useState(''), words = filter.trim().toLowerCase(), cannot = usePaletteAvailability(plant, level === 'equipment');
  const item = (id: string, label: string, symbol: ProcessSymbolName, note?: string, why?: string): ReactNode => (!label.toLowerCase().includes(words) ? null : (
    <li key={id}><button type="button" draggable onDragStart={(e) => setDiagramItem(e, id)} onClick={() => onAdd(id)} data-item={id} data-drawn-only={!!why || undefined} title={why}>
      <ProcessSymbol name={symbol} fit={level === 'stage' ? 52 : 40} /><strong>{label}</strong>{note && <small>{note}</small>}</button></li>));
  const group = (title: string, items: ReactNode[]) => { const visible = items.filter(Boolean); return visible.length ? <section key={title}>{title && <h3>{title}</h3>}<ul>{visible}</ul></section> : null; };
  const operations = Object.entries(OPERATIONS), equipment = Object.entries(EQUIPMENT);
  const purpose = parent?.level === 'stage' ? parent.kind as PurposeId : null, wanted = parent?.level === 'operation' ? OPERATIONS[parent.kind as OperationId].equipment as readonly EquipmentId[] : [];
  const op = ([id, o]: (typeof operations)[number]) => item(id, o.label, symbolOf({ level: 'operation', kind: id })), eq = ([id, e]: (typeof equipment)[number]) => item(id, e.label, e.symbol, cannot?.[id] && (cannot[id].why === 'none' ? 'No calculation yet' : 'Not with these substances'), cannot?.[id]?.reason);
  const ends = [item('raw_material', 'Raw material', 'raw_material', 'What enters the plant.'), item('product', 'Product', 'product', 'What leaves the plant.')];
  const groups = whole
    ? [group('', ends), ...(Object.keys(PURPOSES) as PurposeId[]).map((p) => group(PURPOSES[p].label, equipment.filter(([id]) => homeOf(id).purpose === p).map(eq)))]
    : level === 'stage'
    ? [group('', [ends[0], ...Object.entries(PURPOSES).map(([id, p]) => item(id, p.label, id as ProcessSymbolName, p.hint)), ends[1]])]
    : level === 'operation'
      ? [group(`For ${PURPOSES[purpose!].label.toLowerCase()}`, operations.filter(([, o]) => (o.purposes as readonly string[]).includes(purpose!)).map(op)), group('Other operations', operations.filter(([, o]) => !(o.purposes as readonly string[]).includes(purpose!)).map(op))]
      : [group(`For ${OPERATIONS[parent!.kind as OperationId].label.toLowerCase()}`, wanted.map((id) => eq([id, EQUIPMENT[id]] as (typeof equipment)[number]))), group('Other equipment', equipment.filter(([id]) => !wanted.includes(id as EquipmentId)).map(eq))];
  return (
    <div className={styles.palette} data-level={level}>
      <div className={styles.paletteHead}><p>Click to add it after the selected element, or drag it to its place.{whole && ' Its stage is found for you; you can change it in its data.'}{level === 'equipment' && (cannot ? Object.keys(cannot).length > 0 && ' All of it can be drawn. What the Engine cannot calculate is marked.' : ' All of it can be drawn; once added, each one says whether it can be calculated.')}</p>
        {level !== 'stage' && <input type="search" aria-label="Find" placeholder="Find" value={filter} onChange={(e) => setFilter(e.target.value)} />}</div>
      {groups}{groups.every((g) => !g) && <p className={styles.quiet}>Nothing matches “{filter}”.</p>}
    </div>
  );
}
