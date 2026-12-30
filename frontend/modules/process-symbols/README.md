# process-symbols

Equipment and stage symbols for process flow diagrams, drawn as SVG for this project. Needs React.

```tsx
<ProcessSymbol name="distillation_column" />         // own size
<ProcessSymbol name="pump" fit={20} />               // fits 20 px, for a list
PROCESS_SYMBOLS.pump.anchors.left                    // { x, y, side }: where a pipe touches it
```

The line takes the current text colour. Optional CSS variables: `--symbol-fill`, `--symbol-hot`, `--symbol-cold`.
The symbols are drawings: they carry no equation and no data.

Check: `node modules/process-symbols/verify_process_symbols.mjs` from `frontend/`.
