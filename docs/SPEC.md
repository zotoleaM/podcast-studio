# SPEC — Podcast Studio

## The problem
I edit podcasts in Romanian in Final Cut Pro. Most of the time goes to syncing cameras, manually switching the camera according to who is speaking, looking for moments for shorts, and subtitling. I want a tool that makes the first version automatically, and I only adjust it in FCP. It started as a personal tool; the direction is a local app that anyone can install (see "Direction" below).
Inspiration: SOLD CUT (for DaVinci Resolve). Differences: native Final Cut, optimized Romanian, any filming setup, learns from my edits.

## Who it is for
The name stays **Podcast Studio**, and podcasts are the core. Beyond podcasts, the same pipeline (sync, multicam, cuts, shorts, subtitles, texts) serves:
- **concerts, festivals, live sessions and DJ sets** — cut on the beat, clips per song, a recap after the show (`docs/MUSIC_LIVE.md`);
- **artists and their social media teams** — a brand kit per artist (`docs/ARTIST_PRESETS.md`), an export per platform (`docs/PLATFORM_EXPORT.md`), a posting calendar (`docs/CALENDAR.md`);
- **sponsors** — a report of mentions and logo appearances (`docs/SPONSOR_REPORT.md`).

Target users: **creators**, **production studios**, **record labels**.

## Direction: a local app for anyone
The CLI stays the main product and everything keeps working without the app. On top of it, the direction is a **local app** that someone who doesn't know the terminal can install and use: everything runs on their computer, the footage never leaves it (only text goes to the LLM).
Screens, in the order of the work:
1. **Episod nou** ("New episode") — name, type (podcast / music-live), language, artist preset (`docs/ARTIST_PRESETS.md`).
2. **Import** — choose the footage (folder, camera card, link, recording-service export, `docs/IMPORT.md`), see what was detected (cameras, audio, speakers, mode), name the speakers and their cameras; writes `episodes/<ep>.toml`, the same file `studio init` writes.
3. **Procesare** ("Processing") — the steps running, their progress, warnings as they appear (the 3D office is one view of this screen, `docs/OFFICE_3D.md`).
4. **Aprobări** ("Approvals") — the same cards as the office: setup, mapping, shorts (with previews), texts.
5. **Rezultate** ("Results") — the FCPXML to open in Final Cut, the clips, the texts, `report.md`, the folder in Finder.

The app talks only to the local server (`docs/ARCHITECTURE.md`, "Server"); it adds no logic of its own to the pipeline. It is delivered as an **installable package** (its own milestone in `docs/ROADMAP.md`): one download, the tools it needs (FFmpeg with libass) and a first-run check, the models downloaded on first use with progress.

## `studio init` — the import assistant in the terminal
The terminal version of the Import screen, for an episode folder:
```bash
uv run studio init ../samples/ep04 [--ep ep04] [--yes]
```
1. Runs the inventory and setup detection on the folder (the same code as the `setup` step, nothing written in `work/`), and shows what it found: the sources (split files grouped), cameras, audio, the provisional mode.
2. Asks, one question at a time, with the detected value as the default: the title, the language, the speakers (id, name), which camera shows whom and which is the wide, a separate microphone per speaker, the reference audio, the glossary, the subtitle preset (and, when they exist, the artist preset and the mode).
3. Writes `episodes/<ep>.toml` (`<ep>` = the folder name unless `--ep`), validated with the same pydantic model the pipeline reads; only what differs from the automatic detection, with comments, like `config/episode.example.toml`.
4. If the file already exists: shows the difference and asks before overwriting.
5. Prints the next command (`uv run studio run <folder> --job <ep>`). It never starts the job by itself.
- `--yes`: no questions, writes the detected values (names left as `Vorbitor 1`, `Vorbitor 2`), with a note of what is still to be filled in.
- Without a terminal and without `--yes`: stops with a clear message, as the approvals do.

## Input: any setup
An episode folder, e.g. `samples/ep01/`, with any combination of:
- **1, 2, 3+ cameras**, including cameras that split the recording into several files, cameras with different fps, VFR clips from a phone;
- **audio**: only from a camera, from an external recorder, separate files per speaker, or a multichannel WAV;
- **1–4 speakers** (more = supported, with reduced confidence);
- `episodes/<ep>.toml` in the repo, or else `episode.toml` in the episode's folder (both optional): title, speaker names, glossary, subtitle preset and any override (grouping, mappings, offsets).
Detection and limits: `docs/SETUP_DETECTION.md`.

## Output (in `work/<job_id>/out/`)
- `<job_id>.fcpxml` with, in the same event:
  - multicam clip (including virtual angles from the wide, if applicable);
  - **the main project** with automatic cuts, punch-ins, markers („verifică” ("check"), fillers, pauses) and chapters;
  - **the "tight" project** (jump-cut: no long pauses and, optionally, no fillers);
  - **vertical/short projects** for each approved short, in the chosen formats (9:16, 4:5, 1:1), with a crop that follows the face, split screen on overlaps, and editable subtitles.
- `shorts/short_XX_<format>.mp4` — rendered clips with burned-in subtitles and normalized volume.
- `shorts/short_XX.json` — start/end, reason, hooks, title, description, hashtags.
- `captions.srt` — subtitles for the whole episode.
- `youtube.md` — 10 scored titles, description, chapters with timestamps.
- `thumbnails/` — candidate frames.
- `report.md` — the setup mode used, the limits encountered, % of the episode with high confidence, what would improve the result.

## The agents (roles + characters in the office)
| Agent (id) | Character | What it does | Type |
|---|---|---|---|
| `manager` | **Matei** | Starts the job, coordinates approvals, writes `report.md` | code |
| `reception` | **Ana** | Inventory, setup detection, CFR copies, sync | code (FFmpeg + scipy) |
| `transcriber` | **Ioana** | Transcription with word-level timestamps | local model (Whisper) |
| `diarizer` | **Radu** | Who is speaking: from microphones or diarization | code / local model (pyannote) |
| `vision` | **Radu** | Faces, lips, speaker→camera mapping, tracking, confidence | local model (Apple Vision / MediaPipe) |
| `captioner` | **Ioana** | Romanian subtitles (`docs/SUBTITLES.md`) | code + optional LLM |
| `editor` | **Victor** | Cuts, punch-in, markers, jump-cut, vertical projects, FCPXML | code |
| `clipper` | **Elena** | Picks the moments for shorts, marks punchlines | LLM |
| `producer` | **Andrei** | Renders the clips (formats, crop, split screen, subtitles, loudness) | code (FFmpeg) |
| `copywriter` | **Elena** | Titles/descriptions/hooks for shorts, 10 scored YouTube titles, chapters | LLM + checks in code |
| `analyst` | **Dana** | Evaluation against my edit, rule tuning, statistics, archive (`docs/EVALUATION.md`) | code (+ LLM for summaries) |

The pipeline has **11 agents**, and their ids in the events don't change (`docs/EVENTS.md`). The office shows them as **8 characters**: Ioana does `transcriber` then `captioner`, Radu `diarizer` then `vision`, Elena `clipper` then `copywriter`; the label over the head names the step (`docs/OFFICE_3D.md`).

## The flow of a job
```
reception → transcriber → diarizer → vision → captioner → editor(main)
  → clipper → producer(preview) → [shorts approval] → producer ∥ copywriter → editor(shorts) → manager(report)
```
- `vision` is skipped if it is not installed or `capabilities.vision = false`; the rest continues.
- `producer(preview)` renders low-resolution previews of the proposed clips in `work/<job_id>/shorts/previews/`, for the approval card.
- `captioner` writes only `captions.json` and the `.srt`; the `.ass` files are generated after approval (`docs/SUBTITLES.md`).
- `editor(main)` produces the cuts and the markers. Punch-ins, chapters and the final FCPXML are done in `editor(shorts)`, when the punchlines from `clipper` and the chapters from `copywriter` exist. `editor(shorts)` also runs when there are no approved shorts; the FCPXML then has no short projects.
- Approvals (ambiguous setup, uncertain mapping, choice of shorts) are done in the office or in the terminal; with `--yes` the highest-confidence options are chosen automatically (see SETUP_DETECTION §5).
- `analyst` runs separately: `studio evaluate`, `studio tune`, `studio analytics`, `studio search`.

## Non-functional requirements
- Everything local (on the Ubuntu ThinkPad or on the Mac), no cloud, except for the LLM calls (which receive only text).
- A 60 min episode must be processed in a reasonable time on CPU; the heavy steps are cached and can be run separately. The efficiency rules and targets: `docs/PERFORMANCE.md`.
- Each step can be rerun individually; steps already finished are skipped.
- When something can't be done, the pipeline continues with what it can and says clearly what was missing — it doesn't stop and doesn't guess silently.
- LLM cost per episode: small (cents).

## Later (not now)
The planned extensions after the core have their own documents and milestones (`docs/ROADMAP.md`, "Order of work"): music and live (`MUSIC_LIVE.md`, which also has the watch folder), artist presets, platform export, translated subtitles (`SUBTITLES.md`), hook options in the approval card, the posting calendar, the sponsor report, import (`IMPORT.md`). Ideas not planned at all: `docs/FUTURE_IDEAS.md`. Smaller ideas still without a milestone:
- Show notes from the transcript: description, quotes, LinkedIn post.
- Per-agent costs and times shown in the office.
- Semantic search with embeddings in the archive.
- Research/trends agent.
