# unsaved-changes

Keeps edits that could not be saved from being lost. Needs React 19 and `react-dom`.

- `useLeaveGuard(settle, onBlocked)`: before a reload, a close or a link, calls `settle`. If it returns false, the browser asks (reload, close) or the link is stopped and `onBlocked` receives its address.
- `createHolder()`: keeps documents in memory when an editor closes without saving, for example with the Back button, which a page cannot stop. While it holds something, the browser asks before closing the page.
- `commitFocusedField()`: makes a field that writes on blur write now.
- `isTextEditing(target)`: true where Ctrl+Z belongs to the browser.

```ts
useLeaveGuard(() => { commitFocusedField(); return save(); }, (address) => setLeaving(address));
```

A stopped link is any same-site link of the page, whoever drew it. Navigation from code is not seen: call `settle` first. In a browser without the Navigation API, text still in a field can be lost with Back.

Check: `node modules/unsaved-changes/verify_unsaved_changes.mjs` from `frontend/`.
