# VISION — faces, who is speaking visually, crop that follows the face, split screen, punch-in

Agent: `vision` (**Radu**, step „Viziune”). Runs after `diarizer`. Everything is optional: if the `vision` extra is not installed or no faces are visible, the pipeline continues on audio only (`docs/SETUP_DETECTION.md` §6).

## 1. Face detection (`pipeline/vision/faces.py`)
- Abstract `FaceBackend` backend with two implementations:
  - **Apple Vision** through `pyobjc-framework-Vision` (`VNDetectFaceLandmarksRequest`) — preferred on the Mac, fast.
  - **MediaPipe Face Landmarker** — fallback, also works on Linux.
- Decoding with FFmpeg through a pipe, frames scaled to 720p, sampling `vision.sample_fps` (default 8).
- Simple IoU tracker between samples → stable `track_id` per person per camera.
- Output `faces.json`: per camera, per track: list of `{t, bbox (normalized 0–1), mouth_open, yaw, confidence}`.
- `mouth_open` = the distance between the upper and lower lip / face height (invariant to zoom).
- **Short sampling for `setup` (from milestone 6):** before the full `vision` step, `setup` uses `FaceBackend` on a few frames per camera to determine what each camera shows and `video_mode` (`docs/SETUP_DETECTION.md` §2).

## 2. Visual speech activity (`vision/lips.py`)
- On sliding 0.5 s windows: the variance of `mouth_open` → activity score 0–1 per track.
- Faces in profile (large |yaw|) or with low confidence → score `null`, not 0.

## 3. Automatic speaker → camera/face mapping (`vision/mapping.py`)
- For each pair (speaker from `speakers.json`, face track): the correlation between the speaker's timeline and the lip activity.
- Optimal assignment with `scipy.optimize.linear_sum_assignment`.
- Confidence = the difference between the best and the second option. Below `vision.mapping_min_margin` → `approval_requested` of type `mapping` (see SETUP_DETECTION §5).
- Result `mapping.json`: speaker → (dedicated camera, track) + (wide camera, track) for virtual crop.
- This removes the need for `camera = ...` in `episode.toml` (it remains as an override).

## 4. Confirming / correcting diarization in `MIX` mode
- On each turn from the diarization: if the lips of the assigned speaker are active → high confidence.
- If another speaker clearly has active lips and the assigned one doesn't → the turn is relabeled only if the difference is large (`vision.relabel_threshold`); otherwise only lower confidence.
- Result: updated `speakers.json` + `confidence.json` (confidence per interval), used by the editor for „verifică” ("check") markers.

## 5. Virtual angles (`WIDE_ONLY` / `PARTIAL` mode)
- From the face bbox in the wide, a 16:9 rectangle is calculated around the speaker (head + shoulders, `vision.virtual_framing`).
- Smoothing (see §6), limited by `vision.max_upscale`.
- In FCPXML: the virtual angle = the same clip with `adjust-transform` (scale + position). Whether this is done as a separate `mc-angle` in the multicam or as a transform on the `mc-clip` in the spine is decided after `reference_transform.fcpxml` (`docs/FCPXML.md`).

## 6. Vertical crop that follows the face (`vision/tracking.py`)
- The target: the center of the active speaker's face, with "headroom" (eyes at ~1/3 from the top).
- Smoothing with a **One Euro** filter (or a critically damped spring) + **dead zone**: the frame doesn't move for small head movements; maximum pan speed limited.
- No significant movement → static crop per clip (cleaner and easier to edit).
- Export:
  - FFmpeg (rendered shorts): crop on short segments (e.g. 0.5 s) with interpolation, generated as a `sendcmd` filter or as an expression; the simplest variant that passes the tests.
  - FCPXML (vertical projects): `adjust-transform` with position keyframes, sparse (only at real changes), structure copied from the reference.

## 7. Split screen on overlaps (vertical formats only)
- Trigger: overlap > `split.min_overlap` (1.2 s) **or** rapid exchange of lines (≥ 3 changes in 6 s).
- 9:16 layout: two faces one above the other (1080×960 each), the speaker who started first on top; 4:5 / 1:1: side by side or top/bottom according to config.
- Minimum duration 2 s, no more than `split.max_ratio` (30%) of the clip.
- Export: FFmpeg `vstack`/`hstack`; FCPXML: two clips on different lanes with transform + crop.

## 8. Automatic punch-in (digital zoom)
- It runs in `editor(shorts)`, after `clipper`, so that the punchlines exist; the result goes into `punchins.json` (`docs/EDIT_RULES.md` §2).
- Only if the source allows it: maximum zoom = source resolution / output resolution, capped at `punchin.max_scale` (default 1.5). 4K → 1080p allows up to 2×.
- Triggers: audio energy peak above the speaker's median by `punchin.energy_db`; laughter (peak + tokens like „(râsete)” ("(laughter)") in the transcript); moments marked by `clipper` as punchlines.
- Rules: only once per `punchin.min_gap` (30 s), not less than 1 s from a cut, lasts 2–5 s, centered on the speaker's face; instant "cut-in" by default, animated zoom optional.
- In FCPXML: `adjust-transform` on the respective segment (the cut is split into 3 pieces: before / zoom / after).

## Tests
- precalculated `faces.json` as fixtures (no models in the fast tests).
- mapping: synthetic timelines with known correlation → the correct assignment + confidence below the threshold when two faces are equally active
- smoothing: a face that "shakes" doesn't move the frame; a large movement is followed without exceeding the maximum speed
- split screen and punch-in comply with all the duration/frequency/scale limits
- `pytest -m slow`: a real 30 s clip from `samples/` → at least one face detected per camera
