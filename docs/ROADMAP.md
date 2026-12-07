# ROADMAP

We work strictly in order. Each milestone ends with: green tests, updated README, commit with a clear message.
Start a milestone in Claude Code with `/milestone <number>`.
**First usable version = milestones 0–3.** The rest is added on top, without breaking what works.
**`report.md` grows with every milestone:** it starts minimal at milestone 0 (warnings and automatic decisions), and each later milestone adds what it now knows (setup mode, % confidence, coverage gaps, recommendations).
**Efficiency rules** for every step: `docs/PERFORMANCE.md`. **Ideas not planned at all**: `docs/FUTURE_IDEAS.md`.

## Order of work
Milestone numbers stay stable (branches and `/milestone <n>` use them); the order of work is this list. The podcast core up to shorts (0–3) comes first and is unchanged; milestones 11–24 are the extensions, placed after their dependencies.

| # | Milestone | Needs |
|---|---|---|
| 0–3 | Skeleton, setup + sync, who speaks + main FCPXML, shorts | — |
| 11 | Hook options in the approval card | 3 |
| 4 | Editing extras | 2 |
| 5 | Subtitles + presets | 2 (3 for the burn-in) |
| 12 | `studio init` | 1 |
| 13 | Translated subtitles | 5, `llm.py` |
| 14 | Platform export v1 | 3, 5 |
| 15 | Artist presets v1 | 5 (14 for the safe zones) |
| 16 | Sponsor report: mentions | 3 |
| 6 | Vision | 2 |
| 17 | Sponsor report: logo in frame | 6, 16 |
| 7 | Server + approvals + replay | 3 |
| 8 | The 3D office | 7 (the demo mode needs nothing) |
| 18 | Local app: the five screens | 7, 12 |
| 19 | Import from cards, links, services | 18 (12 in the terminal) |
| 20 | Posting calendar | 3 (copywriter), 14 |
| 9 | Analysis | 4 |
| 10 | Portfolio | 9 |
| 21 | Installable package | 18 |
| 22 | Footage from the team's phones | 1 (sync), 7 (upload page) |
| 23 | Music and live mode | 2, 3 (6 for the best angle) |
| 24 | Fast recap after a show | 23 |

- 22 needs only sync and the server, so it can move earlier if a live show needs it before music mode.
- 20 gets learned hours only after 9; before that it uses default hours.
- The office (`office/`) was started in parallel on the `app-ui` branch and merged into `main` on 2026-12-07; its decisions (11 agents → 8 characters, desks in the order of the flow, the diorama style) are in `docs/OFFICE_3D.md`.

## Milestone 0 — Skeleton (½–1 day)
- [x] `backend/` with `uv`, the `studio` package, CLI `studio --help`
- [x] `models.py`, `events.py` (JSONL sink), `config.py`, `timeutil.py`, the `Step` class, orchestrator with dummy steps and `enabled()`
- [x] `approvals.py` with the terminal and `--yes` modes
- [x] minimal `report.md`: warnings and automatic decisions
- [x] test: events comply with `docs/event.schema.json`
**Done when:** `uv run studio run <folder> --job test`, with any folder (even an empty one), runs the dummy steps and writes `work/test/events.jsonl`.

## Milestone 1 — Setup detection + sync (3–5 days)
Specification: `docs/SETUP_DETECTION.md`.
- [x] `fixture-maker`: `tests/fixtures/make_fixtures.py` generates the setup matrix (§8)
- [x] inventory with ffprobe: VFR, timecode, channels, device; grouping of split files
- [x] classification `audio_mode` × `video_mode`, `capabilities`, warnings; questions when ambiguous; `video_mode` from `episode.toml` or a question (automatic only from milestone 6)
- [x] reference audio (mixdown from microphones / recorder / camera)
- [x] CFR copies for VFR
- [x] sync: timecode → audio (per clip) → manual offset; drift measurement; results only in `sync.json`
- [ ] `/setup-check` shows the result on a real episode
- [x] on an error, the job writes a partial `report.md`: what worked, where it stopped, the error
**Done when:** the whole matrix passes (offset < 1 frame, correct grouping, correct warnings), and on my real episode `setup.json` correctly describes what I filmed.

## Milestone 2 — Who is speaking + cuts + main FCPXML (1–2 wks) — the hard part
From this milestone, everything related to Final Cut moves to the Mac.
- [x] `mics.py`: detection from separate tracks, with bleed filtering (tests on fixtures with −20 dB bleed)
- [x] transcription with WhisperX 3.8.6 (CPU int8, word times from `gigant/romanian-wav2vec2`), cached by the content of `audio.wav`; a `slow` test on a fragment of ep03
- [ ] diarization with pyannote (`speaker-diarization-community-1`) through WhisperX: the adapter and its cache exist, still to be run on a real episode once `HF_TOKEN` is in `.env`
- [ ] `diarize.py` chooses the strategy according to `audio_mode` (including `HYBRID`) and writes the refined modes in `setup_refined.json` (`docs/SETUP_DETECTION.md` §7) — done and tested with a mock; open until the WhisperX adapter exists
- [x] `edit_rules.plan_cuts` with coverage and confidence, all the cases from `docs/EDIT_RULES.md` §1 — pure functions, called by the `editor(main)` step, which writes `cuts.json`
- [ ] `fcpxml.py`: multicam (including angles from several files), the main project, compared with `reference_multicam.fcpxml` and `reference_multiclip.fcpxml`; written by `editor(shorts)`, which has no short projects to add yet. To decide here, with the references: time at the start of the sound before any camera has image stays in `cuts.json` for now, with a `warning` and in `report.md`; whether the project should start at the first image depends on what the FCPXML allows
- [ ] `paths.media_root_map`: to be tested with an FCPXML generated on Ubuntu and imported into Final Cut on the Mac (`docs/FCPXML.md`)
- [ ] `fcpxml-reviewer` green
**Done when:** on a 5 min fragment of my episode (and on at least one different setup, e.g. with microphones), the FCPXML imports without warnings and the cuts follow the speakers.

## Milestone 3 — Shorts (4–6 days)
- [ ] `llm.py`: JSON validated with pydantic, 1 retry, model from config — done and tested with a fake client (structured outputs, server-side fallbacks, no sampling parameters, short Romanian errors, token usage); open until one real call has run with `ANTHROPIC_API_KEY`
- [ ] `clipper`: windows from the transcript → candidates → top N (20–60 s, sentence boundaries), plus marked punchlines
- [ ] shorts approval in the terminal (`studio approve <job>`) with start/end adjustment; `--yes` approves top N
- [ ] `producer` (`docs/PRODUCER.md`): formats from `[formats] shorts` (9:16, 4:5, 1:1), static crop from `episode.toml`/center, loudness
- [ ] short projects in FCPXML (`reference_vertical.fcpxml`)
- [ ] `copywriter`: title, description, hooks, hashtags per short; `youtube.md` with 10 titles + score (LLM rubric + checks in code: length ≤ 60 characters, no false clickbait)
**Done when:** an episode produces 3–8 postable clips after small adjustments, each with a project in FCP.

## Milestone 4 — Editing extras (3–4 days)
- [ ] the "tight" project (jump-cut) — `docs/EDIT_RULES.md` §4 — `plan_tight` done, `editor(main)` writes `tight.json`; open until the FCPXML project exists
- [ ] „verifică” ("check") / „filler” / „pauză” ("pause") markers and chapters — markers done in `markers.json` (`plan_markers`); open: chapters (`copywriter`) and the markers in the FCPXML (§5; `copywriter` aligns the chapters and writes `chapters.json` and `youtube.md`; `editor(shorts)` reads them into the FCPXML)
- [ ] thumbnails: 6 candidate frames (audio energy + faces, if available)
**Done when:** after import I see the tight project, the markers and the correct chapters.

## Milestone 5 — Subtitles + presets (4–6 days)
Specification: `docs/SUBTITLES.md`.
- [ ] `captioner` (diacritics, glossary, cards, optional LLM proofreading): writes only `captions.json` and `.srt` — done and tested on hand-written transcripts, for every speaker strategy; in the flow since `transcribe` is real, with `--subtitle-preset`; open until `llm.py` gives the proofreader and it has run on a real episode
- [ ] presets, ASS with animations generated after approval, burned in by `producer` — presets, colors and `build_ass` with all the animations done, and FFmpeg burns the file in a test; Inter and Montserrat in `assets/fonts/` and `studio subtitle-preview` done; open until `producer` (milestone 3) writes and burns it per short
- [ ] Motion titles in the short projects (`reference_title.fcpxml`), `<caption>` fallback
**Done when:** the shorts have animated subtitles, and in FCP the same subtitles are editable.

## Milestone 6 — Vision (1–2 wks)
Specification: `docs/VISION.md`. Extras `vision` / `vision-mac`.
- [ ] faces + tracker (Apple Vision, MediaPipe fallback), `faces.json`
- [ ] short face sampling in `setup`: automatic `video_mode` (`docs/SETUP_DETECTION.md` §2)
- [ ] lip activity, automatic speaker → camera mapping, diarization confirmation + `confidence.json`
- [ ] approval for uncertain mapping
- [ ] when vision is really missing: a `warning` that reaches `report.md`, not just a `log`
- [ ] virtual angles (`WIDE_ONLY`/`PARTIAL`)
- [ ] crop that follows the face, split screen, punch-in (in `editor(shorts)`, result in `punchins.json`) — in FFmpeg and FCPXML (`reference_transform.fcpxml`)
**Done when:** an episode filmed with only a wide produces shot changes through crop, and the shorts follow the face without shaking.

## Milestone 7 — Server + approvals + replay (2–3 days)
- [ ] `store.py`, FastAPI (the endpoints from `docs/ARCHITECTURE.md`), WebSocket with snapshot
- [ ] approvals also work through the API (the cards in the office)
- [ ] `studio replay <job> --speed N`
**Done when:** I can approve shorts from a WebSocket/HTTP client while the job waits.

## Milestone 8 — The 3D office (1–2 wks)
Specification: `docs/OFFICE_3D.md`.
- [ ] the scene, the characters from primitives, labels, demo mode — the diorama scene, the 8 desks along the flow, the live screens, the labels, the quality switch and the demo replay done (`office/`, demo mode only); open: only Ioana has a character yet (back or profile view to decide), then the other seven
- [ ] animations from events, queue per character — the queue per character, breathing and typing done; open: the walks along the road, handoffs, approvals at „Biroul tău”, `job_done`
- [ ] „Biroul tău” ("Your Desk"): the setup, mapping and shorts approval cards
- [ ] `producer` preview mode: `shorts/previews/` before approval
- [ ] report panel (warnings, confidence)
**Done when:** a real job can be seen end to end in the office, and approvals are done from there.

## Milestone 9 — Analysis (1 wk)
Specification: `docs/EVALUATION.md`.
- [ ] `studio evaluate` + metrics
- [ ] `studio tune` (after ≥ 3 evaluated episodes)
- [ ] `studio analytics import/report` + examples in the clipper's prompt
- [ ] FTS5 archive + `studio search`
**Done when:** I see the agreement score with my edit on each episode and can search across all episodes.

## Milestone 10 — Portfolio (2–3 days)
- [ ] README in English: demo GIF/video, architecture diagram, the matrix of supported setups and the limits, technical decisions (deterministic code vs. LLM), evaluation results
- [ ] benchmark against a commercial clip tool (`docs/EVALUATION.md` §5)
- [ ] GitHub Actions: pytest (without `slow`) + ruff + frontend build
- [ ] 60 s demo video

## Milestone 11 — Hook options in the approval card (1 day)
- [ ] `clipper` proposes 2–3 hooks and 2 start points per clip (both on sentence boundaries)
- [ ] the shorts card (terminal and office) lets me choose the hook and the start; the choice goes to `approvals.json` and the copywriter
- [ ] no automatic testing of the variants (A/B testing: `docs/FUTURE_IDEAS.md`)
**Done when:** on a real episode I choose a hook and a start per clip, and the rendered clip and its texts use them.

## Milestone 12 — `studio init` (1–2 days)
Specification: `docs/SPEC.md` ("`studio init`").
- [ ] `studio init <folder>`: inventory + detection without writing `work/`, questions with the detected defaults, `episodes/<ep>.toml` validated and commented
- [ ] an existing file: the difference and a question before overwriting; `--yes`; no terminal → a clear stop
- [ ] tests on the fixture matrix: the written file is read back by the pipeline into the same setup
**Done when:** on a new episode folder, `studio init` then `studio run` needs no other question.

## Milestone 13 — Translated subtitles (1–2 days)
Specification: `docs/SUBTITLES.md` ("Translated subtitles").
- [ ] translation per card through `llm.py`, same cards and times, glossary terms kept
- [ ] `captions.<lang>.json`, `out/captions.<lang>.srt`; the language of the burned-in subtitles in the preset/export
**Done when:** an episode has a correct English `.srt` with the same cards as the Romanian one.

## Milestone 14 — Platform export v1 (3–4 days)
Specification: `docs/PLATFORM_EXPORT.md`.
- [ ] profiles for TikTok, Instagram Reels, YouTube Shorts from the official documentation, with `verified_on`
- [ ] layout in the safe zone (subtitles, logo, crop), the check before export
- [ ] package per platform: video, cover with the hook, description with hashtags
- [ ] FCPXML: the safe-zone guide layer, disabled, after a reference file
**Done when:** an approved short comes out ready to upload for each of the three platforms, with nothing under their UI.

## Milestone 15 — Artist presets v1 (2–3 days)
Specification: `docs/ARTIST_PRESETS.md`.
- [ ] the preset file + model; chosen at Import / in the episode file
- [ ] colors + font in the subtitles, the logo, the tone and fixed hashtags in the copywriter
- [ ] the semi-automatic palette from the logo (confirmed by me)
**Done when:** two artists' clips from the same footage look and read differently, with no manual work.

## Milestone 16 — Sponsor report: mentions (1–2 days)
Specification: `docs/SPONSOR_REPORT.md` (part 1).
- [ ] sponsors and keywords per episode/artist; fuzzy mentions in the transcript; mapped to the edit and the clips
- [ ] `out/sponsors/<sponsor>.md` + `.json`; markers in the FCPXML; optional sponsor clips as candidates
**Done when:** the report matches the mentions I count by hand on an episode.

## Milestone 17 — Sponsor report: logo in frame (2–3 days)
Specification: `docs/SPONSOR_REPORT.md` (part 2). Needs milestone 6.
- [ ] logo detection from the user's image (OpenCV), intervals per camera, mapped to the edit
- [ ] the duration on screen and the thumbnails in the report
**Done when:** on footage with a visible banner, the time on screen is within a few seconds of my count.

## Milestone 18 — Local app: the five screens (1–2 wks)
Specification: `docs/SPEC.md` ("Direction: a local app for anyone"). Starts from the prototype in `office/`.
- [ ] Episod nou → Import → Procesare → Aprobări → Rezultate, over the local server
- [ ] Import writes `episodes/<ep>.toml` with the same code as `studio init`
- [ ] the office as a view of the Processing screen
**Done when:** someone who doesn't use the terminal goes from a folder to the FCPXML and the clips only in the app.

## Milestone 19 — Import from cards, links, services (3–5 days)
Specification: `docs/IMPORT.md`.
- [ ] camera cards: recognition, grouping, copy of what is needed with a check
- [ ] cloud links (Google Drive, Dropbox, WeTransfer) for files shared with me
- [ ] exports of Riverside, Zoom, StreamYard mapped to the microphones mode
- [ ] the guided step for one's own videos from YouTube Studio (no downloading from platforms)
**Done when:** each source ends in a ready episode folder and a proposed `episodes/<ep>.toml`.

## Milestone 20 — Posting calendar (2–3 days)
Specification: `docs/CALENDAR.md`.
- [ ] the deterministic planner (teaser, strongest at launch, no consecutive topics, rhythm)
- [ ] descriptions per platform (LLM), the calendar screen, `.ics`, CSV for Meta Business Suite / Buffer / Later
- [ ] never posts
**Done when:** the clips of a job become a plan I can import into my calendar and a scheduler without editing it.

## Milestone 21 — Installable package (1 wk)
- [ ] one download for the Mac (then Linux): the app, the backend, FFmpeg with libass
- [ ] first-run check (tools, disk space, the LLM key), models downloaded on first use with progress
- [ ] to decide here: the shell (a native wrapper vs. the browser on localhost), bundling FFmpeg (license of the build), signing/notarization on macOS
**Done when:** a fresh Mac without developer tools installs it and processes an episode.

## Milestone 22 — Footage from the team's phones (3–4 days)
Specification: `docs/MUSIC_LIVE.md` §3.
- [ ] upload by QR on the local network, with a code per session
- [ ] sync of many short clips with gaps (search window from the creation time, confidence per clip)
- [ ] quality score per frame; best angle per moment
**Done when:** 20+ phone clips from a show are synced and used where they are the best angle, and the rest are reported.

## Milestone 23 — Music and live mode (2–3 wks)
Specification: `docs/MUSIC_LIVE.md` §1.
- [ ] moment classification (tagger chosen and approved as a new extra), songs, setlist
- [ ] tempo, beats, structure per song; audience reaction
- [ ] cut plan on the beat; clips per song; recap of 1–2 min; markers per song and reaction
**Done when:** a concert produces a project cut on the beat, a recap and a vertical clip per song, postable after small adjustments.

## Milestone 24 — Fast recap after a show (1 wk)
Specification: `docs/MUSIC_LIVE.md` §2.
- [ ] watch folder, incremental analysis, previews during the show
- [ ] final render only for approved clips
**Done when:** the first approved clips are out a few minutes after the last file arrives.
