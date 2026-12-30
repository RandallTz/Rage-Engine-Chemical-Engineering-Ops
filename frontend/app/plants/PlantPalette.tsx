'use client';
import { useState, type ReactNode } from 'react';
import { setDiagramItem } from '../../modules/block-diagram';
import { ProcessSymbol, type ProcessSymbolName } from '../../modules/process-symbols';
import { EQUIPMENT, OPERATIONS, PURPOSES, type EquipmentId, type Level, type OperationId, type PurposeId } from './document/kinds';
import type { Block } from './document/contract';
import { symbolOf } from './plantDiagram';
import styles from './plants.module.css';

/** What can be added to the level shown, as a catalogue. `item` is a kind of that level, or `raw_material` / `product` at plant level. */
export default function PlantPalette({ level, parent, onAdd }: { level: Level; parent: Block | null; onAdd: (item: string) => void }) {
  const [filter, setFilter] = useState(''), words = filter.trim().toLowerCase();
  const item = (id: string, label: string, symbol: ProcessSymbolName, note?: string): ReactNode => (!label.toLowerCase().includes(words) ? null : (
    <li key={id}><button type="button" draggable onDragStart={(e) => setDiagramItem(e, id)} onClick={() => onAdd(id)} data-item={id}>
      <ProcessSymbol name={symbol} fit={level === 'stage' ? 52 : 40} /><strong>{label}</strong>{note && <small>{note}</small>}</button></li>));
  const group = (title: string, items: ReactNode[]) => { const visible = items.filter(Boolean); return visible.length ? <section key={title}>{title && <h3>{title}</h3>}<ul>{visible}</ul></section> : null; };
  const operations = Object.entries(OPERATIONS), equipment = Object.entries(EQUIPMENT);
  const purpose = parent?.level === 'stage' ? parent.kind as PurposeId : null, wanted = parent?.level === 'operation' ? OPERATIONS[parent.kind as OperationId].equipment as readonly EquipmentId[] : [];
  const op = ([id, o]: (typeof operations)[number]) => item(id, o.label, symbolOf({ level: 'operation', kind: id })), eq = ([id, e]: (typeof equipment)[number]) => item(id, e.label, e.symbol);
  const groups = level === 'stage'
    ? [group('', [item('raw_material', 'Raw material', 'raw_material', 'What enters the plant.'), ...Object.entries(PURPOSES).map(([id, p]) => item(id, p.label, id as ProcessSymbolName, p.hint)), item('product', 'Product', 'product', 'What leaves the plant.')])]
    : level === 'operation'
      ? [group(`For ${PURPOSES[purpose!].label.toLowerCase()}`, operations.filter(([, o]) => (o.purposes as readonly string[]).includes(purpose!)).map(op)), group('Other operations', operations.filter(([, o]) => !(o.purposes as readonly string[]).includes(purpose!)).map(op))]
      : [group(`For ${OPERATIONS[parent!.kind as OperationId].label.toLowerCase()}`, wanted.map((id) => eq([id, EQUIPMENT[id]] as (typeof equipment)[number]))), group('Other equipment', equipment.filter(([id]) => !wanted.includes(id as EquipmentId)).map(eq))];
  return (
    <div className={styles.palette} data-level={level}>
      <div className={styles.paletteHead}><p>Click to add it after the selected element, or drag it to its place.{level === 'equipment' && ' All of it can be drawn; once added, each one says whether it can be calculated.'}</p>
        {level !== 'stage' && <input type="search" aria-label="Find" placeholder="Find" value={filter} onChange={(e) => setFilter(e.target.value)} />}</div>
      {groups}{groups.every((g) => !g) && <p className={styles.quiet}>Nothing matches “{filter}”.</p>}
    </div>
  );
}
