# EVALUATION — learning from my edits, statistics, archive

Agent: `analyst` (**Dana**). Works mostly outside the main job, through separate commands.

## 1. Evaluation against my final edit
`studio evaluate <job> --final <file.fcpxml>`
- I finish the project in FCP and export it (File → Export XML).
- `evaluate.py` parses the final project (the `mc-clip` segments and the active angle) and compares it with `cuts.json`.
- Metrics (in `work/<job>/eval.json` and a table in the terminal):
  - **angle agreement**: % of the duration in which the final angle = the proposed angle
  - **cuts kept**: precision/recall on the cut boundaries, with tolerance `eval.tolerance` (0.5 s)
  - **average displacement** of the cuts I moved (and in which direction: earlier/later)
  - cuts added / deleted by me; the average duration of my shots vs. the proposed ones
  - for shorts: which vertical projects I kept, which intervals I modified
- Consecutive segments on the same angle count as one shot, so punch-in splits are not counted as cuts.
- If I also did jump-cuts or deleted pieces, the alignment is done on content (the time in the multicam source), not on the position in the timeline.

## 2. Tuning the rules to my style
`studio tune --jobs ep01,ep02,ep03`
- Reruns `edit_rules.plan_cuts` on saved `speakers.json` files, with different parameters (`min_shot`, `lead_in`, `max_closeup`, `silence_to_wide`, ...), and looks for the combination that maximizes agreement with my final edits (grid search or coordinate descent — fast, no models).
- Minimum 3 evaluated episodes; one episode held out for validation (to avoid overfitting).
- Writes `config/learned_rules.toml` + a diff against the current values; it does **not** apply them on its own — I approve them (I copy them into `studio.toml` or `--rules learned`).
- History in SQLite: the score on each episode, so I can see whether the tool is getting closer to my style over time.

## 3. Statistics from posted shorts
- Platforms don't offer a simple API for personal accounts, so import from a CSV export (TikTok Studio, Instagram, YouTube Studio) or from a CSV filled in by me after the template `config/analytics_template.csv`.
- `studio analytics import <file.csv>`: matches each row with a short (by the id in the name/description, otherwise title + date) and saves views, average retention, % watched to the end, likes, shares, saves.
- `clipper` receives in its prompt 3–5 examples that went best and 2–3 that went poorly (transcript + metrics + hook), as examples. Text only, short.
- `studio analytics report`: what works (duration, hook type, topic, speaker, subtitle preset) — simple, descriptive statistics, no "certain" conclusions from little data (warning below 20 clips).

## 4. Archive and search
`studio search "termen" [--speaker host]`
- **SQLite FTS5** index over all transcripts (words with times, speaker, episode). Free, local, fast.
- Result: episode, timecode, speaker, context fragment; `--fcpxml` generates a project with all the fragments found (useful for compilations or recycling clips).
- Later (with my approval for the new dependency): semantic search with local embeddings.

## 5. Benchmark against a commercial product (for the portfolio)
- The same episode processed by a commercial clip tool and by Podcast Studio.
- I compare: the overlap of the chosen clips, the quality of the Romanian subtitles (WER on 5 minutes of transcript corrected manually by me, diacritics), my correction time until a postable clip.
- The results (without other people's materials) in a section of the README.

## Tests
- `evaluate` on synthetic pairs (proposed cuts vs. known modified "final") → exact metrics
- `tune` finds the parameters that generated a synthetic "final"
- matching CSV → short with slightly different titles
- FTS5: search with and without diacritics („sa” finds „să”) — normalization at indexing
