# process-equipment-3d

Process equipment built from its dimensions, for `../drawing-scene`: stirred tank reactor, distillation column, shell-and-tube exchanger, vertical flash drum, and pipe with elbows, flanges and a valve. The shapes are made here; none is copied. Needs React and three.js (MIT) only through `../drawing-scene`.

```ts
const kind = kindOf('stirred-tank'), values = { ...examples(kind), diameter: 1.8 };     // metres
const problems = check(kind, values);                                                   // [{ key, message }]: what cannot be drawn, by field
const { parts, dimensions, centers, nozzles } = build(kind, values, { cutaway: true }); // standing on y = 0
```

- **It sizes nothing** and carries no equation. The example values are examples, not recommendations. Flanges, bolts, supports, seams, motor and tray holes have no field: they are drawn in proportion, and no dimension is written for them.
- The refusals keep the drawing possible (an impeller inside its tank). They are not design rules.
- `nozzles` gives the middle of each flange face, its direction and its diameter, so that a pipe can be joined later.
- The cutaway takes out the quarter that faces the isometric view. Walls are not pierced behind a nozzle.
- A new piece is one `EquipmentKind` (`types.ts`) added to `EQUIPMENT`.

Check: `node modules/process-equipment-3d/verify_process_equipment_3d.mjs` from `frontend/`.
