# edit-history

Undo and redo for any immutable value. Needs React 19 only for the hook.

```ts
const edits = useEditHistory(() => initialDocument);
edits.set(nextDocument);                 // one step
edits.set(movedDocument, 'move:block1'); // consecutive edits of one group become one step
edits.undo(); edits.redo(); edits.reset(otherDocument);
```

`createHistory`, `record`, `undo` and `redo` are the same operations without React. The history keeps 200 steps.

Check: `node modules/edit-history/verify_edit_history.mjs` from `frontend/`.
