# OFFICE_3D — the animated office

## Style
- Isometric, bright, cream-white, light wood furniture, soft shadows. It looks like a scale model with toy figurines.
- "Chibi" characters built from primitives: head = large sphere, body = capsule, arms/legs = small capsules, eyes = black spheres, shoes = flattened spheres. `MeshToonMaterial` or `MeshStandardMaterial` materials with high roughness. No external models for characters.
- Each character has a shirt color and a simple hairstyle (sphere/hemisphere of another color) so that they are different.
- Furniture: Kenney "Furniture Kit" (CC0, GLB) or simple primitives. The assets in `office/public/models/`, with the source and license in `office/public/models/CREDITS.md`.

## The scene
- `OrthographicCamera` at ~45° on Y and ~35° on X, adjustable zoom, `OrbitControls` with limited rotation.
- Large floor with a discreet grid; the desks arranged in an open space:
  - Reception (Ana) near the entrance
  - row of desks: Ioana, Radu, Cristi, Sorina, Victor, Elena, Andrei, Bianca
  - glass desk for Matei (manager)
  - Dana's desk (analyst) near a wall with charts (the agreement score and the shorts statistics)
  - **„Biroul tău” ("Your Desk")**: an empty desk with a chair, where agents come when they need a decision
  - a server rack (decor; pulses when a local model is running)
  - a shelf with „livrate” ("delivered") boxes that grows with each finished job
- Labels above the head with `<Html>` from drei: `Nume · rol` ("Name · role"), plus the message bubble and the progress bar.

## Animations (mapped from events, see `docs/EVENTS.md`)
- `idle`: light breathing (scale Y ±2%), looking around.
- `task_started`/`progress`: seated, arms moving alternately (typing), monitor on.
- `handoff`: stands up, walks a predefined route (waypoints, not pathfinding) to the `handoff_to` desk, leaves a folder, goes back.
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
  - *Mapping* (Cristi): the thumbnail of the face from each camera + the name of the proposed speaker; I choose from a dropdown.
  - *Shorts* (Elena + Matei): the list of proposed clips with hook, duration, reason and video preview (from `work/<job>/shorts/previews/`, rendered at low resolution by `producer` before approval); I check them, adjust start/end, choose the formats and the subtitle preset.
- **Report panel**: the setup mode, % of the episode with high confidence, the warnings, what would improve the result.

## Frontend architecture
```
office/src/
  main.tsx, App.tsx
  store/agents.ts        # zustand: the state of each agent + the animation queue
  net/socket.ts          # WebSocket with reconnection; applies snapshot + events
  scene/Office.tsx       # camera, lights, floor, layout
  scene/Desk.tsx
  scene/Character.tsx    # the character from primitives + animations
  scene/paths.ts         # waypoints between desks
  ui/TopBar.tsx, ui/EventFeed.tsx, ui/AgentPanel.tsx, ui/ReportPanel.tsx
  ui/approvals/SetupCard.tsx, MappingCard.tsx, ShortsCard.tsx
  net/api.ts             # REST: approvals, jobs, search
  layout.ts              # the positions of the desks + the characters' colors
```
- No backend → demo mode with a `public/demo-events.jsonl` file played locally.
- Performance: target 60 fps on the MacBook; shared geometries, `instancedMesh` for repeated objects.

## Planned: the new steps in the office
Not built yet. `office/` lives on the `app-ui` branch; nothing there changes until that branch is merged. On `app-ui` the 11 agents are being mapped onto **8 characters**, with the desks in the order of the flow (`office/DOCS_NOTES_FOR_MAC.md` there); this branch doesn't have those notes yet, so the proposal below is written against the 11 agents of `docs/SPEC.md` and must be mapped onto the 8 characters at the merge (`docs/ROADMAP.md`).

| New step | Agent / character | Why | In the scene |
|---|---|---|---|
| Import from cards, links, services (`docs/IMPORT.md`), phone upload by QR (`docs/MUSIC_LIVE.md` §3) | `reception` · **Ana** | she already receives the footage and detects the setup | a card reader on her desk; a QR stand at reception when the upload page is open |
| Music analysis: moments, beat, structure, audience reaction (`docs/MUSIC_LIVE.md` §1) | `diarizer` · **Radu**, who becomes "audio" (who speaks + what the sound is) | it is audio analysis on the same reference audio; no new agent for a mode that replaces speaker detection | a waveform with beats on his monitor in music mode |
| Phone quality score, logo in frame (`docs/SPONSOR_REPORT.md` part 2) | `vision` · **Cristi** | frame analysis is his | — |
| Cut on the beat, recap edit | `editor` · **Victor** | the same role, other rules | — |
| Clips per song | `clipper` · **Elena** | choosing the moments (by energy, deterministic) | — |
| Export per platform: render, safe zones, check, cover (`docs/PLATFORM_EXPORT.md`) | `producer` · **Andrei** | rendering is his; the check is part of the render | phone-shaped frames on his desk, one per platform |
| Platform descriptions, translated subtitles (`docs/SUBTITLES.md`) | `copywriter` · **Bianca** / `captioner` · **Sorina** | text from the LLM / subtitle cards | — |
| Posting calendar (`docs/CALENDAR.md`) | `copywriter` · **Bianca** in the first version | the plan is mostly texts and order; a planner without posting doesn't justify a new character | a wall calendar behind her desk that fills with the posts |
| Sponsor report (`docs/SPONSOR_REPORT.md`) | `analyst` · **Dana** | reports and counts are hers; Cristi gives her the logo detections | a "Sponsori" panel on her chart wall |

- **No new character now.** A new one is needed only with automatic posting (`docs/FUTURE_IDEAS.md`, "the one who posts"): that agent talks to the outside world, needs its own approvals and its own place (e.g. by the window, with a "programat" ("scheduled") board). Its name is chosen then, not from The Office.
- New approval cards at "Your Desk": song names (Radu/Elena), the calendar (Bianca), the platform check (Andrei), the artist preset at Import (Ana).
