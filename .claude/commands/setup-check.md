---
description: Run only the setup detection on an episode and explain what it found
argument-hint: <folder from samples/, e.g. ep01>
model: sonnet
---

1. List the files in `samples/$ARGUMENTS/` (don't modify anything there).
2. Run `cd backend && uv run studio step setup --job $ARGUMENTS --source ../samples/$ARGUMENTS`, then `step ingest` if the first step succeeded. If it stops at a question (no terminal here), show me the question from `work/$ARGUMENTS/` and the override that would answer it; use `--yes` only if I agree.
3. From `work/$ARGUMENTS/setup.json` and `sync.json`, summarize in Romanian:
   - the sources found (cameras, with how many files each; external audio; microphones) and how it grouped them
   - the audio × video mode and the A–D label
   - the sync method, the offsets, the drift
   - `capabilities` and all the warnings, with what I could do to avoid them next time
4. If something looks wrong compared to what you see in the files, tell me and propose the exact override for `episode.toml`.
