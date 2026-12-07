# Podcast Studio

[![CI](https://github.com/zotoleaM/podcast-studio/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zotoleaM/podcast-studio/actions/workflows/ci.yml)

Podcast Studio turns the raw footage of a podcast into a first edit for Final Cut Pro: it syncs the cameras and the sound, works out who is speaking, cuts between the cameras, and writes subtitles, short vertical clips and texts. It adapts to however the episode was filmed (one camera or several, the sound from a camera or a microphone per speaker), it is tuned for Romanian, and it says plainly what it could not do. Each step of the work is an agent, and a 3D isometric office shows them at their desks while a job runs.

![The 3D office replaying a demo job: the agents' steps, messages and progress, the approval at „Biroul tău”, the delivered count going up](docs/images/office-replay.gif)

## Status

A work in progress. The core pipeline runs on real episodes up to the cuts and the subtitles; the Final Cut export and the shorts don't exist yet.

**Works now**
- **Setup detection and sync on real footage**: every file is probed, split recordings are grouped, phone clips with a variable frame rate get constant-rate copies, the cameras are synced by timecode or by sound (with drift measured), and the best-sounding camera is chosen as the reference audio. Tested on three real episodes (2–3 cameras, 4K, split files) and on a synthetic matrix of setups.
- **Who is speaking**, from separate microphones, filtering the voice that leaks from one microphone into another.
- **Transcription** with WhisperX (`large-v3`, int8 on CPU, word times from a Romanian alignment model), cached by the content of the audio.
- **The cuts**: a camera per moment from who is speaking, plus a tight (jump-cut) version and review markers.
- **Subtitles**: Romanian diacritics, a glossary per episode, fillers removed, cards split by presets, animated ASS subtitles (pop, fade, karaoke, word by word) and a preview command that burns a preset into a few seconds of the episode.
- **The 3D office in demo mode**: the scene, the eight desks along the flow, live screens, labels and a replay of a demo job (one character modelled so far).

**In progress**
- The FCPXML export for Final Cut Pro (multicam, the main and the tight projects), which waits for reference files exported from Final Cut.
- Speaker diarization of a shared sound with pyannote (the adapter exists; not yet run on a real episode).
- Shorts: the clipper's rules exist without the LLM, `llm.py` is tested with a fake client, the renderer is specified in [PRODUCER](docs/PRODUCER.md).

**Planned**: vision (faces, a crop that follows the speaker), the server and the approvals in the app, then extensions to concerts and live music, artist presets, an export per platform and a posting calendar. The order of work is in [ROADMAP](docs/ROADMAP.md); ideas not planned yet are in [FUTURE_IDEAS](docs/FUTURE_IDEAS.md).

## Architecture

```
episode folder ──▶ setup ─▶ ingest ─▶ transcribe ─▶ diarize ─▶ vision ─▶ captions ─▶ editor
                  (detect)  (sync)    (WhisperX)    (who      (faces)   (subtitles)  (cuts)
                                                    speaks)
          ─▶ clipper ─▶ producer (previews) ─▶ [approval] ─▶ producer ∥ copywriter ─▶ editor (FCPXML) ─▶ report
```

- **Steps.** Each step is a separate module that reads and writes files in `work/<job>/` (JSON validated with pydantic), so any step can be run again on its own.
- **Orchestrator.** It runs the steps in order and skips the ones whose outputs are up to date. It turns off the steps the setup can't support, and a failure still produces a partial `report.md`.
- **Events.** Every step reports through `events.emit(...)` (JSON Schema in [`docs/event.schema.json`](docs/event.schema.json)). The CLI prints them, `events.jsonl` keeps them, and the office replays them. No pipeline module knows about the UI.
- **The app.** `office/` (React Three Fiber) shows the job as an office: 11 agents as 8 characters, approvals at „Biroul tău” ("Your Desk"). It works without the backend, from demo events. For now the CLI is the main way to run it; the office is becoming the app (import, approvals, results).

Main decisions:
- **Deterministic code where possible, an LLM only for judgement.** Sync, speaker detection, cuts and the FCPXML are tested code. An LLM picks the moments for shorts and writes texts, and it refers to sentences by number, never to times.
- **Rational times.** Every time that reaches Final Cut is a `fractions.Fraction` aligned to a frame, never a float.
- **Any filming setup.** Nothing assumes a camera count or a sound source. When something can't be done, the job continues with what it can, and the limit goes into `report.md` as a warning.
- **Everything local.** Models run on the CPU (int8) or Apple backends, without CUDA. The footage never leaves the computer; only text goes to the LLM.

## Stack

- **Backend:** Python 3.11 with `uv`, FFmpeg (with libass), numpy, scipy, pydantic v2, typer, lxml, the Anthropic SDK. Optional extras: `ml` (WhisperX, pyannote), `vision` (MediaPipe, OpenCV), `vision-mac` (Apple Vision).
- **Office:** Vite, React 19, TypeScript, `@react-three/fiber`, `@react-three/drei`, `zustand`, vitest.
- **Tests:** about 1,500 pytest tests: logic tests, plus media tests on a synthetic matrix of setups generated with FFmpeg and a few tests with the real models (marked `slow`). The office has 39 vitest tests, including a check of the demo events against the schema.
- **CI** (GitHub Actions, [`ci.yml`](.github/workflows/ci.yml)):
  - on every push: `ruff check`, `ruff format --check` and the fast tests;
  - on `main` (or by hand): the media tests, with FFmpeg.
  - The office tests and build run locally for now.

## Running it

**macOS** (`ffmpeg-full` has the `ass`, `subtitles` and `drawtext` filters):
```bash
brew install uv ffmpeg-full
brew link --force --overwrite ffmpeg-full     # if Homebrew's plain ffmpeg was installed, uninstall it first
uv python install 3.11
cp .env.example .env                          # ANTHROPIC_API_KEY, HF_TOKEN (both optional)
cp config/studio.example.toml config/studio.toml
cd backend && uv sync --extra ml --extra vision-mac
```

**Ubuntu**:
```bash
sudo apt update && sudo apt install -y ffmpeg
curl -LsSf https://astral.sh/uv/install.sh | sh && source "$HOME/.local/bin/env"
uv python install 3.11
cp .env.example .env
cp config/studio.example.toml config/studio.toml
cd backend && uv sync --extra ml --extra vision
```

`uv sync` without extras is enough for everything except transcription, diarization and vision.

**The CLI** (from `backend/`):
```bash
uv run studio run <episode-folder> --job ep01          # the whole pipeline; --yes answers the questions
uv run studio step setup --job ep01 --source <episode-folder>   # one step
uv run studio step captions --job ep01 --subtitle-preset bold-pop
uv run studio subtitle-preview --job ep01 --preset karaoke --start 60 --format 9:16
uv run pytest -q -m "not slow and not media"           # fast tests, a few seconds
uv run pytest -q -m "not slow"                         # + media tests (generates the synthetic matrix first)
```
Everything about an episode is optional and detected. `episodes/<ep>.toml` can name the speakers, give a glossary or correct the detection (see [`config/episode.example.toml`](config/episode.example.toml)). A job writes its files to `work/<job>/` and its report to `work/<job>/out/report.md`.

**The office in demo mode** (Node 20.19+ or 22.12+):
```bash
cd office
npm install
npm run dev            # http://localhost:5173
npm test               # vitest
```
`?quality=low` turns off the shadows and post-processing on slower machines. More options are in [`office/README.md`](office/README.md).

![Ioana at work on the subtitles, with her message bubble and progress bar](docs/images/office-desk-working.png)

## Documentation

- **What and how:** [SPEC](docs/SPEC.md) · [ARCHITECTURE](docs/ARCHITECTURE.md) · [ROADMAP](docs/ROADMAP.md)
- **The pipeline:** [SETUP_DETECTION](docs/SETUP_DETECTION.md) · [EVENTS](docs/EVENTS.md) · [EDIT_RULES](docs/EDIT_RULES.md) · [FCPXML](docs/FCPXML.md) · [VISION](docs/VISION.md) · [SUBTITLES](docs/SUBTITLES.md) · [PRODUCER](docs/PRODUCER.md) · [PERFORMANCE](docs/PERFORMANCE.md)
- **The office and evaluation:** [OFFICE_3D](docs/OFFICE_3D.md) · [EVALUATION](docs/EVALUATION.md)
- **Planned extensions:** [MUSIC_LIVE](docs/MUSIC_LIVE.md) · [ARTIST_PRESETS](docs/ARTIST_PRESETS.md) · [PLATFORM_EXPORT](docs/PLATFORM_EXPORT.md) · [CALENDAR](docs/CALENDAR.md) · [SPONSOR_REPORT](docs/SPONSOR_REPORT.md) · [IMPORT](docs/IMPORT.md)
- **Not planned yet:** [FUTURE_IDEAS](docs/FUTURE_IDEAS.md)

---

Built by [Mihai-Alexandru Zotolea](https://www.linkedin.com/in/mihai-zotolea/), CS student at UNSTPB (Bucharest).

© 2026 Mihai-Alexandru Zotolea. All rights reserved.
