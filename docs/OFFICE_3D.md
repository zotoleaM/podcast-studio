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
