# Podcast Studio — context for Claude Code

## What we're building
An agent-based "editing studio" for my podcasts (in Romanian), edited in Final Cut Pro on the Mac. Inspired by SOLD CUT (which is for DaVinci Resolve), but for Final Cut, optimized for Romanian and for **any filming setup**.

The pipeline takes what I filmed (1–3+ cameras, audio from a camera or separate per speaker) and produces:
1. an **FCPXML** with multicam, the main project cut automatically according to who is speaking, a "tight" version (jump-cut), markers and chapters;
2. **shorts** (9:16, 4:5, 1:1) picked by an LLM and approved by me, with a crop that follows the face, split screen, punch-in and animated subtitles — rendered as MP4 and as editable projects in FCP;
3. **texts**: titles/descriptions/hooks for shorts, 10 scored YouTube titles, chapters;
4. a **report** with the setup mode used and the limits encountered.

On top of the pipeline: an **isometric 3D office** (React Three Fiber) in which each agent is a character; agents come to "my desk" when they need a decision. Separately: **evaluation** against my final edits, tuning the rules to my style, statistics from posted shorts, archive search.

## Documents
- `docs/SPEC.md` — what it does, the agents, the flow
- `docs/SETUP_DETECTION.md` — any setup + the limits (read it before any step that depends on cameras/audio)
- `docs/ARCHITECTURE.md`, `docs/EVENTS.md` (+ `event.schema.json`)
- `docs/EDIT_RULES.md`, `docs/FCPXML.md`, `docs/VISION.md`, `docs/SUBTITLES.md`, `docs/PRODUCER.md`
- `docs/OFFICE_3D.md`, `docs/EVALUATION.md`, `docs/PERFORMANCE.md` (efficiency rules for every step)
- Planned extensions: `docs/MUSIC_LIVE.md`, `docs/ARTIST_PRESETS.md`, `docs/PLATFORM_EXPORT.md`, `docs/CALENDAR.md`, `docs/SPONSOR_REPORT.md`, `docs/IMPORT.md`
- Not planned yet: `docs/FUTURE_IDEAS.md`
- Work order: `docs/ROADMAP.md` ("Order of work")

## Principles (mandatory)
- **Don't assume the setup.** Everything adapts to `setup.json` and `capabilities`. When something can't be done: continue with what can be done, emit a `warning`, write it in `report.md`. Don't guess silently and don't stop unnecessarily.
- **A missing required tool stops the job.** This is not a setup limit: if ffprobe or FFmpeg is missing or won't start, every file would look unreadable, so the job stops with the tool's real error and a partial report instead of finishing on an empty result. A single file they can't read is a limit: continue, with a `warning`.
- **Ambiguity → question**, through `approvals.py` (terminal / office / `--yes`), not assumption.
- **Deterministic code where possible, LLM only where judgment is needed:** choosing shorts, texts, chapters, optional subtitle proofreading (without changing the times). Sync, speaker detection, vision, cuts and FCPXML = normal, tested code. The LLM doesn't make frame-by-frame cutting decisions.
- **The pipeline works without the office** and without the heavy extras (`ml`, `vision`). The CLI is the main product.
- **Each step is a separate module** with input/output on disk in `work/<job_id>/`; any step can be rerun on its own.
- **Each step emits events** through `events.emit(...)`; no module in `pipeline/` knows about WebSocket.
- **Times in FCPXML = rational numbers aligned to the frame** (`fractions.Fraction`, never float for final times).
- Small milestones. After each milestone: green tests, updated `README.md`, commit.

## My environment
- I work on the ThinkPad with Ubuntu to start with (possibly a processing server later) and move to the MacBook Pro with macOS (Final Cut Pro installed) from milestone 2, for everything related to Final Cut. The code must work on both systems; only the Apple Vision backend is Mac-specific, with a MediaPipe fallback.
- No CUDA: models run on CPU (int8) or with Apple backends (MLX / Apple Vision).
- My usual setup: 4K MP4, 2 cameras (wide + guest) or 3, audio from one camera. But the tool must also work with separate microphones, an external recorder, a single camera, split files, clips from a phone (VFR).

Installation on Ubuntu:
```bash
sudo apt update && sudo apt install -y ffmpeg
curl -LsSf https://astral.sh/uv/install.sh | sh
source "$HOME/.local/bin/env"
uv python install 3.11
```

Installation on Mac (`ffmpeg-full` because it has the `ass`, `subtitles` and `drawtext` filters; `brew link` makes it the `ffmpeg` in the PATH):
```bash
brew uninstall ffmpeg                      # only if it is installed
brew install uv ffmpeg-full
brew link --force --overwrite ffmpeg-full
uv python install 3.11
```

## Stack
- **Backend:** Python 3.11, `uv`. FFmpeg from the system, with libass (installation: see "My environment"). numpy, scipy, lxml, pydantic v2, typer, FastAPI + uvicorn, SQLite (standard sqlite3, FTS5), anthropic SDK.
  Optional extras: `ml` = whisperx (pyannote underneath); `vision` = mediapipe + opencv-python-headless; `vision-mac` = pyobjc-framework-Vision.
- **Frontend (`office/`):** Vite + React + TypeScript, `@react-three/fiber`, `@react-three/drei`, `zustand`.
- **Tests:** pytest (`-m slow` for tests with real models, `-m media` for tests that generate or decode media), vitest where it makes sense.

## Common commands
```bash
cd backend && uv sync                          # basic install
uv sync --extra ml --extra vision              # Ubuntu: + transcription/diarization + MediaPipe
uv sync --extra ml --extra vision-mac          # Mac: + transcription/diarization + Apple Vision
uv run pytest -q                               # all tests without real models (the setup matrix); needs ffmpeg-full
uv run pytest -q -m "not slow and not media"   # the fast ones, a few seconds: what the hook runs after edits
uv run pytest -q -m slow                       # tests with models, on samples/
uv run studio run ../samples/ep01 --job ep01   # the whole pipeline
uv run studio step setup --job ep01 --source ../samples/ep01   # a single step
uv run studio approve ep01                     # approvals in the terminal
uv run studio evaluate ep01 --final ~/Desktop/ep01_final.fcpxml
uv run studio search "termen"
uv run uvicorn studio.server:app --reload      # server
cd office && npm run dev                       # the 3D office
```

## Conventions
- Documentation, code and identifiers are in English; messages in events, in the report and in the office UI stay in Romanian (short). Reply to me in chat in Romanian.
- Type hints everywhere, pydantic models for any JSON on disk.
- Config in `config/studio.toml` (see `studio.example.toml`); per episode in `episodes/<ep>.toml` (it wins as a whole over an optional `samples/<ep>/episode.toml`, since `samples/` stays untouched) — everything optional, auto-detected; secrets only in `.env`.
- Don't add new heavy dependencies without asking. Check the real API of the installed library (whisperx, pyannote, mediapipe change their API often) before writing code from memory.
- Don't delete or modify anything in `samples/` (my original footage).

## What not to do
- Don't generate FCPXML "from memory": compare with the reference files exported by me (`docs/FCPXML.md`). If the reference for what you need is missing, stop and ask me for it.
- Don't use the names of the characters from the TV series The Office; the agents have the names from `docs/SPEC.md`.
- Don't apply the learned parameters (`learned_rules.toml`) on your own; you propose them, I approve them.
- Don't hide limits: any fallback appears as a `warning` and in `report.md`.
