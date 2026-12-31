'use client';
import { useState, type ReactNode } from 'react';
import { CONDITIONS, conditionsOf, OPERATIONS, type OperationId, DUTY_OR_TEMPERATURE, equipmentPorts, kindsOf, PURPOSES, STATES, type ConditionId, type MaterialState, type PurposeId } from './document/kinds';
import { at, type Block, type Declaration, type Endpoint, type Plant, type Quantity, type RawMaterial, type Stream } from './document/contract';
import { boundaryStreams, connect, endpoints, findBlock, freeIdentity, offeredPorts, remove, renamePlant, renameStream, rootStream, setBehaviour, streamName, updateBlock, updateMaterial } from './document/edit';
import { connectWhole, homeOf, joinable, moveUnit, removeWhole, sameSpot, saidEmptied, WHOLE, wholeSpots, wholeStreams, type Home, type Side, type Spot } from './document/whole';
import { nextPosition } from './plantDiagram';
import { printed } from './engine/displayUnits';
import { MaterialBar } from './matter';
import { MaterialNotes, UnitSection, type Calculation } from './Calculation';
import { Choice, QuantityField, Section, SelectField, TextField } from './fields';
import type { EditPlant } from './usePlantDocument';
import { shapeOf } from './drawingStore';
import styles from './plants.module.css';

type Props = { plant: Plant; edit: EditPlant };
type WithEngine = Props & { engine: Calculation };
const key = (e: Endpoint) => JSON.stringify(e);
const sameNode = (a: Endpoint, b: Endpoint) => ('block' in a && 'block' in b && a.block === b.block);

/** Connects this end by choosing the other one from a list: the keyboard way to do what a drag does. */
function ConnectList({ plant, edit, level, side, end, label }: Props & { level: string | null; side: 'from' | 'to'; end: Endpoint; label: string }) {
  const other = side === 'from' ? 'to' : 'from', kindOf = (e: Endpoint) => ('port' in e ? equipmentPorts(findBlock(plant, e.block)!.kind).find((p) => p.id === e.port)!.kind : 'material');
  const outside = (e: Endpoint) => 'boundary' in e || 'material' in e;
  const options = endpoints(plant, level, other).filter((o) => !o.stream && !sameNode(o.endpoint, end) && kindOf(o.endpoint) === kindOf(end) && !(outside(o.endpoint) && outside(end)));
  return <SelectField label={label} value="" empty={options.length ? 'Connect to' : 'Nothing free to connect'} options={options.map((o) => ({ value: key(o.endpoint), label: o.label }))}
    onChange={(v) => { if (v) edit((p) => connect(p, level, ...(side === 'from' ? [end, JSON.parse(v)] : [JSON.parse(v), end]) as [Endpoint, Endpoint]).plant); }} />;
}
function StreamRow({ plant, edit, stream, side, label }: Props & { stream: Stream; side: 'from' | 'to'; label?: string }) {
  const far = stream[side === 'from' ? 'to' : 'from'], name = 'material' in far ? plant.materials.find((m) => m.id === far.material)?.name : 'boundary' in far ? 'outside' : findBlock(plant, far.block)?.name;
  return <div className={styles.streamRow}><span>{label && <em>{label}</em>}<strong>{streamName(plant, stream)}</strong> {side === 'from' ? 'to' : 'from'} {name}</span><button className={styles.icon} aria-label={`Delete stream ${streamName(plant, stream)}`} title="Delete stream" onClick={() => edit((p) => remove(p, [stream.id]))}>×</button></div>;
}
function Connections({ plant, edit, block }: Props & { block: Block }) {
  const { entering, leaving } = boundaryStreams(plant, block.id);
  if (block.level === 'equipment') return <Section title="Connections">{offeredPorts(plant, block).map((p) => {
    const side = p.direction === 'out' ? 'from' : 'to', end = { block: block.id, port: p.id }, stream = [...entering, ...leaving].find((s) => key(s[side]) === key(end)), label = p.kind === 'material' ? p.label : `${p.label} (${p.kind})`;
    return stream ? <StreamRow key={p.id} plant={plant} edit={edit} stream={stream} side={side} label={label} /> : <ConnectList key={p.id} plant={plant} edit={edit} level={block.parent} side={side} end={end} label={label} />;
  })}</Section>;
  return <Section title="Connections">
    {entering.map((s) => <StreamRow key={s.id} plant={plant} edit={edit} stream={s} side="to" />)}<ConnectList plant={plant} edit={edit} level={block.parent} side="to" end={{ block: block.id }} label="Receive from" />
    {leaving.map((s) => <StreamRow key={s.id} plant={plant} edit={edit} stream={s} side="from" />)}<ConnectList plant={plant} edit={edit} level={block.parent} side="from" end={{ block: block.id }} label="Send to" />
  </Section>;
}

/** The connections of an element in the drawing of the whole plant: from end to end, whatever the stages between. */
function WholeConnections({ plant, edit, at: own }: Props & { at: { spot: Spot; side: Side; label: string }[] }) {
  const streams = wholeStreams(plant), spots = { from: wholeSpots(plant, 'from'), to: wholeSpots(plant, 'to') };
  const nameOf = (s: Spot, side: Side) => spots[side].find((o) => sameSpot(o.spot, s))?.label ?? ('block' in s ? findBlock(plant, s.block)?.name : '');
  return <>{own.map(({ spot, side, label }) => {
    const other = side === 'from' ? 'to' : 'from', used = streams.filter((s) => sameSpot(s[side], spot)), single = 'material' in spot || spot.port !== undefined, open = !single || !used.length, { places: free, apart } = open ? joinable(plant, spot, side) : { places: [], apart: 0 };
    return <div key={side + label}>{used.map((s) => <div key={s.id} className={styles.streamRow}><span>{single && <em>{label}</em>}<strong>{s.name}</strong> {side === 'from' ? 'to' : 'from'} {nameOf(s[other], other)}</span><button className={styles.icon} aria-label={`Delete stream ${s.name}`} title="Delete stream" onClick={() => edit((p) => remove(p, [s.id]))}>×</button></div>)}
      {open && <SelectField label={label} value="" empty={free.length ? 'Connect to' : 'Nothing free to connect'} options={free.map((o) => ({ value: JSON.stringify(o.spot), label: o.label }))} onChange={(v) => { if (v) edit((p) => connectWhole(p, ...(side === 'from' ? [spot, JSON.parse(v)] : [JSON.parse(v), spot]) as [Spot, Spot]).plant); }} />}
      {apart > 0 && <p className={styles.note}>Heat and work join only units of the same operation. {apart === 1 ? 'One more place is' : `${apart} more places are`} in other operations: move one of the units in Belongs to.</p>}</div>;
  })}</>;
}
const portsOf = (plant: Plant, block: Block): { spot: Spot; side: Side; label: string }[] => (block.level !== 'equipment' ? [{ spot: { block: block.id }, side: 'to', label: 'Receive from' }, { spot: { block: block.id }, side: 'from', label: 'Send to' }]
  : offeredPorts(plant, block).map((p) => ({ spot: { block: block.id, port: p.id }, side: p.direction === 'out' ? 'from' : 'to', label: p.kind === 'material' ? p.label : `${p.label} (${p.kind})` })));
/** Which stage and operation a unit belongs to. Its streams follow it. */
function Belongs({ plant, edit, block, onSay }: Props & { block: Block; onSay: (text: string | null, undo?: boolean) => void }) {
  const operation = findBlock(plant, block.parent)!, stage = findBlock(plant, operation.parent)!, stages = plant.blocks.filter((b) => b.level === 'stage'), kinds = (Object.entries(OPERATIONS) as [OperationId, (typeof OPERATIONS)[OperationId]][]);
  const go = (value: string) => {
    if (!value) return; let emptied: string[] = [];
    const wrong = edit((p) => { const made = moveUnit(p, block.id, JSON.parse(value) as Home, nextPosition); emptied = made.emptied; return made.plant; });
    onSay(wrong ?? (emptied.length ? saidEmptied(emptied) : null), !wrong && emptied.length > 0);
  };
  const fits = kinds.filter(([, o]) => (o.equipment as readonly string[]).includes(block.kind)), order = [homeOf(block.kind).operation, ...fits.map(([id]) => id)].filter((id, i, all) => all.indexOf(id) === i);
  return <Section title="Belongs to">
    <SelectField label="Stage" value={JSON.stringify({ stage: stage.id })} options={[...stages.map((s) => ({ value: JSON.stringify({ stage: s.id }), label: s.name })), ...(Object.keys(PURPOSES) as PurposeId[]).map((p) => ({ value: JSON.stringify({ newStage: p }), label: `New stage: ${PURPOSES[p].label}` }))]} onChange={(v) => { if (v !== JSON.stringify({ stage: stage.id })) go(v); }} />
    <SelectField label="Operation" value={JSON.stringify({ operation: operation.id })} options={[...plant.blocks.filter((b) => b.parent === stage.id).map((o) => ({ value: JSON.stringify({ operation: o.id }), label: o.name })), ...order.map((id) => ({ value: JSON.stringify({ stage: stage.id, newOperation: id }), label: `New operation: ${OPERATIONS[id].label}` }))]} onChange={go} /></Section>;
}

const DECLARATIONS = { yield: 'Yield', recovery: 'Recovery', energy_use: 'Energy use' } as const;
function Declarations({ plant, edit, block }: Props & { block: Block }) {
  if (block.basis.type !== 'assumed') return null;
  const rows = block.basis.declarations, substances = plant.substances.map((s) => ({ value: s.id, label: s.name })), leaving = boundaryStreams(plant, block.id).leaving.map((s) => ({ value: s.id, label: `Stream ${streamName(plant, s)}` }));
  const write = (declarations: Declaration[]) => edit((p) => updateBlock(p, block.id, { basis: { type: 'assumed', declarations } }));
  const change = (id: string, part: object) => write(rows.map((d) => (d.id === id ? { ...d, ...part } as Declaration : d)));
  const add = (kind: Declaration['kind']) => {
    const base = { id: freeIdentity(plant, 'd'), value: null, source: '' };
    write([...rows, kind === 'yield' ? { ...base, kind, product: null, reference: null, basis: 'mass' } : kind === 'recovery' ? { ...base, kind, substance: null, stream: null } : { ...base, kind }]);
  };
  return <>
    {rows.map((d) => <div key={d.id} className={styles.declaration}>
      <header><strong>{DECLARATIONS[d.kind]}</strong><button className={styles.icon} title="Remove" aria-label={`Remove the declared ${DECLARATIONS[d.kind].toLowerCase()}`} onClick={() => write(rows.filter((x) => x.id !== d.id))}>×</button></header>
      {d.kind === 'yield' && <><SelectField label="Obtained" value={d.product ?? ''} empty="Choose" options={substances} onChange={(v) => change(d.id, { product: v || null })} /><SelectField label="Per amount of" value={d.reference ?? ''} empty="Choose" options={substances} onChange={(v) => change(d.id, { reference: v || null })} /><Choice label="Amounts in" value={d.basis} options={[{ value: 'mass', label: 'Mass' }, { value: 'mole', label: 'Moles' }]} onChange={(basis) => change(d.id, { basis })} /></>}
      {d.kind === 'recovery' && <><SelectField label="Substance" value={d.substance ?? ''} empty="Choose" options={substances} onChange={(v) => change(d.id, { substance: v || null })} /><SelectField label="Recovered in" value={d.stream ?? ''} empty={leaving.length ? 'Choose' : 'No stream leaves yet'} options={leaving} onChange={(v) => change(d.id, { stream: v || null })} /></>}
      <QuantityField label="Value" quantity={d.kind === 'energy_use' ? 'energy_use' : 'fraction'} value={d.value} onCommit={(value) => change(d.id, { value })} />
      <TextField long label="Source" required={false} value={d.source} placeholder="Book, article, supplier or measurement" onCommit={(source) => change(d.id, { source })} />
    </div>)}
    <div className={styles.addRow}><span>Declare</span>{(Object.keys(DECLARATIONS) as Declaration['kind'][]).map((k) => <button key={k} className={styles.button} onClick={() => add(k)}>{DECLARATIONS[k]}</button>)}</div>
  </>;
}
const OTHER: Record<string, 'duty' | 'temperature'> = { duty: 'temperature', temperature: 'duty' }, PAIR = { duty: 'Heat duty', temperature: 'Outlet temperature' } as const;
/** What "To calculate" means for a unit, by what the Engine says of it. */
const CALCULATED_BY = { unknown: 'The Engine has not said yet whether it can calculate it.', chosen: 'The Engine calculates it from the laws in its published unit.', choose: 'A published unit calculates it. Choose it in Calculation.', unavailable: 'It needs a published unit, and none can calculate it now. It can stay in the drawing, or you can declare what it achieves.' } as const;
/** Heat duty or outlet temperature: one is the result of the other. The value kept is used until the other one is written. */
function DutyOrTemperature({ block, field, drop }: { block: Block; field: (c: ConditionId, label: string) => ReactNode; drop: (c: ConditionId) => void }) {
  const { duty, temperature } = block.conditions, both = !!duty && !!temperature, held: 'duty' | 'temperature' | null = both ? null : temperature ? 'temperature' : duty ? 'duty' : null;
  const [asked, setAsked] = useState<'duty' | 'temperature' | null>(null), [seen, setSeen] = useState(held);
  if (seen !== held) { setSeen(held); setAsked(held ? null : seen); } // A cleared field stays, to write another value.
  const shown = asked ?? held ?? 'duty', kept = held && held !== shown ? block.conditions[held]! : null;
  return <>
    <Choice label="Set by its" value={both ? null : shown} options={(['duty', 'temperature'] as const).map((value) => ({ value, label: value === 'duty' ? 'Heat' : 'Temperature' }))} onChange={(next) => { if (both) drop(OTHER[next]); else setAsked(next); }} />
    {(both ? (['duty', 'temperature'] as const) : [shown]).map((c) => field(c, PAIR[c]))}
    {kept && <p className={styles.note}>The {PAIR[held!].toLowerCase()} of {kept.text} {printed(kept.unit)} is used until you write the other one.</p>}
    {!both && !kept && shown === 'temperature' && <p className={styles.note}>The Engine finds the heat duty that gives it.</p>}
  </>;
}
function BlockProperties({ plant, edit, engine, block, notices, onDraw, onEnter, onDeleted, onSay, whole, inside }: WithEngine & { onDraw: (id: string) => void; whole: boolean; onSay: (text: string | null, undo?: boolean) => void; notices: ReactNode; block: Block; inside: boolean; onEnter: (id: string) => void; onDeleted: () => void }) {
  const kind = kindsOf(block.level)[block.kind].label, conditions = conditionsOf(block.level, block.kind);
  const either = block.level === 'equipment' && DUTY_OR_TEMPERATURE.includes(block.kind);
  const write = (change: (next: Record<string, Quantity>) => void) => edit((p) => { const next: Record<string, Quantity> = { ...findBlock(p, block.id)!.conditions as Record<string, Quantity> }; change(next); return updateBlock(p, block.id, { conditions: next }); });
  // Of the pair, writing one replaces the other in the same edit.
  const setCondition = (id: string, q: Quantity | null) => write((next) => { if (!q) delete next[id]; else { next[id] = q; if (either && OTHER[id]) delete next[OTHER[id]]; } });
  const field = (c: ConditionId, label: string = CONDITIONS[c].label) => <QuantityField key={`${block.id}:${c}`} label={label} quantity={CONDITIONS[c].quantity} value={block.conditions[c] ?? null} onCommit={(q) => setCondition(c, q)}
    field={`conditions.${c}`} refusal={engine.check === 'ready' ? engine.findings.find((f) => f.block === block.id && f.severity === 'wrong' && f.field === `conditions.${c}`)?.message : undefined} />;
  return <>
    <div className={styles.propertiesHead}><span>{block.level === 'stage' ? 'Stage' : block.level === 'operation' ? 'Operation' : 'Equipment'}</span><h2>{kind}</h2>{block.level === 'stage' && <p>{PURPOSES[block.kind as PurposeId].hint}</p>}{notices}</div>
    {block.level === 'equipment' && <UnitSection edit={edit} engine={engine} block={block} />}
    {conditions.length > 0 && <Section title="Conditions">{either && <DutyOrTemperature key={block.id} block={block} field={field} drop={(c) => setCondition(c, null)} />}{conditions.filter((c) => !either || !OTHER[c]).map((c) => field(c))}</Section>}
    {block.level === 'equipment' && <Section title="Drawing in 3D">{shapeOf(block.kind) ? <><button className={styles.wide} onClick={() => onDraw(block.id)}>See {block.name} in 3D</button><p className={styles.note}>A picture from the dimensions you write. It changes no calculation. The dimensions stay in this browser: an exported plant does not carry them.</p></> : <p className={styles.note}>There is no shape for this kind of equipment yet.</p>}</Section>}
    <Section title="General"><TextField label="Name" value={block.name} onCommit={(name) => edit((p) => updateBlock(p, block.id, { name }))} />
      {block.level !== 'equipment' && !inside && <button className={styles.wide} onClick={() => onEnter(block.id)}>Open {block.level === 'stage' ? 'its operations' : 'its equipment'}</button>}</Section>
    <Section title="Where its behaviour comes from">
      <Choice label="Behaviour" value={block.basis.type} options={[{ value: 'assumed', label: 'Assumed' }, { value: 'calculated', label: 'To calculate' }]} onChange={(type) => { if (type !== block.basis.type) edit((p) => setBehaviour(p, block.id, type)); }} />
      <p className={styles.note}>{block.basis.type === 'assumed' ? 'You declare what it achieves, with its source. Nothing is deduced.' : block.level === 'equipment' ? CALCULATED_BY[engine.availability(block.id)?.status ?? 'unknown'] : 'It will be calculated by the equipment inside it.'}</p>
      {block.basis.type === 'calculated' && !!block.basis.declarations?.length && <p className={styles.note}>{block.basis.declarations.length === 1 ? 'Its declared value is' : `Its ${block.basis.declarations.length} declared values are`} kept but not used. Choose Assumed to see {block.basis.declarations.length === 1 ? 'it' : 'them'} again.</p>}
      <Declarations plant={plant} edit={edit} block={block} /></Section>
    {block.level === 'equipment' && <Belongs plant={plant} edit={edit} block={block} onSay={onSay} />}
    {whole ? <Section title="Connections"><WholeConnections plant={plant} edit={edit} at={portsOf(plant, block)} /></Section> : <Connections plant={plant} edit={edit} block={block} />}
    <div className={styles.deleteRow}><button className={styles.danger} onClick={() => { let emptied: string[] = []; if (!edit((p) => { if (!whole) return remove(p, [block.id]); const made = removeWhole(p, [block.id]); emptied = made.emptied; return made.plant; })) { onDeleted(); if (emptied.length) onSay(saidEmptied(emptied), true); } }}>Delete {block.name}</button></div>
  </>;
}
export function RawMaterialProperties({ plant, edit, m }: Props & { m: RawMaterial }) {
  const change = (part: Partial<RawMaterial>) => edit((p) => updateMaterial(p, m.id, part));
  const fraction = (id: string, q: Quantity | null) => { const fractions = { ...m.composition.fractions }; if (q) fractions[id] = q; else delete fractions[id]; return change({ composition: { ...m.composition, fractions } }); };
  return <>
    <Section title="State and condition">
      <Choice<MaterialState> label="State" value={m.state} options={(Object.keys(STATES) as MaterialState[]).map((s) => ({ value: s, label: STATES[s] }))} onChange={(state) => change({ state, ...(state === 'solid' || state === 'mixed' ? {} : { pieceSize: null }) })} />
      <QuantityField label="Temperature" quantity="temperature" value={m.temperature} onCommit={(temperature) => change({ temperature })} />
      <QuantityField label="Pressure" quantity="pressure" value={m.pressure} onCommit={(pressure) => change({ pressure })} />
      <QuantityField label="Amount" quantity="amount" value={m.amount} onCommit={(amount) => change({ amount })} />
      {(m.state === 'solid' || m.state === 'mixed') && <QuantityField label="Piece size" quantity="length" value={m.pieceSize} onCommit={(pieceSize) => change({ pieceSize })} />}
    </Section>
    <Section title="Composition"><Choice label="Fractions in" value={m.composition.basis} options={[{ value: 'mass', label: 'Mass' }, { value: 'mole', label: 'Moles' }]} onChange={(basis) => change({ composition: { ...m.composition, basis } })} />
      {plant.substances.map((s) => <QuantityField key={s.id} label={`Fraction of ${s.name}`} shortLabel={s.name} quantity="fraction" value={at(m.composition.fractions, s.id) ?? null} onCommit={(q) => fraction(s.id, q)} />)}
      {!plant.substances.length && <p className={styles.note}>Choose the substances of the plant first.</p>}</Section>
  </>;
}

/** Properties of the selected element. `selected` is an id of the document, already without the terminal mark. */
export default function PlantProperties({ plant, edit, engine, level, selected, count, notices, onDraw, onEnter, onDeleted, onSay }: WithEngine & { onDraw: (id: string) => void; onSay: (text: string | null, undo?: boolean) => void; notices: ReactNode; level: string | null; selected: string | null; count: number; onEnter: (id: string) => void; onDeleted: () => void }) {
  const block = findBlock(plant, selected), material = plant.materials.find((m) => m.id === selected), stream = plant.streams.find((s) => s.id === selected), around = findBlock(plant, level);
  if (count > 1) return <div className={styles.propertiesHead}><span>Selection</span><h2>{count} elements</h2><p>Drag to move them together, or press Delete to remove them.</p></div>;
  if (material) {
    const side = material.role === 'raw_material' ? 'from' : 'to', used = plant.streams.find((s) => key(s[side]) === key({ material: material.id }));
    return <div key={material.id}><div className={styles.propertiesHead}><span>{material.role === 'product' ? 'Leaves the plant' : 'Enters the plant'}</span><h2>{material.role === 'product' ? 'Product' : 'Raw material'}</h2>{material.role === 'raw_material' && plant.substances.length > 0 && <MaterialBar plant={plant} values={engine.material(material.id, material.composition.basis)} />}{notices}</div>
      <Section title="General"><TextField label="Name" value={material.name} onCommit={(name) => edit((p) => updateMaterial(p, material.id, { name }))} /></Section>
      <MaterialNotes engine={engine} id={material.id} />
      {material.role === 'raw_material' && <RawMaterialProperties plant={plant} edit={edit} m={material} />}
      <Section title="Connection">{level === WHOLE ? <WholeConnections plant={plant} edit={edit} at={[{ spot: { material: material.id }, side, label: side === 'from' ? 'Send to' : 'Receive from' }]} /> : used ? <StreamRow plant={plant} edit={edit} stream={used} side={side} /> : <ConnectList plant={plant} edit={edit} level={null} side={side} end={{ material: material.id }} label={side === 'from' ? 'Send to' : 'Receive from'} />}</Section>
      <div className={styles.deleteRow}><button className={styles.danger} onClick={() => { if (!edit((p) => remove(p, [material.id]))) onDeleted(); }}>Delete {material.name}</button></div></div>;
  }
  if (stream) {
    const root = rootStream(plant, stream), outer = around !== null && stream.parent !== level, end = { boundary: stream.id }, side = 'block' in stream.to && stream.to.block === level ? 'from' : 'to';
    const inner = outer ? plant.streams.find((s) => s.parent === level && key(s[side]) === key(end)) : undefined;
    return <div key={stream.id}><div className={styles.propertiesHead}><span>Stream</span><h2>{root.name}</h2><p>{outer ? `It ${side === 'from' ? 'enters' : 'leaves'} ${around!.name}. Inside, it must ${side === 'from' ? 'go to' : 'come from'} one ${around!.level === 'stage' ? 'operation' : 'unit'}.` : root !== stream ? 'It continues a stream of the level above.' : 'Its flow, state and composition appear in Results once the plant is calculated.'}</p>{notices}</div>
      <Section title="General"><TextField label="Name" value={root.name!} onCommit={(name) => edit((p) => renameStream(p, stream.id, name))} /></Section>
      {outer && <Section title="Inside">{inner ? <StreamRow plant={plant} edit={edit} stream={inner} side={side} /> : <ConnectList plant={plant} edit={edit} level={level} side={side} end={end} label={side === 'from' ? 'Send to' : 'Receive from'} />}</Section>}
      {!outer && <div className={styles.deleteRow}><button className={styles.danger} onClick={() => { if (!edit((p) => remove(p, [stream.id]))) onDeleted(); }}>{root === stream ? 'Delete' : 'Disconnect'} stream {root.name}</button></div>}</div>;
  }
  if (block || around) { const b = (block ?? around)!; return <BlockProperties key={b.id} engine={engine} notices={notices} plant={plant} edit={edit} block={b} whole={level === WHOLE} onSay={onSay} onDraw={onDraw} inside={!block} onEnter={onEnter} onDeleted={onDeleted} />; }
  return <><div className={styles.propertiesHead}><span>Plant</span><h2>{plant.name}</h2><p>Select an element of the diagram to see and change its data.</p></div>
    <Section title="General"><TextField label="Name" value={plant.name} onCommit={(name) => edit((p) => renamePlant(p, name))} /></Section>
    <Section title="Contents"><dl className={styles.facts}><div><dt>Stages</dt><dd>{plant.blocks.filter((b) => b.level === 'stage').length}</dd></div><div><dt>Operations</dt><dd>{plant.blocks.filter((b) => b.level === 'operation').length}</dd></div><div><dt>Equipment</dt><dd>{plant.blocks.filter((b) => b.level === 'equipment').length}</dd></div></dl></Section></>;
}
