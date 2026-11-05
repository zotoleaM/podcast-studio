# SETUP_DETECTION — any filming setup, with clear limits

Principle: the pipeline **does not assume** a particular setup. `reception` (Ana) takes inventory of what exists, chooses the strategy, and each following step reads `setup.json` and adapts. When something can't be done, this is stated clearly (event + `report.md`), not guessed silently.

## 1. Inventory (`pipeline/setup.py`)
For each file in the episode folder, with `ffprobe`:
- type: video / audio; codec, duration, fps (rational), resolution, orientation (rotate/side data), number of audio channels, sample rate
- **VFR**: `r_frame_rate` ≠ `avg_frame_rate` or irregular timestamps on a sample of frames
- **timecode** (tag `timecode` from stream/format), `creation_time`, device model (tags `com.apple.quicktime.model`, `make`, etc.)

### Grouping into sources
- **Cameras with split files** (4 GB / 12–30 min limit on many cameras, GoPro "chapters"): files with the same device/prefix and consecutive `creation_time` + duration form **a single source**, with several clips. Each clip is synced individually (this tolerates small gaps between files).
- **External audio**: WAV/AIFF/MP3 files without video. A multichannel WAV = several tracks (one per channel).
- What can't be grouped reliably → question (see §5), not a guess.
- `episode.toml` can override anything: grouping, roles, mappings, offsets.

## 2. Classification on two axes

### Audio axis → how we find out who is speaking
| Mode | When | Strategy |
|---|---|---|
| `PER_MIC` | one track per speaker (separate files or channels) | per-track energy + bleed filtering (§3) — the most accurate |
| `HYBRID` | only some speakers have a microphone | tracks where they exist + diarization on the mix for the rest |
| `MIX` | a single audio (camera or external recorder) | diarization (WhisperX/pyannote) + visual confirmation if faces are visible |

`audio_mode` is provisional in `setup`: it is detected from the files (number of tracks/channels), then confirmed from `episode.toml` or through a question (which track belongs to whom) and refined after diarization (`setup_refined.json`, §7).

**Reference audio** (for transcription, sync and the sound in the FCPXML): mixdown from microphones > external recorder > camera (configurable). The chosen sound is the one used in all projects.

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
- **A** = `PER_MIC` (+ any video) · **B** = `MIX` + `DEDICATED`/`PARTIAL` · **C** = `MIX` + `WIDE_ONLY` · **D** = `SINGLE`

## 3. Speaker detection from microphones (`pipeline/mics.py`)
- RMS on 50 ms windows per track, in dB; per-track noise threshold = 10th percentile.
- A track is "active" if: > noise + `mics.activity_db` (default 10 dB) **and** > the other tracks by `mics.bleed_margin_db` (default 6 dB) — this eliminates voice that "leaks" into the neighboring microphone.
- Hysteresis + `min_turn` to avoid flicker; two tracks active at the same time = real overlap.
- Result: the same format as diarization (`speakers.json`), so the rest of the pipeline doesn't know the difference.

## 4. Sync
- Order of preference: **common timecode** (only if all sources have TC and the difference between them is plausible) → **audio** (cross-correlation on each clip against the reference audio) → **manual offset** from `episode.toml`.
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
| Camera that stops earlier / gap between files | doesn't cut on an angle without image at that moment | the intervals without coverage |
| Faces not visible (from behind, profile, low light) | disables vision for that camera | the camera and the reason |
| `WIDE_ONLY` on a 1080p source | virtual crop allowed only up to `vision.max_upscale` (default 1.2×) | recommends 4K for crop |
| > `diarize.max_reliable_speakers` (default 4) speakers on `MIX` | continues, but with reduced confidence | recommends separate microphones |
| VFR | CFR copy | which files and how much space they take |
| Drift over 1 frame | continues | the drift value per camera |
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
{"method": "audio", "offsets": {"cam_a/cam_a.mp4": "1234/30000s"}, "drift_frames": {"cam_a": 0}}
```
`diarize` writes the refined modes in `setup_refined.json`, and `JobContext` applies them over `setup.json`. `setup.json` is not rewritten, so the steps before `diarize` don't become stale.
Pydantic model in `models.py`; every step checks `capabilities` before attempting something.

## 8. The test matrix
Generated synthetically by the `fixture-maker` subagent (`backend/tests/fixtures/make_fixtures.py`, FFmpeg `lavfi`): `testsrc2` video with labels, audio with "speakers" = distinct signals with a known speech schedule, −20 dB bleed between microphones.
- cameras: 1 / 2 / 3
- audio: mix on camera / external recorder / per-microphone files / multichannel WAV
- speakers: 1 / 2 / 3
- special cases: split files, camera stopped earlier, camera without audio, VFR clip, offset of a few seconds, artificial drift
In tests, diarization and vision are replaced with mocks that return the ground truth, so that the matrix runs in a few seconds. Real model tests run separately (`pytest -m slow`) on a fragment from `samples/`.
