# document-store

Saves versioned documents in browser storage, one entry per document. No dependencies.

- The strict reader you pass runs when a document is saved, loaded or imported.
- A document over the size limit, or a full browser storage, gives a `DocumentStoreError` (`too_large`, `full`) and leaves the previous copy untouched.
- Saving over a copy changed in another window gives `conflict`; if it was deleted there, `missing`; if it cannot be read, `invalid`. Pass `force` to write in any of the three cases.
- A saved entry that cannot be read stays in `list()` with its error; `raw()` returns its text.

```ts
const store = createDocumentStore({ storage: () => localStorage, prefix: 'app.notes.v1.', noun: 'note', read: readNote, id: (n) => n.id, name: (n) => n.title });
const saved = store.save(note, null);
store.save(changed, saved.stamp);
downloadText('note.json', store.exportText(note));
const imported = store.importText(await file.text());
```

Check: `node modules/document-store/verify_document_store.mjs` from `frontend/`.
