# office/ — the studio app (prototype)

The local app for Podcast Studio: the five screens of the flow and the isometric 3D office
from `docs/OFFICE_3D.md`. For now it runs **without the backend**: events come from
`public/demo-events.jsonl` and every other piece of data is mocked.

![The office, quality Frumos](docs/images/office-full.png)

![Ioana at work on the subtitles](docs/images/office-desk-working.png)

## Run

```bash
cd office
npm install
npm run dev          # http://localhost:5173
npm test             # vitest
npm run typecheck    # tsc, no emit
npm run build        # tsc + vite build into dist/
```

Dev aid: `http://localhost:5173/?preview=<seq>` applies the demo events up to that `seq` at once,
to look at the office in a given state (e.g. `?preview=30`: the rack pulsing while Radu does the diarization,
`?preview=41`: Radu's folder (Viziune) waiting at „Biroul tău”). `npm run demo:events` regenerates `public/demo-events.jsonl`
from `src/demo/timeline.ts`; a test fails if the file is out of date.

Screenshots without a browser window: `npm run shot` (options: `--name`, `--preview <seq>`,
`--quality low|high`, `--focus <character>`, `--size 1600x1000`). It starts its own Vite server,
renders with Playwright's headless Chromium (WebGL through SwiftShader, so ~1–2 min per shot on
the ThinkPad) and writes `shots/<name>.png`. `shots/` is git-ignored; a style reference image
may be kept there as a working copy, never committed.

Quality: the „Calitate: Rapid / Frumos” switch (top right), or `?quality=low|high`; the choice is
remembered per browser. "low" (Rapid) turns off shadows, soft shadows, the Environment and
post-processing (N8AO ambient occlusion, bloom, SMAA). The baked shading on the walls and floor
stays on in both. `?ao=debug` shows only the ambient occlusion, for tuning.

In shot mode (`?shot=1`) the scene stops its render loop once it is ready, so the
software-rendered page is idle while Playwright takes the screenshot.

Stack: Vite + React + TypeScript, `@react-three/fiber`, `@react-three/drei`, `zustand`.
Versions are pinned exactly in `package.json`. Post-processing on "high" only:
`@react-three/postprocessing` + `postprocessing`. Dev only: `playwright` (screenshots), `vitest`, `ajv` + `ajv-formats`
(validation of the demo events against `docs/event.schema.json`), `tsx` (runs the demo generator).

## Scope of this branch (`app-ui`)

- Only `office/` changes. `backend/`, `docs/`, `config/` and `CLAUDE.md` are not touched, because
  the backend work on the Mac (`m5-captions`) is not on GitHub yet.
- `docs/` is read-only from here. The schema test reads `../docs/event.schema.json` directly
  instead of keeping a copy.
- Notes and decisions about the app go in this file, not in `docs/`. What `docs/` should say
  after the merge is listed in `DOCS_NOTES_FOR_MAC.md`.

## The flow (screens)

1. **Episod nou** — choose or drop the episode folder.
2. **Import** — per-camera thumbnails, role, who appears, speaker names, microphones.
3. **Procesare** — the 3D office, driven by events.
4. **Aprobări** — shorts, formats, subtitle preset.
5. **Rezultate** — open in Final Cut, clips, report.

## Decisions

- **No router.** The flow is linear, so the current screen is a field in the zustand store.
- **Approvals:** the speaker→camera *mapping* approval (Radu, step Viziune) opens as a card over the office,
  at „Biroul tău”. The *shorts* approval has its own screen, **Aprobări**. Setup and mapping are
  mostly settled earlier, on the **Import** screen.
- **Approval content is not in the events** (as `docs/EVENTS.md` requires): the demo keeps it in
  `public/demo/approvals.json`. The event carries only `approval_id`.
- **The demo pauses** at `approval_requested` until the card is answered, then continues with the
  `approval_resolved` from the file. An "auto" option skips the wait, like `--yes`.
- **8 characters for 11 agents** (`src/layout.ts`). The pipeline steps and the agent ids in the
  events do not change; the office maps several agents to one character:

  | Character | Label (whole role) | Agents (events) | Label on a step |
  |---|---|---|---|
  | Ana | Recepție | `reception` | Ana · Recepție |
  | Ioana | Transcriere și subtitrări | `transcriber`, `captioner` | Ioana · Transcriere / Ioana · Subtitrări |
  | Radu | Cine vorbește | `diarizer`, `vision` | Radu · Cine vorbește / Radu · Viziune |
  | Victor | Montaj | `editor` | Victor · Montaj |
  | Elena | Shorts și texte | `clipper`, `copywriter` | Elena · Shorts / Elena · Texte |
  | Andrei | Randare | `producer` | Andrei · Randare |
  | Matei | Manager | `manager` | Matei · Manager |
  | Dana | Analiză | `analyst` | Dana · Analiză |

  - The store keeps state and the animation queue **per character**, and remembers the
    character's `activeAgent`. That is the step of its latest event, and the label shows it. When
    the character has not started yet, the label shows the whole role.
  - A `handoff` between two agents of the **same character** (diarizer → vision,
    clipper → copywriter) becomes a `switch_step` action: a short animation at the desk, no walk.
  - Tests check that every agent in `docs/event.schema.json` has exactly one character.
- **Layout: a road through the office, in flow order.** Entrance (front-right) → Ana at
  reception → Ioana → Radu (front row, going left) → Victor at the bend → Elena → Andrei (back
  row, going right) → Matei in the glass office (back-right corner) → the „Livrate” shelf, inside
  the glass office.
  - The road is drawn on the floor (`FLOW_PATH`), and the characters will walk along it.
  - Dana sits off the road, by the chart wall on the left.
  - „Biroul tău” sits in the middle of the bend, facing Elena, Andrei and Matei; approvals come
    from that side.
  - The server rack is on the back wall, on the left.
- **Furniture from primitives** for now (shared geometries and materials in `scene/materials.ts`).
  Kenney GLB models can replace them later, with `public/models/CREDITS.md`.
- **Desks face away from the camera** (`rot = PI`): the characters will sit with their backs to us,
  so the **live screens** face us. Each screen draws its step on a canvas: waveform (Ioana,
  transcription), subtitle lines (Ioana, subtitles), speaker lanes and face boxes (Radu),
  the timeline (Victor), vertical frames (Elena, Andrei), text cards with scores (Elena, texts),
  the job checklist (Matei), incoming files (Ana), a chart (Dana). Victor's desk is turned
  +0.5 rad at the bend; Ana's reception faces the entrance side.
- **Style** (`src/theme.ts`, from a cozy isometric reference used only as inspiration): a
  diorama cut — thick walls with a dark lavender cut top, a plank floor visible on its edge, the
  page in the same cream as the walls; warm daylight through windows with blinds, sun patches on
  the floor, soft shadows and AO on "high"; desk lamps and screens glow a little; frames, a clock
  with the real time, Victor's whiteboard, a coffee corner (sofa, cushions, low table, counter),
  a bookcase, a coat rack, poufs, patterned rugs. Everything is procedural (no GLB models yet);
  textures are drawn on canvases at start-up (`scene/textures.ts`).
- **Name tags on the desks** stay even after the characters arrive. They show whose desk it is
  while its owner is walking around.
- **"Livrate" before this job** is a mock value (3) until the server keeps the history.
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
