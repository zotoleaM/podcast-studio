# office/ — the studio app (prototype)

The local app for Podcast Studio: the five screens of the flow and the isometric 3D office
from `docs/OFFICE_3D.md`. For now it runs **without the backend**: events come from
`public/demo-events.jsonl` and every other piece of data is mocked.

## Run

```bash
cd office
npm install
npm run dev          # http://localhost:5173
npm test             # vitest
npm run typecheck    # tsc, no emit
npm run build        # tsc + vite build into dist/
```

Stack: Vite + React + TypeScript, `@react-three/fiber`, `@react-three/drei`, `zustand`.
Versions are pinned exactly in `package.json`. Dev only: `vitest`, `ajv` + `ajv-formats`
(validation of the demo events against `docs/event.schema.json`), `tsx` (runs the demo generator).

## Scope of this branch (`app-ui`)

- Only `office/` changes. `backend/`, `docs/`, `config/` and `CLAUDE.md` are not touched, because
  the backend work on the Mac (`m5-captions`) is not on GitHub yet.
- `docs/` is read-only from here. The schema test reads `../docs/event.schema.json` directly
  instead of keeping a copy.
- Notes and decisions about the app go in this file, not in `docs/`.

## The flow (screens)

1. **Episod nou** — choose or drop the episode folder.
2. **Import** — per-camera thumbnails, role, who appears, speaker names, microphones.
3. **Procesare** — the 3D office, driven by events.
4. **Aprobări** — shorts, formats, subtitle preset.
5. **Rezultate** — open in Final Cut, clips, report.

## Decisions

- **No router.** The flow is linear, so the current screen is a field in the zustand store.
- **Approvals:** the speaker→camera *mapping* approval (Cristi) opens as a card over the office,
  at „Biroul tău”. The *shorts* approval has its own screen, **Aprobări**. Setup and mapping are
  mostly settled earlier, on the **Import** screen.
- **Approval content is not in the events** (as `docs/EVENTS.md` requires): the demo keeps it in
  `public/demo/approvals.json`. The event carries only `approval_id`.
- **The demo pauses** at `approval_requested` until the card is answered, then continues with the
  `approval_resolved` from the file. An "auto" option skips the wait, like `--yes`.
- **Mock types for `setup.json` are provisional.** The backend shape may still change on
  `m5-captions`.

## Open decisions

### Getting the episode folder's path
The backend is a local Python server and needs the **absolute path** of the episode folder.
A browser page cannot get that: drag & drop and `<input webkitdirectory>` expose only file names
and relative paths, never where the folder is on disk. The prototype only lists the dropped files.
Two ways forward, to decide when the server exists:

- **Local endpoint:** the server exposes its own folder browser (e.g. `GET /fs?path=...`, limited
  to configured roots such as `~/Movies`, `samples/`) and the UI shows a picker, or the path is
  pasted into a text field. No packaging, but the picker is not the native one.
- **Tauri wrapper:** package the app as a Mac app; the native dialog/drop gives the real path,
  and Tauri can also start/stop the Python server and call `open -a "Final Cut Pro"`. Native
  feel, but it adds a Rust toolchain and app packaging.
