# ARCHITECTURE

## Repo structure
```
podcast-studio/
├── CLAUDE.md
├── README.md
├── config/
│   ├── studio.example.toml      # copy to studio.toml
│   ├── episode.example.toml     # model for episodes/<ep>.toml
│   └── analytics_template.csv
├── presets/subtitles/           # subtitle styles (*.toml)
├── assets/fonts/                # free fonts for ASS, flat (libass); licenses/ + CREDITS.md
├── docs/
├── samples/                     # my footage (in .gitignore, read-only for Claude)
├── work/                        # intermediate output per job (in .gitignore)
├── backend/
│   ├── pyproject.toml
│   ├── src/studio/
│   │   ├── cli.py               # typer: init / run / step / status / replay / approve / evaluate / tune / analytics / search
│   │   ├── config.py            # studio.toml + episodes/<ep>.toml + answers.json
│   │   ├── models.py            # pydantic models for all JSONs
│   │   ├── presets.py           # subtitle presets: loading, choice, colors for ASS and FCP
│   │   ├── text.py              # Romanian text: diacritics, punctuation, fillers (subtitles and markers)
│   │   ├── events.py            # Event, emit(), sinks (JSONL, SQLite, WebSocket)
│   │   ├── approvals.py         # approval requests: terminal / server / --yes
│   │   ├── orchestrator.py      # step order, cache, capabilities (retry deferred, see "The Step class")
│   │   ├── fsutil.py            # atomic writes
│   │   ├── store.py             # SQLite: jobs, events, approvals, eval, analytics, FTS5
│   │   ├── server.py            # FastAPI: REST + /ws
│   │   ├── llm.py               # Anthropic wrapper, JSON validated with pydantic
│   │   ├── media.py             # ffprobe/ffmpeg helpers, frame decoding through a pipe
│   │   ├── timeutil.py          # Fraction, snap_to_frame, "N/Ds" conversions
│   │   ├── subtitle_preview.py  # `studio subtitle-preview`: a preset burned into a few seconds
│   │   └── pipeline/
│   │       ├── base.py          # the Step class
│   │       ├── setup.py         # reception agent: inventory + classification (SETUP_DETECTION)
│   │       ├── ingest.py        # reception agent: CFR, reference audio, sync
│   │       ├── sync.py          # sync math: alignment, drift, timecode, coverage (pure functions)
│   │       ├── transcribe.py    # transcriber agent
│   │       ├── diarize.py       # diarizer agent: chooses mics.py or diarization; refines the provisional modes
│   │       ├── mics.py          # speaker detection from separate tracks (pure functions)
│   │       ├── vision/
│   │       │   ├── backends.py  # FaceBackend: AppleVision, MediaPipe
│   │       │   ├── faces.py     # detection + IoU tracker
│   │       │   ├── lips.py      # lip activity
│   │       │   ├── mapping.py   # speaker → camera/track, diarization confirmation
│   │       │   └── tracking.py  # smoothing, vertical crop, virtual angles
│   │       ├── captions.py      # captioner agent: captions.json + .srt
│   │       ├── ass.py           # ASS export (pure function)
│   │       ├── edit_rules.py    # cuts, punch-in, split, jump-cut, markers (pure functions)
│   │       ├── fcpxml.py        # FCPXML generation (pure functions + write)
│   │       ├── editor.py        # editor agent: main (cuts, markers) + shorts (punch-ins, chapters, final FCPXML)
│   │       ├── clipper.py       # clipper agent (LLM)
│   │       ├── producer.py      # producer agent (previews before approval, .ass after approval, FFmpeg)
│   │       ├── copywriter.py    # copywriter agent (LLM; chapters aligned in code)
│   │       ├── thumbnails.py
│   │       └── report.py        # manager agent
│   │   └── analysis/
│   │       ├── evaluate.py      # analyst agent: comparison with the final FCPXML
│   │       ├── tune.py          # parameter tuning
│   │       ├── analytics.py     # CSV import + examples for clipper
│   │       └── archive.py       # FTS5 index + search
│   └── tests/
│       ├── fixtures/            # make_fixtures.py, FCPXML references, faces.json, small transcripts
│       └── test_*.py
└── office/                      # Vite + React + R3F
```

## The Step class
```python
class Step(Protocol):
    name: str            # "setup", "ingest", "transcribe", ...
    agent: AgentId
    requires: list[str]  # files in work/<job>/
    produces: list[str]
    reads_source: bool = False   # the files in the episode folder also count as inputs for the cache
    disabled_reason: str = ""    # goes into the `log` event when enabled() is False
    # setup is None before the first step has written setup.json
    def enabled(self, setup: Setup | None) -> bool: ...   # e.g. vision only if capabilities.vision
    def run(self, ctx: JobContext) -> None: ...
```
- `JobContext`: `job_id`, `work_dir`, `source`, `episode`, `config`, `setup` (after the first step; `setup.json` with `setup_refined.json` applied over it, once that exists), `emit`, `ask` (approval request).
- The orchestrator skips a step if its outputs are newer than its inputs (or with `--force`), and steps with `enabled() == False` (with a `log` event explaining why).
- A step that fails stops the job: `error` event, traceback in `work/<job>/error.log`, a partial `out/report.md` (what worked, where it stopped, the error), non-zero exit code.
- **Retry is deferred** until a real step needs it: no step can fail transiently yet, and its behavior isn't specified. Until then the orchestrator does not retry.
- Atomic write: `*.tmp` → `rename` (`fsutil.py`).

## The files in `work/<job_id>/`
| File | Written by | Contents |
|---|---|---|
| `job.json` | cli | job id and its episode folder; a job stays bound to one folder, so the cache can't serve another folder's results |
| `events.jsonl` | events | every event of the job, across reruns |
| `error.log` | orchestrator | tracebacks of failed steps |
| `inventory.json` | setup | every media file as ffprobe sees it, plus the unreadable ones |
| `setup.json` | setup | sources, modes (`audio_mode` and `SINGLE` provisional until confirmed and refined, `docs/SETUP_DETECTION.md` §2), capabilities, warnings |
| `setup_refined.json` | diarize | modes and capabilities refined after diarization, applied over `setup.json` by `JobContext` |
| `answers.json` | approvals | my answers to questions (reusable in `episode.toml`) |
| `media/` | ingest | CFR copies (only for VFR sources) |
| `audio.wav` | ingest | reference audio, mono 16 kHz |
| `sync.json` | ingest | method, offset per clip (rational), measured drift, excluded clips, coverage gaps, CFR copies — the only place with the offsets |
| `transcript.json` | transcribe | `language`, `model` (None = not transcribed), segments with `text` and words `{text, start, end, score}`; rational times to the millisecond, `score` None where the time was interpolated |
| `speakers.json` | diarize (+ vision) | turns `{speaker, start, end, source}` |
| `faces.json` | vision | face tracks per camera |
| `mapping.json` | vision | speaker → dedicated camera / track in the wide |
| `confidence.json` | vision / diarize | confidence per interval |
| `captions.json` | captioner | the preset and the cards `{start, end, speaker, words: [{text, start, end, line}]}` |
| `cuts.json` | editor (main) | `frame_duration`, `duration` and the cuts `{angle, start, end, reason, review, transform?}` in rational times — the result of `plan_cuts`, without punch-ins; `angle` is null where no camera has image, `transform` comes with the virtual angles |
| `punchins.json` | editor (shorts) | punch-in segments, applied over the cuts; not on the tight project |
| `markers.json` | editor (main) | markers `{kind: check/filler/pause, start, duration, note}` on frames, on the reference timeline |
| `tight.json` | editor (main) | the tight project: pieces `{angle, start, end, reason, review}` on the reference timeline with gaps where pauses were cut, the removed intervals, `duration` = sum of the pieces |
| `chapters.json` | copywriter | chapters aligned in code |
| `shorts.json` | clipper | clip proposals + punchlines |
| `shorts/previews/` | producer (preview mode, before approval) | low-resolution previews of the proposed clips |
| `approvals.json` | approvals | which shorts I approved/modified |
| `shorts/short_XX.ass` | producer | styled subtitles per approved short |
| `out/...` | editor, producer, copywriter, captioner, manager | see `docs/SPEC.md` |
| `eval.json` | analyst | metrics against my final edit |
| `previews/subtitles/` | `studio subtitle-preview` | `<preset>_<format>_<start>s.mp4` + its `.ass`; a tool's output, no step reads it |

Shorts have two folders: final results in `out/shorts/`, intermediate files (previews, `.ass`) in `work/<job_id>/shorts/`.

## Responsibilities
- `sync.py`, `edit_rules.py`, `fcpxml.py`, `mics.py`, `ass.py`, `vision/lips.py`, `vision/mapping.py`, `vision/tracking.py`: **pure functions**, tested with small fixtures.
- Only `media.py` runs FFmpeg/ffprobe; only `llm.py` talks to Anthropic; only `vision/backends.py` touches the face models.
- Heavy dependencies are optional extras (`ml`, `vision`, `vision-mac`); the code checks the import and sets `capabilities` accordingly.

## Server
- `GET /jobs`, `GET /jobs/{id}`, `GET /jobs/{id}/events?after=<seq>`, `GET /jobs/{id}/setup`
- `POST /jobs` (starts a job on a folder from `samples/`)
- `GET /approvals?status=pending`, `POST /approvals/{id}` (answer: choice / list of approved shorts with start/end adjustments)
- `WS /ws` — snapshot on connection (agent state + pending approvals), then live events
- `GET /search?q=...` (the archive)
- `studio replay <job> --speed N` re-emits the saved events (demo without reprocessing).
