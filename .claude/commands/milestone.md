---
description: Work on a milestone from docs/ROADMAP.md, step by step
argument-hint: <milestone number, e.g. 1>
---

We are working on **Milestone $ARGUMENTS** from `docs/ROADMAP.md`.

1. Read `CLAUDE.md`, `docs/ROADMAP.md`, `docs/SETUP_DETECTION.md` and the documents from `docs/` indicated at this milestone.
2. Check what is already done in the code (don't assume). If the previous milestones aren't ready, tell me and stop.
3. Check whether the milestone requires a Final Cut reference file (`docs/FCPXML.md`). If it is missing from `backend/tests/fixtures/`, tell me exactly what to export and stop until I have it.
4. Propose a short plan (max 10 points), with the files you create/modify. Wait for my confirmation.
5. Implement in small steps. Write the tests first (you can use `test-designer`; for synthetic media `fixture-maker`), then the code. Run the tests after each step.
6. Any function that depends on the setup must be tested on the matrix from `docs/SETUP_DETECTION.md` §8, not only on my usual setup.
7. When all the milestone's checkboxes are done:
   - `uv run pytest -q` (and `npm run build` in `office/` if applicable);
   - if the milestone touches FCPXML: the `fcpxml-reviewer` subagent on the output;
   - check off the points in `docs/ROADMAP.md`, update `README.md`;
   - propose a commit message and commit only after I confirm.
8. At the end, tell me exactly what to test manually (e.g. the import into Final Cut Pro, an episode filmed differently).
