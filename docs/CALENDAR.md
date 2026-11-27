# CALENDAR — a posting calendar (simple version)

Status: **planned**, after the copywriter (milestone 3) and the platform export (`docs/PLATFORM_EXPORT.md`). Order: `docs/ROADMAP.md` ("Order of work").
**The tool never posts by itself.** Automatic posting through a cloud service is only an idea for later: `docs/FUTURE_IDEAS.md`.

## The problem
After a job there are 5–15 approved clips for several platforms. Deciding what goes out when, in what order, with which description, is done by hand in a spreadsheet, and the strongest clip often goes out on a random day.

## What it receives
- The approved clips with their texts (copywriter) and platform packages (`out/platforms/`).
- The **launch date** (the episode / the concert recap / the release), the **platforms**, the **rhythm** (e.g. 1 per day per platform, or 3 per week).
- Optionally: the artist preset (tone, hashtags, `docs/ARTIST_PRESETS.md`), time zone.

## What it does, step by step
1. **Order** (deterministic planner, pure functions):
   - one or two teasers before the launch;
   - the strongest clip (the clipper's score, later the analytics) on launch day;
   - no two consecutive posts on the same topic (topics: the clipper's labels, or grouped by the LLM);
   - spread over the platforms by the rhythm, never two posts on the same platform in the same slot.
2. **Hours**: default hours per platform (in the config) until there are own statistics; after the analysis milestone (`docs/EVALUATION.md` §3), learned from the user's analytics — as a proposal, approved by the user, like the learned rules.
3. **For each post**: platform, day, hour, the description adapted to the platform (LLM: shortened/adapted from the copywriter's text, within the platform's limit), hashtags, the cover, the file.
4. **Approval**: the calendar is shown; the user moves posts, changes texts, removes posts. Nothing is final until approved.

## What it produces
- `out/calendar/calendar.json` — the plan (the source for the rest).
- **A calendar screen** in the app (week/month view, read-only in the first version; moves happen in the approval card).
- **`calendar.ics`** — one event per post, with a reminder and, in the description, the text ready to copy and the path to the file.
- **`calendar.csv`** — for import into Meta Business Suite, Buffer or Later (columns as those tools expect; checked against their current import templates at implementation).

## How it is implemented
- Planner: pure functions with tests (teaser before, strongest at launch, no consecutive topics, rhythm respected).
- LLM (`llm.py`) only for: adapting the descriptions per platform, and grouping clips by topic when the clipper gave no labels.
- `.ics`: written by hand (the format is simple text, RFC 5545) — no new dependency.
- CSV: standard `csv` module, one template per tool.

## Limits
- Default hours are generic; until there are own analytics they are only a starting point.
- The CSV templates of Buffer/Later/Meta change; checked at implementation, with the date in the code.
- The tool doesn't know what else the artist posts on the same days.

## To decide
- The default rhythm and hours per platform.
- Whether the calendar spans several jobs (an episode + a concert in the same week).
