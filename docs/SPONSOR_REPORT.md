# SPONSOR_REPORT — a report for sponsors

Status: **planned**. Part 1 (mentions in the transcript) after shorts (milestone 3); part 2 (logo in frame) after vision (milestone 6). Order: `docs/ROADMAP.md` ("Order of work").

## The problem
A sponsor wants to know how often and how long it appeared: how many times it was mentioned, whether its logo was visible, in which clips. Today that means watching the whole episode/concert again with a stopwatch.

## What it receives
- The sponsors, defined per episode (`episodes/<ep>.toml`) or per artist preset: name, **keywords** (the name, the product, variants: „Zomed”, „zo med”, „aplicația Zomed”), optionally the **logo image(s)** given by the user.
- The job's transcript (`transcript.json`), the cuts and the approved clips; for part 2, the video (vision).

## What it does, step by step
### Part 1 — mentions in the transcript
1. Keywords are matched in the transcript with **fuzzy matching**, the same rules as the glossary (`docs/SUBTITLES.md`: without case/diacritics/spaces, similarity threshold, short terms exact).
2. Each mention: time, speaker, the sentence around it.
3. The mentions are mapped to the final edit (main project, tight project) and to the approved clips: which ones survive in what is published.

### Part 2 — logo in frame (needs vision)
4. For each camera, frames sampled (e.g. 2 fps on low-res) are searched for the sponsor's logo, **from the logo image given by the user**: feature matching (ORB + homography) for a flat logo (banner, screen, product), with a confidence per detection.
5. Detections are joined into intervals (visible from … to …), with the camera; mapped to the final edit (visible only if that camera is on screen at that moment) and to the clips.

### Report
6. Per sponsor: the number of mentions, the number of logo appearances, **the total duration on screen**, timestamps, the clips they appear in, a few thumbnails.
7. Optionally, **clips dedicated to the sponsor**: the moments with a mention (sentence boundaries) proposed as extra short candidates, approved like the others.

## What it produces
- `out/sponsors/<sponsor>.md` (readable) + `<sponsor>.json` (data), optionally `.pdf` later.
- Markers in the FCPXML for the mentions and the logo intervals (a separate marker kind).
- `report.md`: what was found, the confidence of the logo detection, what wasn't checked (e.g. no vision → only mentions).

## How it is implemented
- Mentions: reuses the glossary matcher in `text.py` / `captions.py` (pure functions).
- Logo: **OpenCV** (`vision` extra): ORB features + `findHomography`, multi-scale; pure function over decoded frames, tested with synthetic frames containing a pasted logo.
- Mapping to the edit: from `cuts.json`/`tight.json` and the clips' intervals (pure functions).

## Limits
- Spoken mentions depend on the transcript (a brand name transcribed badly is missed; the glossary helps).
- Logo detection: small, blurred, distorted or partially hidden logos, LED screens and reflections are missed or give false hits; logos without texture (a single-color shape) match badly with ORB. Confidence is reported, never hidden.
- The report counts what the tool saw, not views; combining with the platform statistics comes with analytics.

## To decide
- Whether a learned detector (a small model trained on the user's logo) is worth it later, versus feature matching.
- The report format sponsors want (PDF with the artist's preset).
