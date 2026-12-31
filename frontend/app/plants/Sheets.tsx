'use client';
import { useMemo, useRef, useState, type ReactNode } from 'react';
import type { DiagramEdge, DiagramNode } from '../../modules/block-diagram';
import { downloadText } from '../../modules/document-store';
import { appendSheets, boundsOf, exportBoard, exportStored, importSheets, SheetStack, union } from '../../modules/whiteboard';
import type { Plant } from './document/contract';
import { WHOLE } from './document/whole';
import { modelCards } from './ModelSheet';
import { plantDiagram } from './plantDiagram';
import { plantFileName } from './plantStore';
import System from './System';
import { MODEL_SHEET, PLANT_SHEET, type PlantBoard } from './useBoard';
import styles from './plants.module.css';

/** The pile of sheets beside the board: the plant, its mathematics and what the person draws. */
export default function Sheets({ plant, board, page, front, onFront, nodes, edges, onSee, onSay }: { onSee: (whole: boolean) => void; plant: Plant; board: PlantBoard; page: string; front: string; onFront: (id: string) => void; nodes: DiagramNode[]; edges: DiagramEdge[]; onSay: (text: string, undo?: () => void) => void }) {
  const file = useRef<HTMLInputElement>(null), { problem } = board, cards = useMemo(() => modelCards(nodes, plant.blocks), [nodes, plant.blocks]);
  const whole = page === WHOLE;
  // The other way of seeing the plant, as another plane of the pile.
  const planes = useMemo(() => {
    const plane = (id: string, name: string, current: boolean, seen: { nodes: DiagramNode[]; edges: DiagramEdge[] }) => {
      const box = union(seen.nodes.map((n) => ({ x: n.position[0], y: n.position[1], width: n.width, height: n.height }))) ?? { x: 0, y: 0, width: 600, height: 420 }, size = Math.max(box.width, box.height), pad = size * 0.06 + 10, middle = new Map(seen.nodes.map((n) => [n.id, [n.position[0] + n.width / 2, n.position[1] + n.height / 2]]));
      return { id, name, current, onOpen: () => onSee(id === 'equipment'), extent: { x: box.x - pad, y: box.y - pad, width: box.width + pad * 2, height: box.height + pad * 2 }, drawing: <g fill="#fff" stroke="#000" strokeWidth={size / 90}>
        {seen.edges.map((e) => { const a = middle.get(e.from.node), b = middle.get(e.to.node); return a && b ? <line key={e.id} x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} /> : null; })}{seen.nodes.map((n) => <rect key={n.id} x={n.position[0]} y={n.position[1]} width={n.width} height={n.height} />)}</g> };
    };
    const here = { nodes, edges };
    return { [PLANT_SHEET]: [plane('equipment', 'Equipment', whole, whole ? here : plantDiagram(plant, WHOLE, [])), plane('stages', 'Stages', !whole, whole ? plantDiagram(plant, null, []) : here)] };
  }, [plant, nodes, edges, whole, onSee]);
  const { extent, hosts } = useMemo(() => {
    const rects = nodes.map((n) => ({ x: n.position[0], y: n.position[1], width: n.width, height: n.height })), marks = board.board.sheets.flatMap((s) => s.marks.filter((m) => m.page === page).map(boundsOf));
    const all = union([...rects, ...marks]) ?? { x: 0, y: 0, width: 600, height: 420 }, pad = Math.max(all.width, all.height) * 0.06 + 10, line = Math.max(all.width, all.height) / 90;
    const written: ReactNode = <g stroke="#1f5fa8" strokeWidth={line}>{cards.flatMap((c) => { const n = nodes.find((x) => x.id === c.block.id)!; return [0, 1, 2].map((k) => <line key={`${c.block.id}${k}`} x1={n.position[0]} x2={n.position[0] + n.width * [1, 0.7, 0.85][k]} y1={n.position[1] + n.height * (0.2 + k * 0.3)} y2={n.position[1] + n.height * (0.2 + k * 0.3)} />); })}</g>;
    return { extent: { x: all.x - pad, y: all.y - pad, width: all.width + pad * 2, height: all.height + pad * 2 }, hosts: { [MODEL_SHEET]: written } };
  }, [nodes, cards, board.board, page]);
  const [asking, setAsking] = useState(false), unread = problem?.code === 'invalid', fileName = plantFileName(plant).replace('.plant.json', '.sheets.json');
  const attempt = (work: Promise<void>) => void work.catch((e: Error) => onSay(e.message)), sheets = board.board.sheets;
  async function bring(input: HTMLInputElement) {
    const chosen = input.files?.[0]; if (!chosen) return; const text = await chosen.text(); input.value = '';
    const next = await importSheets(text, board.board), added = next.sheets.filter((s) => !sheets.some((x) => x.id === s.id)), wrong = board.change((b) => appendSheets(b, added)); if (wrong) onSay(wrong);
  }
  return (
    <div className={styles.sheets}>
      <h3>Sheets</h3>
      {problem && <div role="alert"><System state="wrong" block>{problem.message}</System>{problem.code === 'conflict' ? <><button type="button" className={styles.link} onClick={board.replace}>Keep these</button> <button type="button" className={styles.link} onClick={() => void board.reload()}>Open the others</button></>
        : unread ? <><button type="button" className={styles.link} onClick={() => attempt(exportStored(plant.id).then((t) => { if (t) downloadText(fileName, t); }))}>Export what is stored</button> {board.ready ? <button type="button" className={styles.link} onClick={board.replace}>Replace it with these</button>
          : asking ? <><System block>The stored sheets and their pictures will be deleted. This cannot be undone.</System><button type="button" className={styles.link} onClick={() => { setAsking(false); void board.startOver(); }}>Delete them and start over</button> <button type="button" className={styles.link} onClick={() => setAsking(false)}>Keep them</button></> : <button type="button" className={styles.link} onClick={() => setAsking(true)}>Start over</button>}</>
        : <button type="button" className={styles.link} onClick={board.ready ? board.retry : () => void board.reload()}>Try again</button>}</div>}
      <SheetStack board={board.board} page={page} front={front} extent={extent} hosts={hosts} planes={planes} onFront={onFront} onProblem={onSay}
        onBoard={(f, group) => { const before = new Set(sheets.map((s) => s.id)), wrong = board.change((b) => { const next = f(b); next.sheets.forEach((s) => before.delete(s.id)); return next; }, group); if (wrong) onSay(wrong); else if (before.size) onSay('The sheet was deleted.', board.undo); }} />
      <div className={styles.sheetFiles}><button type="button" disabled={!board.ready} onClick={() => attempt(exportBoard(board.board).then((t) => downloadText(fileName, t)))}>Export the sheets</button><button type="button" disabled={!board.ready} onClick={() => file.current?.click()}>Import sheets</button>
        <input ref={file} type="file" accept=".json,application/json" hidden aria-label="File of sheets" onChange={(e) => attempt(bring(e.currentTarget))} />
        <small>The file of the plant does not include them.</small></div>
    </div>
  );
}
