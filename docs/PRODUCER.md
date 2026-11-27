# PRODUCER — rendering the shorts

Agent: `producer` (**Andrei**). Milestone 3 (rendering), and it closes the open item of milestone 5 (the `.ass` burned in per short).
It runs twice in a job: `producer_preview` before the shorts approval, `producer` after it (`docs/SPEC.md`, "The flow of a job"). Deterministic code, no LLM.
Not in this document: the face-following crop, split screen and punch-in (milestone 6, `docs/VISION.md`), the per-platform export (`docs/PLATFORM_EXPORT.md`), the artist's logo (`docs/ARTIST_PRESETS.md`). The design leaves room for them (§4, "the shot list").

## 1. Inputs (all in `work/<job>/`)
| File | Used for |
|---|---|
| `shorts.json` | the proposed clips: `start`, `end` on the reference timeline, title, score (from `clipper`, or from the manual clips, §11) |
| `approvals.json` | which clips were approved, with the adjusted start/end and the chosen formats and subtitle preset (only `producer`, not the preview) |
| `setup.json` (+ `setup_refined.json`), `sync.json` | the cameras, their clips, offsets, CFR copies, excluded clips, the reference audio source |
| `cuts.json` | which angle is on screen at each moment (optional: without it, one camera for the whole clip, as `subtitle-preview`) |
| `captions.json` | the subtitle cards (optional: without it, no subtitles, with a `warning`) |
| `episodes/<ep>.toml` | `crop_x` per source, the subtitle preset, the speakers' cameras |
| `studio.toml` | `[formats] shorts`, `[extras] loudness_lufs`, the encoding settings (§7) |
The original footage is read from the episode folder (or the CFR copies in `media/`), never modified.

## 2. Outputs
| Path | Written by | Contents |
|---|---|---|
| `work/<job>/shorts/previews/short_XX_<format>.mp4` | preview | low resolution, for the approval card |
| `work/<job>/shorts/short_XX.ass` | producer | the subtitles of the short, per format if the formats differ in size (`short_XX_<format>.ass`) |
| `work/<job>/shorts/short_XX_audio.wav` | producer | the short's sound at full quality, before loudness (intermediate, deleted at the end unless `--keep`) |
| `work/<job>/shorts/renders.json` | producer | per short × format: the shot list, the input hash, the loudness measured before/after, the fonts libass used, the warnings |
| `out/shorts/short_XX_<format>.mp4` | producer | the deliverable (`<format>` written `9x16`, `4x5`, `1x1`) |
`XX` = the clip's number in `shorts.json` (01, 02, …), stable across reruns: a rejected clip leaves a gap in the numbering instead of renumbering the rest. `short_XX.json` (texts) belongs to the copywriter.

## 3. Formats
| Format | Final | Preview |
|---|---|---|
| `9:16` | 1080×1920 | 540×960 |
| `4:5` | 1080×1350 | 540×676 |
| `1:1` | 1080×1080 | 540×540 |
The same table as `studio subtitle-preview`, one place in code. The formats come from the approval (else `[formats] shorts`); an unknown format is refused before the job starts.

## 4. The shot list (pure function)
Before any FFmpeg, each short becomes a list of **shots**: `{source, clip path, clip_start, timeline_start, timeline_end, crop}`. Rendering only executes that list; everything that is decided is decided here and tested without media.
1. The interval `[start, end)` of the short, **snapped to frames** of the timeline (`frame_duration` from `cuts.json`; `Fraction`, never float).
2. **Angles**: the cuts of `cuts.json` that overlap the interval, cut to it. A cut with `angle = null` (no camera has image) → a black shot of the format's size, with a `warning`. Without `cuts.json`: a single shot, chosen as in `subtitle-preview` (`camera_order`: the wides, then the rest).
3. **Minimum shot**: a piece shorter than `producer.min_shot` (default 0.5 s, as a config value) at the edge of the short is merged into its neighbor (a cut 3 frames after the start looks like a glitch in a short).
4. **Clips**: for each shot, the clip of that source that covers it (offsets from `sync.json`, CFR copy if there is one, excluded clips skipped). A shot that crosses the end of a split file is split into two shots, one per file. A piece no clip covers → another camera that covers it (in `camera_order`), else black; a `warning` either way.
5. **Crop (static)**: a rectangle of the format's aspect, as tall as the source allows, horizontal position from `crop_x` of that source in the episode file, else the center. `crop_x`: **−1 = left edge, 0 = center, 1 = right edge** (the crop touches that edge; values outside are clamped, with a `warning`). Rotation from ffprobe (`rotation`) applied before the crop, so phone clips come out the right way.
6. With vision (milestone 6) the static crop becomes a crop track per shot, and split screen / punch-in become extra shot kinds. The rendering of §6 takes them as they come; nothing above changes.

## 5. Sound
`audio.wav` is mono 16 kHz, for analysis — **not for a deliverable**. The short's sound is built again, at full quality, only for its interval:
- **Reference from a camera / a recorder** (`setup.json` `reference_audio` is one source): decode that source's audio over the interval from the original file(s), at its own sample rate (48 kHz usually), channels as they are (a stereo pair stays stereo, a mono camera mic becomes centered mono), with the same offset as in `sync.json`.
- **Separate microphones** (mixdown): the same tracks and the same gains as `ingest` uses for `audio.wav`, but at 48 kHz; the mixdown function is shared, only the rate differs, so the short sounds like what the analysis heard.
- The sound follows the **reference**, not the camera on screen: the voice doesn't change color on every cut.
- A gap in the reference source over the interval → silence there, with a `warning`.
- **Loudness**: two passes of `loudnorm` (measure, then apply with the measured values, `linear=true`) to `[extras] loudness_lufs` (−14 LUFS) and a true peak of −1 dBTP; the measured values before and after go in `renders.json`. A clip whose measured loudness is far below (e.g. > 20 LU) gets a `warning` (probably the wrong source or a muted mic).
- Preview: the same sound, one pass of `loudnorm`, AAC at a lower bitrate.

## 6. Rendering (FFmpeg, only through `media.py`)
- One FFmpeg run per short × format: each shot an input with `-ss` before `-i` (fast seek) and `-t`, then `trim`/`setpts` → crop → scale → `setsar=1` per shot, `concat` of the shots, then `subtitles=…:fontsdir=…` on the result, mapped with the prepared sound.
- Output frame rate = the timeline's (`frame_duration` of `cuts.json`); a source at another fps is converted with `fps=` in its shot (no CFR assumptions on the originals: VFR sources already have CFR copies).
- The `.ass` = `build_ass(cards, start, end, preset, width, height)` for the final interval and the format's size; written next to the render (`work/<job>/shorts/`), then burned in.
- Before rendering, `presets.font_files` (no font → `FONT_MISSING`); after, `media.font_choices` on the log (a system font → `warning`), as in `subtitle-preview`.
- Atomic: render to `*.tmp.mp4`, then rename. A failed short stops only that short (the error goes in `renders.json` and `report.md`, the others continue); a missing FFmpeg or FFmpeg without libass stops the job (a missing required tool, as everywhere).
- 4K decoding: VideoToolbox on the Mac when available (`-hwaccel videotoolbox`), software otherwise; the choice is in the log (`docs/PERFORMANCE.md`).

## 7. Encoding
| | Final | Preview |
|---|---|---|
| Video | H.264 High, `yuv420p`, CRF 18, preset `medium` | H.264, CRF 28, preset `veryfast` |
| Audio | AAC 48 kHz, 192 kb/s | AAC 48 kHz, 96 kb/s |
| Container | MP4, `+faststart` | MP4, `+faststart` |
Settings in `[producer]` of `studio.toml`, with these defaults. The per-platform values come later from the platform profiles (`docs/PLATFORM_EXPORT.md`).

## 8. Preview mode (`producer_preview`)
- For every proposed clip in `shorts.json`, **before approval**, at preview size, only the first format (the approval card shows one).
- Subtitles included (the user judges the clip with them), so the `.ass` is generated here too, but in a preview folder: the final `.ass` is made after approval with the approved interval and preset.
- Previews are cheap and get deleted when the clip is rejected (`docs/PERFORMANCE.md` §3).

## 9. Cache and reruns
- Per short × format, a hash of what makes the render: the shot list, the interval, the preset (and its file), the cards in the interval, the fonts, the encoding settings, the sources' sizes and times. Same hash and the file exists → skipped.
- Changing one short (its start, its preset) re-renders only that short; changing the loudness target re-renders all.
- `--force` renders everything again.

## 10. Events, warnings, report
- `task_started` / `progress` per short (`„Short 3/6, 9:16”`), `handoff` to `editor` (and the copywriter in parallel).
- Warnings (Romanian, short): black piece without a camera, a camera replaced, no subtitles, a font replaced, low loudness, a short that failed.
- `report.md`: per short: the duration, the formats rendered, the cameras used, the loudness, the warnings.

## 11. Decided
- **`crop_x`**: −1 = left edge, 0 = center, 1 = right edge (§4).
- **Manual clips without the clipper**: given in `episodes/<ep>.toml`, so the producer works without an LLM key:
  ```toml
  [[shorts]]
  start = "12:30"          # on the reference timeline; "m:ss", "h:mm:ss" or seconds
  end = "13:15"
  title = "Despre montaj"  # optional
  ```
  The clipper step turns them into `shorts.json` with `source = "manual"`, snapped to word boundaries (a start inside a word moves to the word's start, an end to the word's end), checked against `[shorts] min_seconds` / `max_seconds` with a `warning` (not a refusal: the user asked for it). With manual clips the LLM is not called; with an LLM key and no manual clips, the clipper proposes as planned. Both together: the manual ones are kept and the LLM adds up to `max_count`.
- **`min_shot`** in a short: `producer.min_shot = 0.5` seconds, converted to frames of the timeline.
- **The preview** renders only the first format.

## 12. Tests
Fast (pure functions, no media):
- the shot list: an interval over 3 cuts → 3 shots on frame boundaries; a short piece at the edge merged; `angle = null` → black; a cut crossing a split file → 2 shots; a missing clip → another camera / black, with the warning
- the static crop for each format from 16:9 and 9:16 sources, `crop_x` −1/0/1 inside the frame, rotation applied first
- the numbering stays stable when a clip is rejected; the output names
- the render hash changes with each input that matters, and only with those
- the FFmpeg command built from a shot list (the filter graph as text), without running it
Media (`-m media`, synthetic fixtures from `fixture-maker`, nothing from `samples/`):
- a short over 2 cameras: the size and the duration (±1 frame) per format, the cut at the expected frame (a known color per camera)
- the sound: 48 kHz, the integrated loudness within ±1 LU of the target, no sound jump at the camera cut
- the subtitles: the subtitle area of a frame with a card differs from the same frame without subtitles
- a split camera: the short over the file boundary has no gap or repeated frame
