# SPEC — Podcast Studio

## The problem
I edit podcasts in Romanian in Final Cut Pro. Most of the time goes to syncing cameras, manually switching the camera according to who is speaking, looking for moments for shorts, and subtitling. I want a personal tool (not for sale) that makes the first version automatically, and I only adjust it in FCP.
Inspiration: SOLD CUT (for DaVinci Resolve). Differences: native Final Cut, optimized Romanian, any filming setup, learns from my edits.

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
| `vision` | **Cristi** | Faces, lips, speaker→camera mapping, tracking, confidence | local model (Apple Vision / MediaPipe) |
| `captioner` | **Sorina** | Romanian subtitles (`docs/SUBTITLES.md`) | code + optional LLM |
| `editor` | **Victor** | Cuts, punch-in, markers, jump-cut, vertical projects, FCPXML | code |
| `clipper` | **Elena** | Picks the moments for shorts, marks punchlines | LLM |
| `producer` | **Andrei** | Renders the clips (formats, crop, split screen, subtitles, loudness) | code (FFmpeg) |
| `copywriter` | **Bianca** | Titles/descriptions/hooks for shorts, 10 scored YouTube titles, chapters | LLM + checks in code |
| `analyst` | **Dana** | Evaluation against my edit, rule tuning, statistics, archive (`docs/EVALUATION.md`) | code (+ LLM for summaries) |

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
- A 60 min episode must be processed in a reasonable time on CPU; the heavy steps are cached and can be run separately.
- Each step can be rerun individually; steps already finished are skipped.
- When something can't be done, the pipeline continues with what it can and says clearly what was missing — it doesn't stop and doesn't guess silently.
- LLM cost per episode: small (cents).

## Later (not now)
- Watch folder: I copy the footage into a folder and the job starts on its own (possibly on the Ubuntu ThinkPad as a server).
- Show notes from the transcript: description, quotes, LinkedIn post.
- Subtitles translated into English.
- Per-agent costs and times shown in the office.
- Semantic search with embeddings in the archive.
- Research/trends agent.
