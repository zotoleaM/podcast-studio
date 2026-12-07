# OFFICE_3D — the animated office

## Style: a cozy diorama
- **A diorama cut**: a 20×15 m room, thick walls with a dark lavender cut top, a plank floor visible on its edge, the page background in the same cream as the walls. It looks like a scale model with toy figurines.
- Warm daylight through windows with blinds, sun patches on the floor, baked corner shading; desk lamps and screens glow a little.
- Decor: frames, a clock with the real time, a whiteboard, a coffee corner (sofa, cushions, low table, counter), a bookcase, a coat rack, poufs, patterned rugs, procedural plants.
- **Everything is procedural for now**, the furniture included: shared geometries and materials in `scene/materials.ts`, textures drawn on canvases at start-up (`scene/textures.ts`). Kenney GLB furniture stays an option for later, with the source and license in `office/public/models/CREDITS.md`.
- Palette, character colors and quality presets in `office/src/theme.ts`.
- **Quality switch „Calitate: Rapid / Frumos”** (or `?quality=low|high`, remembered per browser). Rapid turns off shadows, the Environment and post-processing (N8AO, bloom, SMAA); the baked shading stays.
- A cozy isometric render was used only as a style reference; it is not in the repo and must not be.

## Characters: 11 agents, 8 characters
The pipeline keeps its 11 agents and their ids in the events (`docs/EVENTS.md` and `event.schema.json` don't change). The office shows 8 characters; three of them do two consecutive steps. The mapping is in `office/src/layout.ts`, and a test checks that every agent of the schema has exactly one character.

| Character | Agents (ids in events) | Label |
|---|---|---|
| Ana | `reception` | Ana · Recepție |
| Ioana | `transcriber`, `captioner` | Ioana · Transcriere / Ioana · Subtitrări |
| Radu | `diarizer`, `vision` | Radu · Cine vorbește / Radu · Viziune |
| Victor | `editor` | Victor · Montaj |
| Elena | `clipper`, `copywriter` | Elena · Shorts / Elena · Texte |
| Andrei | `producer` | Andrei · Randare |
| Matei | `manager` | Matei · Manager |
| Dana | `analyst` | Dana · Analiză |

- The state and the animation queue are kept **per character**, with its `activeAgent` (the step of its latest event, shown in the label; before its first event the label shows the whole role).
- The chibi character from primitives (`scene/Character.tsx`): sphere head, capsule body and limbs, sphere eyes and shoes, matte `MeshStandardMaterial`. Each character has its own shirt color, hairstyle (`short`, `bob`, `bun`, `long`, `curly`, `side`), skin and trouser color (`CHARACTER_COLORS` in `theme.ts`). No external models for characters.
- `scene/CharacterLabel.tsx`: „Nume · pas” over the head, the message bubble (log 3 s, others 4–6 s), the progress bar, and a sticky "!" (yellow = warning, red = error, jumping).
- **Prototype, in progress:** only Ioana has a character yet, to choose the view before doing all eight: `?view=back` (default: back to the camera, screen visible) or `?view=profile` (desk turned 135°, monitor angled ~30° to the camera, three-quarter face). **Not decided yet.**

## The scene
- `OrthographicCamera` at ~45° on Y and ~35° on X, adjustable zoom, `OrbitControls` with limited rotation.
- **Desks in the order of the flow**, along a road drawn on the floor (`FLOW_PATH`) that the characters will walk:
  entrance (front-right) → Ana at reception → Ioana → Radu (front row, going left) → Victor at the bend → Elena → Andrei (back row, going right) → Matei in the glass office (back-right corner) → the „Livrate” ("delivered") shelf, inside the glass office, which grows with each finished job.
  - Dana sits off the road, by the chart wall on the left (the agreement score and the shorts statistics).
  - **„Biroul tău” ("Your Desk")** sits in the middle of the bend, facing Elena, Andrei and Matei: where agents come when they need a decision.
  - The server rack (pulses when a local model is running) is on the back wall, on the left.
- **Desks face away from the camera** (`rot = PI`): the characters sit with their backs to us and the **live screens** face us. Each screen draws its step on a canvas: waveform (transcription), subtitle lines (subtitles), speaker lanes and face boxes (who speaks / vision), the timeline (Victor), vertical frames (Elena, Andrei), text cards with scores (texts), the job checklist (Matei), incoming files (Ana), a chart (Dana). Victor's desk is turned +0.5 rad at the bend; Ana's reception faces the entrance.
- Name tags on the desks stay after the characters arrive, so a desk shows whose it is while its owner walks around.
- Labels above the head with `<Html>` from drei (see "Characters").

## Animations (mapped from events, see `docs/EVENTS.md`)
- `idle`: light breathing (scale Y ±2%), looking around.
- `task_started`/`progress`: seated, arms moving alternately (typing), monitor on.
- `handoff`: stands up, walks along the road (waypoints, not pathfinding) to the `handoff_to` desk, leaves a folder, goes back. A `handoff` between two agents of the **same character** (diarizer → vision, clipper → copywriter) is a `switch_step`: a short animation at the desk, no walk.
- `warning`: yellow "!", the message reaches the report panel.
- `approval_requested`: the agent walks to „Biroul tău” ("Your Desk"), leaves a pulsing folder; click → the approval card. After `approval_resolved` it goes back.
- `error`: red "!" that jumps above the head.
- `job_done`: Matei raises both arms; a new box appears on the shelf.
- Animations are put into a queue per character, so that they don't overlap (e.g. a handoff isn't interrupted by a progress).

## UI over the scene
- Top bar: the studio name, the current job, „Livrate: N” ("Delivered: N").
- Side panel (collapsible): the list of recent events; click on a character → the agent's details (latest messages, the file produced).
- Replay mode: dropdown with old jobs + speed (1×, 4×, 16×).
- **Approval cards** (`ui/approvals/`):
  - *Setup* (Ana): what it detected (cameras, microphones, speakers, mode A–D), warnings; I confirm or correct the mapping.
  - *Mapping* (Radu, step Viziune): the thumbnail of the face from each camera + the name of the proposed speaker; I choose from a dropdown. It opens as a card over the office, at „Biroul tău”.
  - *Shorts* (Elena + Matei), on its own screen **Aprobări** (`docs/SPEC.md`, "Direction"): the list of proposed clips with hook, duration, reason and video preview (from `work/<job>/shorts/previews/`, rendered at low resolution by `producer` before approval); I check them, adjust start/end, choose the formats and the subtitle preset.
- **Report panel**: the setup mode, % of the episode with high confidence, the warnings, what would improve the result.

## Frontend architecture
What exists (`office/`, see `office/README.md`):
```
office/src/
  main.tsx, App.tsx
  layout.ts              # the 8 characters, agent → character, desk positions, FLOW_PATH
  theme.ts               # palette, character colors, quality presets
  events/types.ts        # event types (checked against docs/event.schema.json in a test)
  events/player.ts       # replay of an event list, with speeds and the pause at approvals
  store/agents.ts        # zustand: state + animation queue per character
  store/settings.ts      # quality, view
  demo/timeline.ts       # the demo job → public/demo-events.jsonl (npm run demo:events)
  scene/Office.tsx       # camera, lights, post-processing, layout
  scene/Room.tsx, Desk.tsx, YourDesk.tsx, Decor.tsx, Props.tsx, Plants.tsx, Box.tsx
  scene/Character.tsx, CharacterLabel.tsx
  scene/materials.ts, textures.ts, screens.ts   # shared materials, canvas textures, live screens
  ui/QualityToggle.tsx
office/scripts/shot.ts   # headless screenshots (npm run shot)
office/tests/            # vitest: layout, player, store, events vs. the schema
```
Still to build (milestones 7–8, 18): `net/socket.ts` (WebSocket with snapshot), `net/api.ts` (approvals, jobs, search), the screens of the flow, the approval cards, the event feed, the agent and report panels, the walks along `FLOW_PATH`.
- No backend → demo mode with `public/demo-events.jsonl` played locally.
- Performance: target 60 fps on the MacBook; shared geometries and materials, `instancedMesh` for repeated objects, the Rapid quality for slow machines.

## Planned: the new steps in the office
Not built yet. A proposal for the planned steps (`docs/ROADMAP.md`, milestones 11–24), on the 8 characters above.

| New step | Agent / character | Why | In the scene |
|---|---|---|---|
| Import from cards, links, services (`docs/IMPORT.md`), phone upload by QR (`docs/MUSIC_LIVE.md` §3) | `reception` · **Ana** | she already receives the footage and detects the setup | a card reader on her desk; a QR stand at reception when the upload page is open |
| Music analysis: moments, beat, structure, audience reaction (`docs/MUSIC_LIVE.md` §1) | `diarizer` · **Radu**, a third step „Audio” next to Cine vorbește and Viziune | it is audio analysis on the same reference audio; no new agent for a mode that replaces speaker detection | a waveform with beats on his monitor in music mode |
| Phone quality score, logo in frame (`docs/SPONSOR_REPORT.md` part 2) | `vision` · **Radu** (Viziune) | frame analysis is his | — |
| Cut on the beat, recap edit | `editor` · **Victor** | the same role, other rules | — |
| Clips per song | `clipper` · **Elena** | choosing the moments (by energy, deterministic) | — |
| Export per platform: render, safe zones, check, cover (`docs/PLATFORM_EXPORT.md`) | `producer` · **Andrei** | rendering is his; the check is part of the render | phone-shaped frames on his desk, one per platform |
| Platform descriptions, translated subtitles (`docs/SUBTITLES.md`) | `copywriter` · **Elena** (Texte) / `captioner` · **Ioana** (Subtitrări) | text from the LLM / subtitle cards | — |
| Posting calendar (`docs/CALENDAR.md`) | `copywriter` · **Elena** (Texte) in the first version | the plan is mostly texts and order; a planner without posting doesn't justify a new character | a wall calendar behind her desk that fills with the posts |
| Sponsor report (`docs/SPONSOR_REPORT.md`) | `analyst` · **Dana** | reports and counts are hers; Radu (Viziune) gives her the logo detections | a "Sponsori" panel on her chart wall |

- **No new character now.** A new one is needed only with automatic posting (`docs/FUTURE_IDEAS.md`, "the one who posts"): that agent talks to the outside world, needs its own approvals and its own place (e.g. by the window, with a "programat" ("scheduled") board). Its name is chosen then, not from The Office.
- New approval cards at "Your Desk": song names (Radu/Elena), the calendar (Elena), the platform check (Andrei), the artist preset at Import (Ana).
