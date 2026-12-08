# ROADMAP

We work strictly in order. Each milestone ends with: green tests, updated README, commit with a clear message.
Start a milestone in Claude Code with `/milestone <number>`.
**First usable version = milestones 0–3.** The rest is added on top, without breaking what works.
**`report.md` grows with every milestone:** it starts minimal at milestone 0 (warnings and automatic decisions), and each later milestone adds what it now knows (setup mode, % confidence, coverage gaps, recommendations).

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
- [ ] `fcpxml.py`: multicam (including angles from several files), the main project, compared with `reference_multicam.fcpxml` and `reference_multiclip.fcpxml`; written by `editor(shorts)`, which has no short projects to add yet. Done without the references: `pipeline/timeline.py` plans the angles (sync offsets snapped to frames, split files joined) and the spines of the main and tight projects, with the checks for frame alignment, spine continuity and coverage, green on the whole matrix and on ep03; open: the XML itself, which waits for `reference_multicam.fcpxml` and `reference_multiclip.fcpxml`. To decide here, with the references: time at the start of the sound before any camera has image stays in `cuts.json` for now, with a `warning` and in `report.md`; whether the project should start at the first image depends on what the FCPXML allows
- [ ] `paths.media_root_map`: to be tested with an FCPXML generated on Ubuntu and imported into Final Cut on the Mac (`docs/FCPXML.md`) — the rewriting and the `file://` URLs done in `paths.py`; open until the writer uses them and the import has been tried
- [ ] `fcpxml-reviewer` green
**Done when:** on a 5 min fragment of my episode (and on at least one different setup, e.g. with microphones), the FCPXML imports without warnings and the cuts follow the speakers.

## Milestone 3 — Shorts (4–6 days)
- [ ] `llm.py`: JSON validated with pydantic, 1 retry, model from config — done and tested with a fake client (structured outputs, server-side fallbacks, no sampling parameters, short Romanian errors, token usage); open until one real call has run with `ANTHROPIC_API_KEY`
- [ ] `clipper`: windows from the transcript → candidates → top N (20–60 s, sentence boundaries), plus marked punchlines
- [ ] shorts approval in the terminal (`studio approve <job>`) with start/end adjustment; `--yes` approves top N
- [ ] `producer`: formats from `[formats] shorts` (9:16, 4:5, 1:1), static crop from `episode.toml`/center, loudness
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
- [ ] the scene, the characters from primitives, labels, demo mode
- [ ] animations from events, queue per character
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
