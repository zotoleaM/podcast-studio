---
description: Run the pipeline on an episode from samples/ and summarize the result
argument-hint: <folder from samples/, e.g. ep01>
model: sonnet
---

1. Check that `samples/$ARGUMENTS/` exists and list the files (don't modify anything there).
2. Run `cd backend && uv run studio run ../samples/$ARGUMENTS --job $ARGUMENTS`.
3. If a step fails: show the error, the probable cause and propose a fix. Don't delete `work/$ARGUMENTS/` without asking.
4. On success, summarize from `work/$ARGUMENTS/`: the camera offsets, the duration, the number of cuts, the time per speaker, the proposed clips and the path to the FCPXML.
