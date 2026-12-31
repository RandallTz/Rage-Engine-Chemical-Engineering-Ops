# field-map

A quantity on a rectangular two-dimensional mesh: one colour for each cell, contour lines with their values, a scale with its unit, and the value under the pointer or the arrow keys. Needs React 19 only.

```tsx
<FieldMap label="Temperature" unit="K" x={{ label: 'x, m', edges: [0, 0.1, 0.2] }} y={{ label: 'y, m', edges: [0, 0.05, 0.1] }}
  values={[[300, 310], [320, 330]]} cut={{ along: 'x', at: 0.025 }} onPick={({ i, j }) => show(i, j)} />
```

- `values[i][j]` belongs to the cell i along x and j along y. The cells may have different sizes. A null value, or one that is not finite, leaves its cell empty and has no contour.
- The colours are those of the cells, not smoothed. The contour lines interpolate between cell centres, so they stop half a cell before the sides.
- `scale="diverging"` is for a signed quantity: zero has the neutral colour.
- `range` fixes the limits of the colours and the levels of the lines, so that several maps can be compared, for example at different instants.
- The body keeps its proportions; when it would be too thin to read, a text says that it does not.
- `cut` marks the row or column of a profile, and `onPick` returns the cell chosen with a click or Enter.
- Colours of the frame and texts: `--field-ink`, `--field-paper`, `--field-muted`.

Check: `node modules/field-map/verify_field_map.mjs` from `frontend/`.
