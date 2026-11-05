# EDIT_RULES — cuts, punch-in, split screen, jump-cut, markers

All in `pipeline/edit_rules.py`, as pure functions, with the parameters from `config/studio.toml` (`[edit]`, `[punchin]`, `[split]`, `[jumpcut]`, `[extras]`), possibly overridden by `config/learned_rules.toml` (`docs/EVALUATION.md`).

## 1. The main cuts
```python
def plan_cuts(speakers: list[SpeakerTurn], angles: list[AngleInfo], coverage: Coverage,
              confidence: ConfidenceMap, duration: Fraction, fd: Fraction,
              rules: EditRules) -> list[Cut]: ...
```
- `angles`: the available angles — real cameras + virtual angles from the wide (`docs/VISION.md` §5), each with which speaker it shows and the role (wide / single / two-shot).
- `coverage`: the intervals in which each angle has image (stopped cameras, gaps between files).

Rules, in order of application:
1. **Coverage:** an angle can be chosen only where it has image. If the speaker's angle is missing → the speaker's virtual angle → wide → any available angle.
2. **Gaps:** no speaker > `silence_to_wide` (1.5 s) → WIDE.
3. **Overlaps:** two speakers > `overlap_to_wide` (0.8 s) → WIDE (or two-shot, if it exists).
4. **Low confidence:** interval with confidence below `confidence_min` → WIDE + „verifică” ("check") marker.
5. **Active speaker:** otherwise, the speaker's best angle (dedicated > virtual).
6. **Short reactions:** interventions under `min_turn` (1.0 s) don't change the camera.
7. **Minimum shot duration:** no shot under `min_shot` (2.0 s); short segments are merged with the longer neighbor.
8. **Variation:** after `max_closeup` (25 s) on the same close angle → `wide_insert` (3 s) on WIDE, then back. With a single speaker and several cameras: alternation wide ↔ close at the same interval.
9. **Lead-in:** the switch comes `lead_in` (0.15 s) before the line.
10. **Snap to frame** and **merging** of consecutive cuts on the same angle.

## 2. Punch-in
`plan_punchins(cuts, triggers, faces, source_res, out_res, rules) -> list[Cut]` — splits the affected cuts into before / zoom / after.
- It runs in `editor(shorts)`, after `clipper`, so that the punchlines exist as triggers.
- The result goes into `punchins.json`; `cuts.json` remains the result of `plan_cuts`.
- Triggers, limits and frequency: `docs/VISION.md` §8.
- Without face data → punch-in centered on the center of the frame only for `single` angles; never on the wide without faces.

## 3. Split screen (short formats only)
`plan_splits(short_interval, speakers, mapping, rules)` — conditions in `docs/VISION.md` §7.

## 4. Jump-cut ("tight")
`plan_tight(cuts, transcript, speakers, rules) -> list[Cut]`
- Pauses > `jumpcut.max_pause` (0.6 s) are removed, keeping `jumpcut.padding` (0.12 s) at each end.
- Optional (`jumpcut.remove_fillers`): „ăă”, „ăăm” ("uh", "um") etc. are removed only if they are isolated (pause before and after).
- Never cut in the middle of a word; cuts fall on the word boundaries from the transcript.
- Angles are kept from `cuts`; after removing the pieces, `min_shot` is reapplied.
- The tight project doesn't receive punch-ins.
- The result is a **separate project** in the FCPXML; the main project remains untouched.

## 5. Markers and chapters
- „verifică” ("check") markers (low confidence), „filler” markers (the words from `extras.marker_words` and the fillers from `subtitles.fillers`), „pauză” ("pause") markers (> `extras.long_pause`).
- Chapters: `copywriter` proposes the topics from the transcript (short title + start time); in code, still in `copywriter`, they are aligned to the beginning of the nearest sentence and a minimum of 2 min between chapters is enforced, before `chapters.json` and `youtube.md` are written. `editor(shorts)` only reads `chapters.json` into the FCPXML.
- The marker types and the exact attributes are taken from the FCPXML reference.

## Cases to test
- a single speaker, one / two / three cameras
- rapid alternation under `min_shot` → no shot shorter than 2 s
- long overlap → WIDE / two-shot; long pause → WIDE
- the other person's short „da” ("yes") → no change
- the speaker's camera stops at minute 3 → after minute 3 the virtual angle or the wide is used, never the stopped camera
- low confidence on an interval → WIDE + marker
- `WIDE_ONLY` mode → only virtual angles + wide
- punch-in: scale limits (1080p source → no punch-in), frequency, distance from cuts
- jump-cut: no cut in the middle of a word; final duration = initial duration − the removed pauses (± padding)
- the result covers exactly `[0, duration)`, without gaps or overlaps
