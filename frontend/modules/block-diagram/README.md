# block-diagram

One level of a hierarchical diagram: blocks with connection points, orthogonal lines and a level path. It draws and reports gestures; the page owns the document. Needs React 19 and `@xyflow/react` 12 (MIT).

```tsx
<BlockDiagram label="Factory" nodes={nodes} edges={edges} path={[{ id: null, label: 'Factory' }, { id: 'line1', label: 'Line 1' }]}
  selection={ids} onSelect={setIds} onMove={save} onConnect={join} connectionProblem={(from, to) => null}
  onDelete={remove} onEnter={open} onLeave={open} onUndo={undo} onRedo={redo} onDropItem={add} />
```

- A node gives its size, its drawing (`content`) and its ports in pixels. `canEnter` allows opening it.
- `setDiagramItem(event, text)` starts a drag from a list; `onDropItem` receives that text and the position.
- A line that goes back and would lie over a node goes below the nodes, in a lane of its own, and keeps clear of the nodes beside its ends (`returns.ts`). The lanes are fitted together with the nodes.
- Undo and redo are callbacks: pair the diagram with `edit-history`.
- Each level opens fitted to the window. While the whole drawing is in view it stays in view when something is added or the window changes.
- `under` and `over` draw below and above the diagram, with its position and scale. `hidePath` leaves the level path to the page. `covered` is the width that a panel of the page covers on the right. `headroom` is the height covered at the top, and `footroom` the height kept free at the bottom when the drawing is fitted. `ground` chooses dots or lines and their distance; they move and scale with the drawing. The `note` of an edge writes lines above its label, for example the values of a stream. The `card` of an edge is a box of a given size, such as a small table, in the nearest free place beside its line; `reserved` lists parts that no card covers. `onActivate` reports every click on a node, and Enter on a selected node that cannot be opened.

| Action | Mouse | Keyboard |
|---|---|---|
| Select | Click; Ctrl or Shift adds; Shift and drag for an area | Tab, then Enter; Ctrl+A for all |
| Move | Drag | Arrow keys |
| Connect | Drag, or click one port and then another | Provided by the page |
| Open, leave a level | Double click; click the path | Enter on a selected block; Alt+Up |
| Delete, undo, redo | – | Delete; Ctrl+Z; Ctrl+Y or Ctrl+Shift+Z |

Colours: optional `--diagram-*` CSS variables, listed in `blockDiagram.module.css`.

Check: `node modules/block-diagram/verify_block_diagram.mjs` from `frontend/`.
