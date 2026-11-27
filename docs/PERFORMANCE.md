# PERFORMANCE — efficiency rules

The tool runs on laptops without CUDA (an M1 with 8 GB, a ThinkPad with 16 GB), on 4K footage of 1–3 hours. These rules apply to every step, existing and new. A step that breaks one needs a reason written next to it.

## 1. Decode once, analyse small
- The originals are **read-only** and never re-encoded for analysis. Analysis works on small derived versions:
  - audio: one decode into `audio.wav` (mono 16 kHz) for transcription, speakers and audio scores; a music analysis that needs more makes its own derived file once (`docs/MUSIC_LIVE.md`);
  - video: frames decoded through a pipe at low resolution (≤ 720p) and a low sampling rate (`vision.sample_fps`), never written to disk as images.
- CFR copies only for VFR sources (`docs/SETUP_DETECTION.md`), never "just in case".
- FFmpeg: seek before the input (`-ss` before `-i`) for pieces; stream copy (`-c copy`) where nothing changes; hardware decoding (VideoToolbox on the Mac) when available, with a software fallback.

## 2. Never do the same work twice
- A step is skipped when its outputs are newer than its inputs (`--force` to redo).
- **Heavy results are cached by the content of their real inputs** (as the transcript by the content of `audio.wav` + model + glossary), not by the job, so rerunning an earlier step doesn't redo them.
- Caches live in `work/<job>/cache/` and can travel between computers (README: transcribe on another machine).
- LLM answers are cached by the hash of the request (prompt + model + input); a rerun with the same input makes no call.

## 3. Render only what is approved
- Before approval: only **low-resolution previews** (`shorts/previews/`).
- The final render at full resolution **only for the approved clips**, and only for the chosen formats/platforms.
- A change to one short re-renders only that short.

## 4. Memory and models
- Load a model **once per step**, not once per file; release it at the end of the step.
- CPU int8 (or MLX / Apple backends on the Mac) — never assume CUDA.
- Audio in windows when a full episode would not fit comfortably in memory; a 2 h mono 16 kHz float32 signal is ~460 MB, so long analyses work per window.
- Never load all the frames of a video; iterate.
- On the 8 GB M1, one heavy model at a time; steps with models are not run in parallel.

## 5. Parallelism
- Independent, light work (ffprobe on many files, per-clip sync, per-short renders) may run in parallel, limited to `min(cores − 1, a config value)`.
- Steps with models or 4K encoding run one at a time.

## 6. Disk
- Big files only under `work/` (which may be a link to an external disk); nothing big in the repo or in temporary system folders.
- Intermediate files that are cheap to make again (previews of rejected clips, temporary pieces) are deleted at the end of the step; caches of heavy steps are kept.
- Writes are atomic (`*.tmp` → `rename`).

## 7. LLM
- The LLM receives **text only**, as short as the task allows (numbered transcript windows, not the whole JSON).
- One call per task where possible, not one per item; prompt caching for the fixed part of the prompt.
- Cost per episode: cents (`docs/SPEC.md`).

## 8. Measure, don't guess
- Each step emits its duration (in the events); `report.md` shows the time per step.
- An optimization comes with a before/after measurement on a real episode (or a synthetic one of known length).
- The fast tests stay fast: `pytest -m "not slow and not media"` in a few seconds; anything that decodes media is `-m media`, anything with a model is `-m slow`.

## 9. Targets (to be measured and updated)
| Work | Target on the M1 |
|---|---|
| `setup` + `ingest` (sync) on a 60 min episode, 3 cameras | a few minutes |
| transcription (WhisperX large-v3, int8) | about the episode's length (measured: ~1× real time) |
| everything after transcription, without vision, up to previews | under 10 minutes |
| a 60 s short rendered in one format | under a minute |
| first clips after a show (`docs/MUSIC_LIVE.md` §2) | a few minutes |
