# How to get started with Claude Code

## Installation
Ubuntu:
```bash
sudo apt update && sudo apt install -y ffmpeg
curl -LsSf https://astral.sh/uv/install.sh | sh
source "$HOME/.local/bin/env"
uv python install 3.11
```

Mac (`ffmpeg-full` because it includes libass; it needs to be added to the PATH):
```bash
brew install uv ffmpeg-full
echo 'export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"' >> ~/.zshrc
source ~/.zshrc
uv python install 3.11
```

## Steps
1. Unzip the `podcast-studio` folder wherever you want (e.g. `~/Projects/`).
2. In the terminal:
   ```bash
   cd ~/Projects/podcast-studio
   git init && git add . && git commit -m "Project docs and Claude Code setup"
   mkdir -p samples/ep01 backend/tests/fixtures assets/fonts
   ```
3. Put a ~5 minute fragment of a podcast in `samples/ep01/`, exactly as it comes out of the cameras (don't rename anything — the tool has to recognize them on its own). `episode.toml` is optional; you can copy `config/episode.example.toml` if you want to give speaker names or a glossary.
   Ideally, later on, 1–2 more test episodes filmed differently (a single camera, or with separate microphones), to check the different modes.
4. The Final Cut reference files: export them one at a time, before the milestone that requires them. The list and the steps are in `docs/FCPXML.md` (the first one is needed at milestone 2).
5. Start Claude Code in the folder (`claude`) and type:
   ```
   /milestone 0
   ```
   Then, in turn, `/milestone 1`, `/milestone 2` ... The first usable version comes after milestone 3.

## Commands
- `/milestone <n>` — work on a milestone from the roadmap, with a plan approved by you
- `/setup-check <ep>` — setup detection only: what it found, which mode, which limits
- `/run-sample <ep>` — the whole pipeline on an episode + summary
- `/evaluate <ep> <fcpxml final>` — compare your final edit with the automatic version
- `/verify` — lint + tests + FCPXML check + frontend build

## Subagents
- `fcpxml-reviewer` — checks the FCPXML before you import it
- `test-designer` — writes tests from specifications
- `fixture-maker` — generates synthetic media for the setup matrix

You can delete this file after you get started.
