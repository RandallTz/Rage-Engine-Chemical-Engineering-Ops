# drawing-scene

Solids in a parallel (isometric) view with their dimensions, as in a drafting textbook, in a style that can be changed. Needs React 19 and [three.js](https://threejs.org) (npm `three`, MIT licence), which is loaded only when a scene is on the page.

```tsx
const tank = { id: 'tank', name: 'Tank', parts: [{ id: 'shell', name: 'Shell', meshes: [cylinder(0.5, 0, 2)] }],
  dimensions: [{ id: 'height', name: 'Height', value: 2, kind: 'linear', places: [{ from: [0.5, 0, 0], to: [0.5, 2, 0], away: [1, 0, 0] }] }], centers: [{ from: [0, 0, 0], to: [0, 2, 0] }] };
<DrawingScene ref={scene} label="Tank" objects={[tank]} style={STYLES.drawing} selected={selected} onSelect={setSelected} format={(m) => `${m * 1000}`} />
scene.current.look('front'); await scene.current.png(); scene.current.svg('Tank');
```

- Metres, with y upwards. Keep `objects` and their `parts` the same while nothing changes: a new list is prepared again.
- `geometry.ts` gives the shapes, the vectors and the types alone, without React, styles or three.js.
- **Shapes** (`mesh.ts`): `cylinder`, `tube`, `revolve`, `shell` (a wall with one part cut out), `plate`, `box`, `pipe`, `neck` (a stub with the true curve where it meets another surface), `place`. No union or subtraction of solids: where two of them cross, no line is drawn unless a shape makes it.
- **Dimensions** (`dimensions.ts`): `linear`, `diameter`, `centers` (C to C), `leader-diameter`, `radius`. Give several `places`: the one whose plane faces the eye is used, and none when all are seen from their edge. The value is written as given, never measured or calculated. A dimension that finds no free place is left out. With several objects, only the selected one shows its dimensions.
- **Styles** (`style.ts`) are data: `drawing`, `shaded`, `blueprint`, or your own `DrawingStyle`. They never change a shape.
- **Lines.** Sharp edges, and the smooth edges that are the outline from the present view, are drawn as lines of constant width on the screen, compared at their middle with the depth of the surfaces. Edges found on the finished picture (depth) were tried first on the same drawing: uneven width, jagged, and lost where two faces are close. Set `near` on a mesh inside a thin wall, and `size` on small details that must disappear from afar.
- **Known limit of the lines.** A line that lies almost exactly behind the edge of a surface can show a few dots. The test looks at the middle of the line and 0.75 pixels to each side; the middle alone breaks the outlines. Look at the pictures after a change of this test: the checks do not notice broken outlines.
- **Pictures.** PNG as on the screen, three times finer. SVG has lines and dimensions only, without the colour of the faces.
- Mouse, touch and keyboard (described to screen readers). Without WebGL the scene says so. If the graphics card closes the drawing, the scene says that, and `png` and `svg` throw until it is back. When it leaves the page it gives back the memory of the graphics card.

Checks: `node modules/drawing-scene/verify_drawing_scene.mjs` from `frontend/`; in the browser, `app/equipment-3d/verify_equipment_screen.mjs`.
