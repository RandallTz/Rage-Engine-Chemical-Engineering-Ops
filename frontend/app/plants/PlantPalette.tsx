'use client';
import { useState, type ReactNode } from 'react';
import { setDiagramItem } from '../../modules/block-diagram';
import { ProcessSymbol, type ProcessSymbolName } from '../../modules/process-symbols';
import { EQUIPMENT, OPERATIONS, PURPOSES, type EquipmentId, type Level, type OperationId, type PurposeId } from './document/kinds';
import type { Block } from './document/contract';
import { symbolOf } from './plantDiagram';
import styles from './plants.module.css';

const TABS: { level: Level; label: string; where: string }[] = [
  { level: 'stage', label: 'Stages', where: 'Go back to the plant to add stages.' },
  { level: 'operation', label: 'Operations', where: 'Open a stage to add operations to it.' },
  { level: 'equipment', label: 'Equipment', where: 'Open an operation to add equipment to it.' },
];
/** `item` is a kind of the current level, or `raw_material` / `product` at plant level. */
export default function PlantPalette({ open, level, parent, onAdd }: { open: boolean; level: Level; parent: Block | null; onAdd: (item: string) => void }) {
  const [tab, setTab] = useState<Level>(level), [seen, setSeen] = useState(parent?.id ?? null), [filter, setFilter] = useState('');
  if (seen !== (parent?.id ?? null)) { setSeen(parent?.id ?? null); setTab(level); setFilter(''); }
  const usable = tab === level, words = filter.trim().toLowerCase();
  const item = (id: string, label: string, symbol: ProcessSymbolName, note?: string): ReactNode => (!label.toLowerCase().includes(words) ? null : (
    <li key={id}><button type="button" disabled={!usable} draggable={usable} onDragStart={(e) => setDiagramItem(e, id)} onClick={() => onAdd(id)} title={note} data-item={id}>
      <ProcessSymbol name={symbol} fit={24} /><span>{label}</span></button></li>));
  const group = (title: string, items: ReactNode[]) => { const visible = items.filter(Boolean); return visible.length ? <section key={title}><h3>{title}</h3><ul>{visible}</ul></section> : null; };
  const operations = Object.entries(OPERATIONS), equipment = Object.entries(EQUIPMENT);
  const purpose = parent?.level === 'stage' ? parent.kind as PurposeId : null, wanted = parent?.level === 'operation' ? OPERATIONS[parent.kind as OperationId].equipment as readonly EquipmentId[] : [];
  const op = ([id, o]: (typeof operations)[number]) => item(id, o.label, symbolOf({ level: 'operation', kind: id }));
  const eq = ([id, e]: (typeof equipment)[number]) => item(id, e.label, e.symbol, 'Not available yet: the Engine has no published template for it');
  const groups = tab === 'stage'
    ? [group('Purpose', Object.entries(PURPOSES).map(([id, p]) => item(id, p.label, id as ProcessSymbolName, p.hint))), group('Enters and leaves', [item('raw_material', 'Raw material', 'raw_material'), item('product', 'Product', 'product')])]
    : tab === 'operation'
      ? purpose ? [group(`For ${PURPOSES[purpose].label.toLowerCase()}`, operations.filter(([, o]) => (o.purposes as readonly string[]).includes(purpose)).map(op)), group('Other operations', operations.filter(([, o]) => !(o.purposes as readonly string[]).includes(purpose)).map(op))] : [group('Operations', operations.map(op))]
      : wanted.length ? [group(`For ${OPERATIONS[parent!.kind as OperationId].label.toLowerCase()}`, wanted.map((id) => eq([id, EQUIPMENT[id]] as (typeof equipment)[number]))), group('Other equipment', equipment.filter(([id]) => !wanted.includes(id as EquipmentId)).map(eq))] : [group('Equipment', equipment.map(eq))];
  return (
    <aside id="plant-library" tabIndex={-1} className={styles.palette} data-open={open} aria-label="Library">
      <div className={styles.tabs} role="group" aria-label="Library contents">{TABS.map((t) => <button key={t.level} type="button" aria-pressed={tab === t.level} onClick={() => { setTab(t.level); setFilter(''); }}>{t.label}</button>)}</div>
      {tab !== 'stage' && <input type="search" aria-label="Find in the library" placeholder="Find" value={filter} onChange={(e) => setFilter(e.target.value)} />}
      <p className={styles.paletteHint}>{!usable ? TABS.find((t) => t.level === tab)!.where : tab === 'equipment' ? 'Click or drag to add. You can draw equipment now; none is available for calculation yet.' : 'Click or drag to add.'}</p>
      <div className={styles.scroll}>{groups}{groups.every((g) => !g) && <p className={styles.quiet}>Nothing matches “{filter}”.</p>}</div>
    </aside>
  );
}
