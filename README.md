# Podcast Studio

An agent-based editing studio for my Romanian-language podcasts, built for Final Cut Pro. It adapts to however the episode was recorded — one camera or several, audio from a camera or a separate mic per speaker — and reports clearly what it couldn't do.

From raw footage it produces:
- a Final Cut Pro library import (FCPXML) with a synced multicam clip, an auto-cut main edit based on who is speaking, a tight jump-cut version, review markers and chapters;
- short clips (9:16, 4:5, 1:1) picked by an LLM and approved by me, with face-tracking crops, split screens, punch-ins and animated Romanian subtitles — rendered as MP4 and as editable FCP projects;
- titles, descriptions, hooks and scored YouTube title options;

and shows the whole process as a 3D isometric office where each agent works at its own desk. It also measures itself against my final edits and tunes its rules to my style.

Podcasts are the core. The planned extensions take the same pipeline to concerts, festivals, live sessions and DJ sets, to artists and their social media teams, and to sponsor reports, and wrap it in a local app anyone can install — see [SPEC](docs/SPEC.md) and the order of work in [ROADMAP](docs/ROADMAP.md).

> Status: in development — see [docs/ROADMAP.md](docs/ROADMAP.md). Setup detection and sync (milestone 1) work on the synthetic test matrix and still have to be checked on a real episode. Milestone 2 has started: speaker detection from microphones, transcription with WhisperX and the cuts exist; diarization of a shared sound waits for a Hugging Face token, and the FCPXML doesn't exist yet. The later steps are placeholders, so no real editing happens yet.

## What works today
```bash
cd backend && uv sync
uv run studio --help
uv run studio run <folder> --job test          # any folder, even an empty one
uv run studio run <folder> --job test --yes    # answer questions automatically
uv run studio step setup --job test --source <folder>
uv run studio step ingest --job test           # the job remembers its folder
uv run studio step transcribe --job test        # needs the ml extra: uv sync --extra ml
uv run studio step diarize --job test
uv run studio step captions --job test --subtitle-preset clean
uv run studio subtitle-preview --job test --preset bold-pop --start 60 --format 9:16
uv run pytest -q -m "not slow and not media"  # a few seconds, without FFmpeg
uv run pytest -q                               # the first run generates the synthetic matrix (about 90 s)
uv run pytest -q -m slow                       # the real WhisperX on a fragment of an episode
```
- When the selected tests include media ones, the run stops before the first test if `ffmpeg`/`ffprobe` are missing or the FFmpeg build has no `drawtext` or `ass` filter, and says how to install the right build.
- `samples` and `work` can be links to an external disk. If the disk isn't connected, or is unplugged during a job, the command stops with a message saying what is missing. Hidden files such as `.DS_Store` are ignored, and they don't invalidate the cache.
- `setup` probes every media file and works out the sources (split files included), the audio × video mode, the capabilities and the limits: `inventory.json`, `setup.json`. What it can't tell, it asks; `episodes/<ep>.toml` (see `config/episode.example.toml`) can answer in advance, and wins over an `episode.toml` in the episode's folder.
- With several cameras and no separate microphones, `setup` listens to each camera and picks the best sound for the whole episode, by signal/noise, clipping, balance between speakers and coverage. The scores and the reason are in `setup.json` and `report.md`; close scores become a question, and `reference_audio` in `episode.toml` overrides the choice.
- `ingest` makes CFR copies of VFR clips, writes the reference audio and syncs each clip by timecode, sound or manual offset, measuring drift and coverage gaps: `media/`, `audio.wav`, `sync.json`.
- `transcribe` runs WhisperX on the reference audio (`large-v3`, int8 on CPU, with word times from the Romanian alignment model): `transcript.json`. On an M1 it takes about as long as the episode. The result is cached by the content of `audio.wav`, so rerunning `ingest` doesn't redo it; a new glossary or model does. Without the `ml` extra it writes an empty transcript and says why. `paths.models_dir` in `config/studio.toml` keeps the downloaded models (about 4 GB) on an external disk.
- `diarize` finds out who speaks from separate microphones, filtering the voice that leaks between them: `speakers.json`, `confidence.json`, `setup_refined.json`. A shared sound is diarized with pyannote through WhisperX, which needs `HF_TOKEN` in `.env` and the model's terms accepted on huggingface.co; without them, the report says so and there are no turns. A step whose model becomes available runs again on its own.
- `captions` turns `transcript.json` + `speakers.json` into `captions.json` and `out/captions.srt`: diacritics, glossary from `episodes/<ep>.toml`, fillers, cards by the subtitle preset (`presets/subtitles/`; `--subtitle-preset` wins over `subtitle_preset` in the episode, which wins over `studio.toml`). A new preset, glossary or subtitle setting makes the captions again on the next run. `pipeline/ass.py` already makes the animated `.ass` of a short; `producer` doesn't exist yet, but `studio subtitle-preview` burns a preset into a few seconds of the episode (one camera, cropped in the middle, `audio.wav`) into `work/<job>/previews/subtitles/`, with the fonts from `assets/fonts/` (Inter, Montserrat) and a warning if libass had to use a system font.
- `llm.py` is the only code that talks to Anthropic: one request, an answer validated against a pydantic model, one retry with the reason when it isn't valid, and short messages for a refusal, a cut-off answer, a missing key or no network. Nothing calls it yet; the clipper and the copywriter will. The key goes in `.env` as `ANTHROPIC_API_KEY`.
- `editor_main` turns the turns into cuts for the cameras that have image, following the rules in [EDIT_RULES](docs/EDIT_RULES.md): `cuts.json`. From the transcript it also makes the tight project, without the long pauses (`tight.json`), and the „verifică” / „filler” / „pauză” markers (`markers.json`). Nothing reads them yet, because the FCPXML doesn't exist.
- Each job also writes `events.jsonl`, `out/report.md`, plus `dummy/<step>.json` placeholders for the steps not built yet. If a step fails, the report is still written, saying what worked and where it stopped.
- Vision is skipped, with a log event explaining why.
- One placeholder step asks a real question in the terminal. Without a terminal and without `--yes`, the job stops with a clear message instead of deciding for you.
- Finished steps are skipped on a rerun (`--force` runs them again), and a saved answer isn't asked twice.
- A job stays bound to its folder: to run on another folder, use another `--job` or delete `work/<job>/`.
- A step that reads only `work/` (`transcribe`) also runs on a computer where the footage isn't: copy `work/<job>/` there without `cache/`, run `studio step transcribe --job <job>`, and bring back `cache/transcribe/`. On the first computer the same step then finds the result in the cache. Episode settings needed there (the glossary) belong in `episodes/<ep>.toml`, which travels with the repo.

## Quick start
Ubuntu:
```bash
sudo apt update && sudo apt install -y ffmpeg
curl -LsSf https://astral.sh/uv/install.sh | sh
source "$HOME/.local/bin/env"
uv python install 3.11
cp .env.example .env                       # ANTHROPIC_API_KEY, HF_TOKEN
cp config/studio.example.toml config/studio.toml
cd backend && uv sync --extra ml --extra vision
uv run studio run ../samples/ep01 --job ep01
```

Mac (`ffmpeg-full` because it has the `ass`, `subtitles` and `drawtext` filters; `brew link` makes it the `ffmpeg` in the PATH):
```bash
brew uninstall ffmpeg                      # only if it is installed
brew install uv ffmpeg-full
brew link --force --overwrite ffmpeg-full
uv python install 3.11
cp .env.example .env                       # ANTHROPIC_API_KEY, HF_TOKEN
cp config/studio.example.toml config/studio.toml
cd backend && uv sync --extra ml --extra vision-mac
uv run studio run ../samples/ep01 --job ep01
```

## CI
GitHub Actions (`.github/workflows/ci.yml`) runs on Ubuntu with `uv` and Python 3.11, without the `ml` and `vision` extras:
- `fast`, on every branch: `ruff check`, `ruff format --check` and `pytest -m "not slow and not media"`, without FFmpeg.
- `media`, only on a push to `main` or when started by hand (`workflow_dispatch`): `pytest -m media`, with FFmpeg from apt.

## Docs
Core: [SPEC](docs/SPEC.md) · [SETUP_DETECTION](docs/SETUP_DETECTION.md) · [ARCHITECTURE](docs/ARCHITECTURE.md) · [EVENTS](docs/EVENTS.md) · [EDIT_RULES](docs/EDIT_RULES.md) · [FCPXML](docs/FCPXML.md) · [VISION](docs/VISION.md) · [SUBTITLES](docs/SUBTITLES.md) · [PRODUCER](docs/PRODUCER.md) · [OFFICE_3D](docs/OFFICE_3D.md) · [EVALUATION](docs/EVALUATION.md) · [PERFORMANCE](docs/PERFORMANCE.md) · [ROADMAP](docs/ROADMAP.md)

Planned extensions: [MUSIC_LIVE](docs/MUSIC_LIVE.md) · [ARTIST_PRESETS](docs/ARTIST_PRESETS.md) · [PLATFORM_EXPORT](docs/PLATFORM_EXPORT.md) · [CALENDAR](docs/CALENDAR.md) · [SPONSOR_REPORT](docs/SPONSOR_REPORT.md) · [IMPORT](docs/IMPORT.md)

Not planned yet: [FUTURE_IDEAS](docs/FUTURE_IDEAS.md)
