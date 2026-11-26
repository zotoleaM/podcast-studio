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

When rules collide:
- **Coverage wins over everything.** A shot may stay under `min_shot` and lead-in is skipped if the alternative is a camera without image. A boundary snaps to the nearest frame at which both shots have image.
- **`min_shot` wins over lead-in:** the switch stays on the line if moving it would shorten the previous shot under `min_shot`. A shot must be half a frame longer at each end before snapping, so snapping can't take it under the limit.
- **No camera has image:** `Cut.angle = None`, reason `no_coverage`, so the result still covers the whole duration; the caller warns and puts it in the report.
- **No wide:** gaps and overlaps fall back to a two-shot, then stay on the shot; rule 8 inserts nothing, except that a single speaker alternates between the close angles.
- **Lead-in** applies only to a switch onto a line: going to WIDE earlier would cut off the end of a sentence.
- **Rule 6** first joins pieces of one sentence across a pause up to `silence_to_wide` in which nobody else speaks, so a fragmented diarization doesn't look like a series of reactions.
- **The end** is `duration` rounded down to a frame. Each `Cut` has a `reason` and a `review` flag; the „verifică” marker itself comes with the markers (§5). A low-confidence interval too short for its own shot keeps `review` on the shot that absorbs it.

**What the `editor(main)` step feeds in (`pipeline/editor.py`):** real cameras with a clip placed on the timeline; the role from `episode.toml`, or else from `shows`. Coverage from `sync.json` offsets and clip durations, where a hole of up to a frame between a camera's files isn't a hole. The frame duration of the reference camera, or of the first usable one, kept in `cuts.json` as the only place for it. The duration of the reference audio, or without one, of the image. Virtual angles come with the faces of milestone 6; until then a warning says the cuts stay on real cameras.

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

Decisions (2026-11-20), in `edit_rules.plan_tight`, written by `editor(main)` to `tight.json`:
- `tight.json` holds the pieces on the reference timeline, in order, with a gap wherever something was cut, plus the removed intervals; the project plays the pieces one after another, so it lasts the sum of the pieces.
- A pause is where there is no transcript word and no **separate microphone** hears anyone (a laugh or an untranscribed „mhm” keeps its moment). Turns from diarization don't stop a cut: they span the real pauses too. The silence before the first word and after the last one goes too, without padding at the file's edge.
- A pause next to a word whose time was interpolated (`score` null) is **not cut**: it gets a „verifică” marker and a `warning`.
- A filler is isolated with a pause longer than `subtitles.pause_split` on both sides; a filler with an interpolated time, or next to one, stays. The filler's own microphone doesn't keep it; anybody else's microphone hearing something between the words around it does (a laugh keeps its moment, as for a pause).
- The cuts shrink to whole frames, so they never reach into a word. Without a transcript nothing is cut.
- min_shot in the tight project: pieces of one angle on both sides of a jump count as one shot; a shot under `min_shot` takes the angle of the longer neighbor that has image over all of it.

## 5. Markers and chapters
- „verifică” ("check") markers (low confidence), „filler” markers (the words from `extras.marker_words` and the fillers of the episode's language: `subtitles.fillers_by_language`, else `subtitles.fillers`), „pauză” ("pause") markers (> `extras.long_pause`).
- Chapters: `copywriter` proposes the topics from the transcript (short title + start time); in code, still in `copywriter`, they are aligned to the beginning of the nearest sentence and a minimum of 2 min between chapters is enforced, before `chapters.json` and `youtube.md` are written. `editor(shorts)` only reads `chapters.json` into the FCPXML.
- The marker types and the exact attributes are taken from the FCPXML reference.

Decisions (2026-11-20), in `edit_rules.plan_markers`, written by `editor(main)` to `markers.json` (kinds `check`, `filler`, `pause`, on the reference timeline, on frames):
- „verifică”: every shot with `review` (low confidence), and every pause left in because of an interpolated time (as long as the pause).
- „filler”: every occurrence of a filler from `subtitles.fillers` and of a word from `extras.marker_words`, diacritics and punctuation aside.
- „pauză”: every silence between two words longer than `extras.long_pause`, as long as the silence; not the silence before the first word or after the last one.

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
