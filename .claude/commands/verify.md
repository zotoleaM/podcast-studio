---
description: Run all the checks and report what is broken
model: sonnet
---

Run, in order, and briefly report the result of each:
1. `cd backend && uv run ruff check .`
2. `cd backend && uv run pytest -q`
3. if `work/*/out/*.fcpxml` exists: the `fcpxml-reviewer` subagent on the most recent one
4. if `office/package.json` exists: `cd office && npm run build`

Don't fix anything automatically. List the problems in order of severity and propose what to solve first.
