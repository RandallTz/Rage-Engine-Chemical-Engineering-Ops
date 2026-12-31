# whiteboard

Sheets that lie over a drawing of the page. A person draws, highlights, writes and puts pictures on each one, and shows, hides, orders and names them.

- `board.ts`: the document `rage.whiteboard` version 1 (`readBoard` is strict), its edits and its geometry. No browser needed.
- `storage.ts`: boards and pictures in IndexedDB; a file with sheets and pictures (`exportBoard`, `importSheets`). A stored board that cannot be read is never replaced by itself: `loadBoard` refuses it, `exportStored` gives it as it is, and the page asks before `deleteBoard`. Pictures are redrawn at up to 1800 pixels, so nothing of the original file is kept but its pixels.
- `index.tsx`: `Whiteboard` (the sheet in front, which takes the pointer), `SheetMarks` (another visible sheet), `BoardTools` and `SheetStack` (the sheets seen from the side, with live miniatures).

A sheet of kind `host` is drawn by the page, for example its diagram. The page gives the place and the scale of its drawing in `view`, so that the marks move with it. Each mark belongs to a `page`, a text that the owner chooses. Sheets do not move when elements of the page move.

Papers are set with `className={paperClass}` and `data-paper`, which give `--paper-color`, `--paper-rule` and `--paper-edge` to any element. The font is `--board-font`.

Packages: `react`. Check: `node modules/whiteboard/verify_whiteboard.mjs`.
