# line-chart

Lines on one pair of axes, drawn as SVG. Needs React 19 only.

```tsx
<LineChart label="Boiling temperature" x={{ label: 'Mole fraction', range: [0, 1] }} y={{ label: 'Temperature, °C' }}
  series={[{ id: 'liquid', label: 'Liquid', points: [[0, 100], [0.5, 80], null, [1, 78]] }]} marks={[{ x: 0.88, y: 78, label: 'Azeotrope' }]} />
```

- A null point, or one with a value that is not finite, leaves a gap; such a mark is not drawn. Nothing is smoothed, extrapolated or calculated.
- The pointer and the arrow keys read the drawn points; a screen reader hears them. Give also a table when every value matters.
- Tell the lines apart by `line` or `marks`, not only by `color`.
- Colours: `--chart-ink`, `--chart-paper`, `--chart-grid`, `--chart-muted`.

Check: `node modules/line-chart/verify_line_chart.mjs` from `frontend/`.
