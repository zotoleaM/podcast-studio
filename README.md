# Podcast Studio

An agent-based editing studio for my Romanian-language podcasts, built for Final Cut Pro. It adapts to however the episode was recorded — one camera or several, audio from a camera or a separate mic per speaker — and reports clearly what it couldn't do.

From raw footage it produces:
- a Final Cut Pro library import (FCPXML) with a synced multicam clip, an auto-cut main edit based on who is speaking, a tight jump-cut version, review markers and chapters;
- short clips (9:16, 4:5, 1:1) picked by an LLM and approved by me, with face-tracking crops, split screens, punch-ins and animated Romanian subtitles — rendered as MP4 and as editable FCP projects;
- titles, descriptions, hooks and scored YouTube title options;

and shows the whole process as a 3D isometric office where each agent works at its own desk. It also measures itself against my final edits and tunes its rules to my style.

> Status: in development — see [docs/ROADMAP.md](docs/ROADMAP.md). Milestone 0 is done: the skeleton runs end to end with placeholder steps, so no real editing happens yet.

## What works today
```bash
cd backend && uv sync
uv run studio --help
uv run studio run <folder> --job test          # any folder, even an empty one
uv run studio run <folder> --job test --yes    # answer questions automatically
uv run studio step setup --job test --source <folder>
uv run studio step ingest --job test           # the job remembers its folder
uv run pytest -q
```
- Each job writes to `work/<job>/`: `events.jsonl`, `setup.json`, `out/report.md`, plus `dummy/<step>.json` placeholders for the steps not built yet.
- The placeholder setup claims nothing: its modes stay `null` and it warns that no detection ran. Vision is skipped, with a log event explaining why.
- One placeholder step asks a real question in the terminal. Without a terminal and without `--yes`, the job stops with a clear message instead of deciding for you.
- Finished steps are skipped on a rerun (`--force` runs them again), and a saved answer isn't asked twice.
- A job stays bound to its folder: to run on another folder, use another `--job` or delete `work/<job>/`.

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

Mac (`ffmpeg-full` because it includes libass; it needs to be added to the PATH):
```bash
brew install uv ffmpeg-full
echo 'export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"' >> ~/.zshrc
source ~/.zshrc
uv python install 3.11
cp .env.example .env                       # ANTHROPIC_API_KEY, HF_TOKEN
cp config/studio.example.toml config/studio.toml
cd backend && uv sync --extra ml --extra vision-mac
uv run studio run ../samples/ep01 --job ep01
```

## Docs
[SPEC](docs/SPEC.md) · [SETUP_DETECTION](docs/SETUP_DETECTION.md) · [ARCHITECTURE](docs/ARCHITECTURE.md) · [EVENTS](docs/EVENTS.md) · [EDIT_RULES](docs/EDIT_RULES.md) · [FCPXML](docs/FCPXML.md) · [VISION](docs/VISION.md) · [SUBTITLES](docs/SUBTITLES.md) · [OFFICE_3D](docs/OFFICE_3D.md) · [EVALUATION](docs/EVALUATION.md)
