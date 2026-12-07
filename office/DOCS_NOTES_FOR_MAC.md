# Notes for the Mac: what `docs/` should say after merging `app-ui`

The `app-ui` branch changes only `office/`; `docs/` is read-only from here (see `office/README.md`,
"Scope of this branch"). These are the decisions made on `app-ui` that `docs/` does not reflect yet.
Apply them on the Mac when `app-ui` and `m5-captions` meet `main`, then delete this file.

Last updated: 2026-12-07, at commit `0723944` (character prototype on Ioana's desk).

## 1. Eight characters for eleven agents

The pipeline keeps its **11 agents** and their ids in the events (`docs/EVENTS.md`,
`event.schema.json` do not change). The office shows **8 characters**; three of them do two
consecutive steps. Mapping in `office/src/layout.ts`, tested against the schema.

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

**Cristi, Sorina and Bianca are gone.** To update:

- `docs/SPEC.md` (agents table, lines ~35–40): `vision` → Radu, `captioner` → Ioana,
  `copywriter` → Elena. Possibly add a "Character" column, or a note that one character can play
  two agents.
- `docs/VISION.md` line 3: Agent `vision` (**Radu**).
- `docs/SUBTITLES.md` line 3: Agent `captioner` (**Ioana**).
- `docs/SETUP_DETECTION.md` line ~72: „Ana/Cristi” → „Ana/Radu”.
- `docs/OFFICE_3D.md` lines 13 and 37 (see §2 and §4).
- A `handoff` between two agents of the same character (diarizer → vision, clipper → copywriter)
  is a `switch_step` in the office: a short animation at the desk, no walk. Worth one line in
  `OFFICE_3D.md` under "Animations".

## 2. Desks in the order of the flow

Replace the "row of desks" in `docs/OFFICE_3D.md` § The scene with a road through the office,
drawn on the floor (`FLOW_PATH`), that the characters will walk along:

entrance (front-right) → Ana at reception → Ioana → Radu (front row, going left) → Victor at the
bend → Elena → Andrei (back row, going right) → Matei in the glass office (back-right corner) →
the „Livrate” shelf, inside the glass office.

- Dana sits off the road, by the chart wall on the left.
- „Biroul tău” sits in the middle of the bend, facing Elena, Andrei and Matei.
- The server rack is on the back wall, on the left.
- Desks face away from the camera (`rot = PI`), so the characters sit with their backs to us and
  the **live screens** face us (each screen draws its step: waveform, subtitle lines, speaker
  lanes, timeline, vertical frames, text cards, checklist, incoming files, chart).
  Victor's desk is turned +0.5 rad at the bend; Ana's reception faces the entrance.

## 3. Style: a cozy diorama

Replace/extend `docs/OFFICE_3D.md` § Style:

- A **diorama cut**: a 20×15 m room, thick walls with a dark lavender cut top, a plank floor
  visible on its edge, the page background in the same cream as the walls.
- Warm daylight through windows with blinds, sun patches on the floor, baked corner shading;
  desk lamps and screens glow a little.
- Decor: frames, a clock with the real time, a whiteboard, a coffee corner (sofa, cushions, low
  table, counter), a bookcase, a coat rack, poufs, patterned rugs, procedural plants.
- **Everything is procedural for now**, including the furniture (shared geometries/materials in
  `scene/materials.ts`, textures drawn on canvases). Kenney GLB furniture remains an option for
  later, with `public/models/CREDITS.md`.
- Palette and quality presets live in `office/src/theme.ts`.
- **Quality switch „Calitate: Rapid / Frumos”** (or `?quality=low|high`, remembered per
  browser). Rapid turns off shadows, the Environment and post-processing (N8AO, bloom, SMAA).
- A cozy isometric render was used only as a style reference; it is not in the repo and must not be.

## 4. Characters and labels (prototype, in progress)

- `scene/Character.tsx`: the chibi character as `OFFICE_3D.md` already describes (sphere head,
  capsule body/limbs, sphere eyes and shoes), matte `MeshStandardMaterial`. Each character has its
  own shirt colour, hairstyle (`short`, `bob`, `bun`, `long`, `curly`, `side`), skin and trouser
  colour (`CHARACTER_COLORS` in `theme.ts`). Breathing and typing animations.
- `scene/CharacterLabel.tsx`: „Nume · pas” over the head, the message bubble (log 3 s, others
  4–6 s), the progress bar, and a sticky "!" (yellow = warning, red = error, jumping).
- **For now only Ioana has a character**, to choose the view before doing all eight:
  `?view=back` (default: back to the camera, screen visible) or `?view=profile` (desk turned 135°,
  monitor angled ~30° to the camera, three-quarter face). **Not decided yet.**
- `OFFICE_3D.md` line 37: the speaker→camera *mapping* approval is Radu's (step Viziune), not
  Cristi's. It opens as a card over the office, at „Biroul tău”. The *shorts* approval has its own
  screen (Aprobări).

## 5. README

`office/docs/images/` has two screenshots (quality Frumos) for the main `README.md`:

- `office-full.png` — the whole office (`?preview=41`).
- `office-desk-working.png` — Ioana at work on the subtitles, with bubble and progress
  (`?preview=50&focus=ioana`).

Regenerate with `npm run shot -- --name <n> --preview <seq> [--focus <id>]`, then copy from
`office/shots/` (git-ignored) to `office/docs/images/`.
