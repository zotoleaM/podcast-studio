# SETUP_DETECTION — any filming setup, with clear limits

Principle: the pipeline **does not assume** a particular setup. `reception` (Ana) takes inventory of what exists, chooses the strategy, and each following step reads `setup.json` and adapts. When something can't be done, this is stated clearly (event + `report.md`), not guessed silently.

## 1. Inventory (`pipeline/setup.py`)
For each file in the episode folder, with `ffprobe`:
- type: video / audio; codec, duration, fps (rational), resolution, orientation (rotate/side data), number of audio channels, sample rate
- **VFR**: decided by irregular timestamps on a sample of frames (start and middle of the clip). `r_frame_rate` ≠ `avg_frame_rate` alone doesn't count: the two also differ on regular files, and a false alarm means hours of transcoding 4K for nothing.
- **Stereo**: the two channels are compared on a sample. Dual mono or a silent side is one sound; clearly different channels trigger a question (§5). With `--yes`, a camera stays one mix and an external file becomes tracks.
- **timecode** (tag `timecode` from stream/format), `creation_time`, device model (tags `com.apple.quicktime.model`, `make`, etc.)

### Grouping into sources
- **Cameras with split files** (4 GB / 12–30 min limit on many cameras, GoPro "chapters"): files with the same device/prefix and consecutive `creation_time` + duration form **a single source** (the prefix is read per camera family: GoPro by recording number, DJI `DJI_<date-time>_<counter>_<lens>` without the date, which changes per file, and ignoring a copy suffix like `-004`), with several clips. Each clip is synced individually (this tolerates small gaps between files).
- **External audio**: WAV/AIFF/MP3 files without video. A multichannel WAV = several tracks (one per channel).
- What can't be grouped reliably → question (see §5), not a guess.
- `episode.toml` can override anything: grouping, roles, mappings, offsets. In these documents that name means the episode's settings: `episodes/<ep>.toml` in the repo, where `<ep>` is the folder's name, or else `episode.toml` in the folder. The file in the repo wins as a whole, with a warning if both exist, because the original footage stays untouched. A change to either reruns the steps that read the source.

## 2. Classification on two axes

### Audio axis → how we find out who is speaking
| Mode | When | Strategy |
|---|---|---|
| `PER_MIC` | one track per speaker (separate files or channels) | per-track energy + bleed filtering (§3) — the most accurate |
| `HYBRID` | only some speakers have a microphone | tracks where they exist + diarization on the mix for the rest |
| `MIX` | a single audio (camera or external recorder) | diarization (WhisperX/pyannote) + visual confirmation if faces are visible |

`audio_mode` is provisional in `setup`: it is detected from the files (number of tracks/channels), then confirmed from `episode.toml` or through a question (which track belongs to whom) and refined after diarization (`setup_refined.json`, §7).

**Reference audio** (for transcription, sync and the sound in the FCPXML): mixdown from microphones > external recorder > the best-sounding camera. One sound is used for the whole episode and in all projects, with no change of source along the way. `reference_audio` in `episode.toml` overrides the choice, then `setup.reference_audio` in `studio.toml`. Exception for `HYBRID`: microphones miss whoever has none, so the reference is a recorder or a camera, if one exists that isn't itself holding the microphones (recorder first, otherwise the best-sounding of those cameras); the microphones stay for speaker detection (§3). With only microphones it stays a mixdown and warns (`HYBRID_REFERENCE`), since whoever has no microphone is heard only as bleed.

**Among several cameras** (`pipeline/audio_quality.py`), `setup` decodes each camera's sound and measures it on 50 ms windows; the code is deterministic, the weights and limits are constants there:
| Measure | How | Worth 0 → 1 | Weight |
|---|---|---|---|
| Signal/noise | 95th minus 10th percentile of the level | 10 → 40 dB | 0.35 |
| Clipping | samples at ≥ 95 % of full scale | 0.5 → 0 % | 0.30 |
| Balance between speakers | spread (90th minus 10th percentile) of the speech level between seconds, for seconds at least 12 dB above the noise | 20 → 8 dB | 0.35 |

The score is that weighted sum multiplied by **coverage**: the camera's duration against the longest one, where a real gap between its files halves it and several files without a visible gap take 10 % off, because the timing between files is uncertain (`creation_time` marks either the start or the end of a file, so it can hide a few seconds). It multiplies because the sound is used for the whole episode: where a camera wasn't recording there is nothing to hear.

Balance is an estimate, since nobody knows yet who speaks when: a camera next to one speaker shows up as large jumps in level. Top two within `setup.reference_close_margin` (default 0.05) → question (`setup.reference_audio`); with `--yes`, the highest score. A camera that can't be decoded gets a `REFERENCE_UNMEASURED` warning and stays out of the comparison. The scores and the reason are in `setup.json` (`reference_choice`) and in `report.md`.

### Video axis → how we choose the shots
| Mode | When | Strategy |
|---|---|---|
| `DEDICATED` | each speaker has a camera that shows them | cut on the speaker's camera; wide for pauses/overlaps |
| `PARTIAL` | wide + cameras for only some speakers | dedicated where it exists, virtual crop from the wide for the others |
| `WIDE_ONLY` | one camera shows all speakers | **virtual angles**: crop on each speaker's face from the wide |
| `SINGLE` | one speaker, one camera | no shot changes; only jump-cut, punch-in, subtitles, shorts |

What each camera shows (wide / one person / two), and therefore `video_mode`, comes from `episode.toml` or from a question until milestone 6. From milestone 6, `setup` determines it from a short face sampling (`docs/VISION.md` §1), before the full `vision` step; without vision installed → still from `episode.toml` or a question.

The same principle applies to `SINGLE`, which also depends on the number of speakers: it is provisional from the files (one camera), confirmed from `episode.toml` or through a question, and refined after diarization.

### Abbreviations for the report and UI
- **A** = `PER_MIC` (+ any video except `SINGLE`) · **B** = `MIX` or `HYBRID` + `DEDICATED`/`PARTIAL` · **C** = `MIX` or `HYBRID` + `WIDE_ONLY` · **D** = `SINGLE` (even with its own microphone)

## 3. Speaker detection from microphones (`pipeline/mics.py`)
- RMS on 50 ms windows per track, in dB; per-track noise threshold = 10th percentile.
- A track is "active" if all of these hold:
  - it is > noise + `mics.activity_db` (default 10 dB);
  - it is at most `mics.bleed_margin_db` (default 6 dB) **below the loudest track** — this eliminates voice that "leaks" into the neighboring microphone, while two people at similar levels both stay active;
  - it is at most `mics.own_voice_margin_db` (default 15 dB) below its owner's usual level (95th percentile of the track's active windows) — in `HYBRID`, the voice of someone without a microphone is the loudest thing on the track, so only its level gives it away.
- Time-based hysteresis: a pause up to `mics.hold_ms` (300 ms) doesn't end a turn; sounds under `mics.min_turn_ms` (250 ms) aren't turns. This is not `edit.min_turn`: short answers stay in `speakers.json`, `plan_cuts` decides about the camera, and `studio tune` can try other values on saved files. Two tracks active at the same time = real overlap.
- A track has no data before it starts or after it stops: that time doesn't count towards its noise threshold, and a hole of at least 2 s gets a warning.
- Result: the same format as diarization (`speakers.json`), so the rest of the pipeline doesn't know the difference.
- Limits: a second voice more than the bleed margin below the first is treated as bleed, and on a microphone whose owner never speaks, the voice of someone without a microphone can pass as the owner's.

**Combining with diarization (`HYBRID`, `pipeline/diarize.py`):** microphones are the more accurate, so a diarization label that is mostly a microphone's owner (≥ 50 % of its time) is replaced by that microphone, except where the microphone wasn't recording. The other labels belong to the speakers without a microphone; if that isn't clear, a `mapping` question shows when the voice speaks. Diarized turns have confidence 0.7, or 0.4 with more than `diarize.max_reliable_speakers` voices, which is below `edit.confidence_min`; microphone turns are fully trusted. What really synced decides: a microphone that didn't sync counts as missing, with a warning, and the refined `audio_mode` says so.

## 4. Sync
- Order of preference: **common timecode** (only if all sources have TC and the difference between them is plausible) → **audio** (cross-correlation on each clip against the reference audio) → **manual offset** from `episode.toml`. An `offset_seconds` in `episode.toml` overrides the others for its source: it is where the camera starts relative to the start of the reference audio.
- **Timecode is checked against the sound**: where a clip has audio, a difference over 1 frame means the audio wins, with a warning. Two cameras in "record run" both start near 00:00:00:00, which looks plausible and is false.
- **Audio matching** has two stages: the envelope of the whole clip finds the rough position, short waveform windows near both ends fix the exact sample. A match needs a clear envelope peak or a strong waveform correlation; otherwise the clip is excluded with a warning rather than placed by a guess. A match whose two ends disagree by more than 0.5 % of the clip's length (`MAX_DRIFT_RATIO` in `pipeline/sync.py`) is rejected the same way: real clocks drift by tens of parts per million, so that much is a false match (ep02: a file that didn't overlap the reference "matched" 127 s off, with 0.7 %).
- **Timeline**: an offset is the position of the clip's first frame on the reference timeline, whose zero is the start of `audio.wav`. It is negative if the clip started earlier. Separate microphones are first aligned to the longest one, then mixed. **A reference in several files**: nothing on the timeline can check the reference against itself, and `creation_time` only places a file within a couple of seconds, so each join is measured on another source's sound: the last 60 s of one file and the first 60 s of the next are both found in that source, and on so short a stretch its own drift doesn't matter (ep02's DJI: the second file starts 0.24 s after the first ends, `creation_time` said back to back). Where no source hears a join, `creation_time` stays, with a warning that the position is approximate; with no other source at all there is nothing to be out of sync with, so nothing is said.
- **Drift**: the offset is measured at the beginning and at the end of each long clip; difference > 1 frame → warning with the measured value (FCP doesn't correct drift in a multicam; recommendation: cameras on the same sample rate or shorter clips).
- **VFR**: a CFR copy is made in `work/<job>/media/` (H.264, CRF 18, same nominal fps) and the FCPXML uses that one. It is reported.
- **Different fps between cameras**: the project uses the fps of the reference camera; FCP conforms the others. Warning if the difference is large (e.g. 25 vs 30).
- **Result:** the method, the offsets and the drift are only in `sync.json` (§7), written by `ingest`; `setup.json` doesn't contain them.

## 5. Questions and confirmations
When something is ambiguous, the pipeline doesn't guess:
- it emits `approval_requested` with type `setup` or `mapping` and the possible options;
- in the office: Ana/Cristi come to your desk with a card („Am găsit 3 camere, 2 microfoane. Camera 2 îl arată pe Mihai?” ("I found 3 cameras, 2 microphones. Does camera 2 show Mihai?"));
- without the office: a question in the terminal (`studio` CLI); with `--yes`: the highest-confidence option is chosen and noted in the report.
The answers are saved in `work/<job>/answers.json` and can be copied into `episode.toml` for next time.

## 6. Limits and behavior (all appear in `report.md`)
| Situation | What it does | What it tells you |
|---|---|---|
| Low confidence on an interval (similar voices, a lot of talking over, unclear faces) | puts WIDE + „verifică” ("check") marker in the FCPXML | % of the episode with low confidence |
| Camera without audio and without timecode | excludes it, unless you gave `offset_seconds` | which camera and how to fix it |
| Camera that stops earlier / gap between files | doesn't cut on an angle without image at that moment | the intervals without coverage (all gaps from 0.5 s are in `sync.json`; a warning from 2 s, or from 30 s at the start, since cameras never start together) |
| A clip whose sound doesn't match the reference | excludes it (`sync.json`), `setup.json` and the modes stay as they were | which clip and how to fix it |
| Faces not visible (from behind, profile, low light) | disables vision for that camera | the camera and the reason |
| `WIDE_ONLY` or `PARTIAL` on a wide under 4K | virtual crop allowed only up to `vision.max_upscale` (default 1.2×) | recommends 4K for crop |
| `WIDE_ONLY` or `PARTIAL` without the vision extra | no virtual angles | says to install it |
| > `diarize.max_reliable_speakers` (default 4) speakers on `MIX` | continues, but with reduced confidence | recommends separate microphones |
| VFR | CFR copy | which files and how much space they take |
| Drift over 1 frame | continues | the drift value per camera |
| A file ffprobe can't read | continues without it | the file and the whole error |
| ffprobe or FFmpeg missing or not starting | **stops the job**: without them every file would look unreadable | the tool's real error (partial report) |
| A single speaker detected, but several cameras | cuts only for variation (wide ↔ close at `max_closeup`) | — |

## 7. `setup.json` and `sync.json` (summary)
`setup.json`:
```json
{
  "audio_mode": "MIX", "video_mode": "DEDICATED", "label": "B",
  "reference_audio": "cam_wide",
  "sources": [
    {"id": "cam_wide", "kind": "camera", "clips": ["C0001.MP4", "C0002.MP4"], "fps": "30000/1001",
     "width": 3840, "height": 2160, "has_audio": true, "vfr": false, "timecode": null, "shows": ["host", "guest"]},
    {"id": "cam_a", "kind": "camera", "clips": ["cam_a.mp4"], "shows": ["guest"]}
  ],
  "speakers": [{"id": "host", "name": "Mihai", "mic": null}, {"id": "guest", "name": "Invitat", "mic": null}],
  "warnings": [{"code": "LOW_RES_WIDE_CROP", "message": "..."}],
  "capabilities": {"switching": true, "virtual_angles": false, "vision": true, "split_screen": true}
}
```
`sync.json`:
```json
{
  "method": "audio",
  "offsets": {"cam_wide/C0001.MP4": "0s", "cam_a/cam_a.mp4": "1234/8000s"},
  "clip_methods": {"cam_wide/C0001.MP4": "reference", "cam_a/cam_a.mp4": "audio"},
  "drift_frames": {"cam_wide": 0, "cam_a": 0},
  "excluded": {},
  "coverage_gaps": {"cam_a": [{"start": "60s", "end": "63s"}]},
  "cfr_copies": {}
}
```
`method` is the one used by the clips that were really synced (`audio`, then `timecode`, then `manual`), or `null` if there was nothing to sync; `clip_methods` has each clip's own. Offsets are exact measurements in samples, not frame-aligned: the FCPXML step snaps them. Per-file details (duration, channels, audio lead) are in `inventory.json`.
`diarize` writes the refined modes and `capabilities` in `setup_refined.json` (only what changed), and `JobContext` applies them over `setup.json`. Capabilities are recalculated with the same rule as in `setup`, from the cameras that really synced and the speakers really heard (`split_screen` needs two voices); `vision` isn't reconsidered. A change gets a warning. `setup.json` is not rewritten, so the steps before `diarize` don't become stale.
Pydantic model in `models.py`; every step checks `capabilities` before attempting something.

## 8. The test matrix
Generated synthetically by the `fixture-maker` subagent (`backend/tests/fixtures/make_fixtures.py`, FFmpeg `lavfi`): `testsrc2` video with labels, audio with "speakers" = distinct signals with a known speech schedule, −20 dB bleed between microphones.
- cameras: 1 / 2 / 3
- audio: mix on camera / external recorder / per-microphone files / multichannel WAV
- speakers: 1 / 2 / 3
- special cases: split files (also a split reference whose join `creation_time` hides), camera stopped earlier, camera without audio, VFR clip, offset of a few seconds, artificial drift
In tests, diarization and vision are replaced with mocks that return the ground truth, so that the matrix runs in a few seconds. Real model tests run separately (`pytest -m slow`) on a fragment from `samples/`.
