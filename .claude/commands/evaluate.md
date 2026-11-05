---
description: Compare my final edit from FCP with the automatic version
argument-hint: <job> <path to the FCPXML exported by me>
---

Arguments: $ARGUMENTS (first = job, second = the final FCPXML file).

1. Run `cd backend && uv run studio evaluate <job> --final <file>`.
2. Summarize the metrics from `work/<job>/eval.json` (`docs/EVALUATION.md` §1): angle agreement, cuts kept, average displacement and direction, shots added/deleted, shorts kept.
3. Tell me 2–3 concrete patterns (e.g. "you consistently move cuts ~0.3 s earlier", "you remove wide inserts under 3 s") and which `[edit]` parameters would cover this.
4. If there are at least `eval.min_episodes_for_tune` evaluated episodes, propose running `studio tune`, but don't apply anything without my confirmation.
