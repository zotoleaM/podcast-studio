# How to get started with Claude Code

## Installation
Ubuntu:
```bash
sudo apt update && sudo apt install -y ffmpeg
curl -LsSf https://astral.sh/uv/install.sh | sh
source "$HOME/.local/bin/env"
uv python install 3.11
```

Mac (`ffmpeg-full` because it has the `ass`, `subtitles` and `drawtext` filters; `brew link` makes it the `ffmpeg` in the PATH):
```bash
brew uninstall ffmpeg                      # only if it is installed
brew install uv ffmpeg-full
brew link --force --overwrite ffmpeg-full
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

## Hooks
Configured in `.claude/settings.json`, with the scripts in `.claude/hooks/` (they need `python3`).
- `protect_samples.py` (before Edit/Write) — blocks any write to a file in `samples/`.
- `guard_bash.py` (before Bash) — blocks commands that move, delete or overwrite something in `samples/` (`rm`, `mv`, `cp` onto it, `>` redirections and similar), and commands that read or display `.env` or `.env.*` files such as `.env.local` (`cat`, `less`, `grep`, `source` and similar). `.env.example` stays allowed.
- `check_python.py` (after Edit/Write) — for `.py` files in `backend/` only: runs `uv run ruff check` on the file, then `uv run pytest -q -x` without the `slow` and `media` tests (a few seconds), with a 60 s timeout. The full suite stays in `/verify`. A failure goes back to Claude to fix. It passes without running anything while `backend/` isn't initialized or `uv` is missing, and it treats "no tests yet" as a pass.

Limits: `guard_bash.py` reads the text of the command, so it stops mistakes, not deliberate obfuscation; a script that gets the path at runtime is not detected. `check_python.py` doesn't run when a `.py` file is changed through Bash. The `Read` deny rules can't exclude `.env.example` from a pattern, so they list the common `.env.*` names; another name is protected only in Bash and `.gitignore`.
