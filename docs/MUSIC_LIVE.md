# MUSIC_LIVE — concerts, festivals, live sessions, DJ sets

Status: **planned**, after the podcast core (milestones 0–3). Order and dependencies: `docs/ROADMAP.md` ("Order of work").
Three parts: the music mode (§1), the fast recap after a show (§2, needs §1), footage from the team's phones (§3, needs only sync).

What is reused unchanged: inventory and setup detection (`docs/SETUP_DETECTION.md`), sync and CFR copies (`pipeline/sync.py`, `pipeline/ingest.py`), multicam and the FCPXML generator (`docs/FCPXML.md`), the producer's rendering, the approval cards, events and `report.md`. What is new: an audio analysis of the music and the audience, and cut rules that follow the beat instead of the speaker.

---

## 1. Music mode

### The problem
A podcast is cut by who is speaking. A concert or a DJ set has no "speaker": it is cut on the beat, more often on the chorus or the drop, and the moments worth a clip are the ones with the most energy and the loudest audience. Doing that by hand on a 2-hour show with 3+ cameras takes days.

### What it receives
- The same episode folder as a podcast: 1–3+ cameras, phones, sound from the cameras, from a recorder or **from the mixer** (the board feed: clean music, no audience).
- Optionally, in `episodes/<ep>.toml`: `mode = "music"`, the setlist (title + approximate start), the artist (and its preset, `docs/ARTIST_PRESETS.md`), which source is the mixer feed, which is an audience mic.

### What it does, step by step
1. **Setup + sync** as for a podcast. The mixer feed, when it exists, becomes the reference audio (cleanest for beat detection); the camera/audience sound stays for the reaction analysis.
2. **Moment classification** (`music_events.py`, new agent step): over 1 s windows, a small pretrained audio tagger gives the probability of *music*, *speech*, *applause/cheering*, *singing crowd*, *silence*. Smoothed into segments: songs, talk between songs, applause, pauses.
3. **Songs**: the segments of music, matched to the setlist when one is given (by order and approximate time); otherwise "Piesa 1, 2, …" with a question in the approval card to name them.
4. **Rhythm and structure per song**: tempo, beats and downbeats; structure sections (intro, verse, chorus, bridge, drop, outro) from repetition (self-similarity) and energy. Where the tempo varies (live drummer, DJ transitions), the tempo is followed per section, not one value per song.
5. **Audience reaction**: peaks of applause/cheering (level above the median of the audience sound, plus the tagger's class), moments where the crowd sings (the *singing* class on the audience mic while the mixer has the voice too, or the voice in the room is louder than in the mixer).
6. **Cut plan** (`music_rules.py`, pure functions like `edit_rules.py`): cuts only on beats; shot length in beats by section (e.g. 8 beats on a verse, 4 on a chorus, 2 on a drop, configurable); angle choice by rotation with rules (don't repeat the same angle, the wide on the downbeat of a new section, a close-up of the artist on the vocal entry, a crowd camera on a reaction peak). With vision (milestone 6): prefer the angle with the best quality score (§3) and a visible face.
7. **Clips**: candidates scored by energy (loudness + density of onsets), the section (chorus/drop count more) and the reaction; start and end snapped to a downbeat at a section boundary; length by format (15–60 s). LLM only for the titles, descriptions and hashtags (through the copywriter), never for the cuts.
8. **Approval**: the card shows the songs, the proposed clips per song and the recap; I fix the names, start/end, choose the clips.

### What it produces
- `<job>.fcpxml`: the multicam, **the main project cut on the beat**, markers for each song (title) and each reaction peak, chapters per song.
- `out/recap/recap_<format>.mp4`: an **aftermovie/recap** of 1–2 min made of the best moments of each song, joined on the beat (FFmpeg concat with short crossfades on the sound, cuts on downbeats).
- `out/shorts/song_XX_<format>.mp4`: **vertical clips per song**, with the artist's preset (logo, colors) and, optionally, the lyrics as subtitles (see the limits).
- `music.json` in `work/<job>/`: segments, songs, tempo/beats per section, sections, reaction peaks.
- `report.md`: what was detected, the confidence of the beats per song, where the fallbacks were used.

### How it is implemented
- **Moment classification**: a small pretrained tagger on CPU. Candidates: **PANNs** (AudioSet, PyTorch; `panns-inference`) or **YAMNet** (AudioSet, TensorFlow Lite / ONNX). Choose the one that runs on CPU without a heavy new stack on both systems; both are new dependencies → a new optional extra `music`, **with the user's approval**.
- **Rhythm and structure**: **librosa** (`beat.beat_track`, onset strength, `segment` / recurrence matrix for the structure) as the baseline; **madmom** (RNN beat and downbeat tracking, more accurate on live music) if it installs cleanly on Python 3.11 with the current numpy — check that before choosing it.
- Audio decoded once through `media.py` (mono 22.05 kHz for the music analysis, 16 kHz for the tagger), analysed in windows; results cached by the content of the audio, like the transcript (`docs/PERFORMANCE.md`).
- Times: beats snapped to frames with `Fraction` before they reach the FCPXML.
- New agent(s) in the office: see `docs/OFFICE_3D.md` ("Planned").

### Limits
- **Variable tempo** (live band, rubato, DJ transitions): the global tempo is unreliable; fallback = tempo per section, and where there is no stable beat the cuts fall back to onsets/phrases, with a `warning` and the section in `report.md`.
- **Applause vs. music confusion**: in a camera sound both are loud and mixed. The mixer feed helps a lot (music without audience); without it, the confidence of the reaction peaks is lower and the report says so.
- **Sung lyrics are transcribed poorly** by Whisper (music under the voice, effects). Lyrics as subtitles only from a lyrics file given by the user and aligned to the vocals, or not at all; never auto-transcribed lyrics without a review.
- Music rights: the clips contain the artist's music; publishing them is the user's/artist's responsibility. The tool says nothing about rights and adds nothing (no music from outside).

### To decide
- PANNs or YAMNet (size, install on both systems, license of the weights).
- librosa only, or madmom for downbeats.
- The default shot lengths per section, and whether the rules are learned later from the user's edits (`studio tune`, `docs/EVALUATION.md`).
- Whether the music mode is detected automatically (lots of music in the tagger) or only set in the episode file. Proposal: suggested automatically, confirmed through an approval.

---

## 2. Fast recap after a show

Needs §1.

### The problem
After a show, the first clips are worth most in the first hours. Waiting until the end to copy everything and process it for hours misses that window.

### What it receives
- A **watch folder** where the files arrive during the show (card readers, the team copying, a camera that records to a network drive).
- The same episode settings as §1 (artist, setlist, mixer feed).

### What it does, step by step
1. Watches the folder; a file is taken only when it stopped growing (size stable for N seconds) and ffprobe reads it.
2. **Pipeline in pieces**: each new file is inventoried, synced against what already exists and analysed (§1, steps 2–5) **only on what is new**; the results are appended to `music.json`, nothing already analysed is redone.
3. **Previews from the go**: as soon as a song is complete, its candidate clips get low-resolution previews (as `producer(preview)`), so the approval card fills up during the show.
4. Approval in the office/app, or `--yes` with the top N.
5. **Final render only for the approved clips**, at full resolution, with the preset.
6. At the end of the show: the recap (§1) and the full FCPXML from everything.

### What it produces
- The first approved vertical clips **a few minutes after the show** (the target), then the recap, then the full project.
- `report.md` with the times: when each file arrived, when each clip was ready.

### How it is implemented
- Watching: polling on the folder (portable, no new dependency), or `watchdog` if polling is not enough (new dependency → ask).
- The orchestrator gets an incremental mode: a step that can work in pieces (inventory, sync, music analysis, previews) declares it; the cache is per file, not per job. The steps that need the whole show (main project, recap) run at the end.
- Sync of a new file against the existing timeline: the same audio cross-correlation, limited to a window around the time from the file's metadata (creation time / timecode) to stay fast.

### Limits
- **How the files reach the laptop during the show**: most cameras record only to their card; copying needs someone to swap cards, or cameras/recorders that write to a network share. The tool can't solve that; the doc for the user lists the practical options.
- **The laptop's power**: 4K decoding of several cameras while new files arrive. Analysis works on audio and low-res proxies; the full render only for approved clips (`docs/PERFORMANCE.md`). On an 8 GB M1, the realistic target is "first clips a few minutes after the show", not live.
- A camera that splits files during the show arrives in pieces: grouping as in `SETUP_DETECTION.md`, but incrementally (a group can grow).

### To decide
- Polling interval and the "file finished" rule per camera type.
- Whether the incremental mode is general in the orchestrator or only for this mode.

---

## 3. Footage from the team's phones

Needs only the existing sync; it can come early.

### The problem
At a show, the team (and the artist's social media people) film with their phones from the crowd and backstage. Those clips are short, many, with gaps, vertical or horizontal, VFR, with bad sound — and they are usually dropped because nobody has time to sort and sync them.

### What it receives
- Files uploaded from phones during or after the show, through a **QR code**: the app shows a QR that opens an upload page served by the laptop **in the local network** (same Wi-Fi). No cloud, no account. (Upload over the internet, from fans: `docs/FUTURE_IDEAS.md`.)
- Optionally the uploader's name (typed on the page), to credit the clips.

### What it does, step by step
1. The upload page (FastAPI, same server as the office) accepts video files, writes them atomically into the episode's `phones/` folder, shows progress on the phone.
2. Inventory: rotation/orientation, VFR → CFR copy (as today), creation time from the metadata.
3. **Sync for many short files with gaps**: each clip is aligned against the reference audio by cross-correlation, in a window around its creation time (phone clocks are close, not exact); clips without a match get "not synced" and stay out of the edit, with a `warning`.
4. **Quality score per frame** (sampled, e.g. 2–4 fps on a low-res decode): shake (optical flow / frame difference), sharpness (variance of the Laplacian), exposure (histogram: clipped highlights/shadows), presence of a face (with vision, milestone 6). A score per second per clip.
5. **Best angle per moment**: for each moment, among the cameras and phones that cover it, the one with the best score, combined with the cut rules of the mode (podcast or music). Phones are used where they bring something (crowd, close-up, backstage), not instead of a good camera.

### What it produces
- The phone clips as extra angles in the multicam, synced (only those with enough confidence).
- `phones.json`: per clip: uploader, sync offset and confidence, quality score over time, orientation.
- `report.md`: how many clips arrived, how many were synced, which were dropped and why.

### How it is implemented
- Upload: FastAPI + a small static page; QR generated in the app (a small QR library, or the QR drawn in the frontend; ask before adding one).
- Sync: extends `sync.py` with a search window from the creation time and a confidence threshold per clip; pure functions, tested with fixtures of many short clips with gaps (`fixture-maker`).
- Quality: **OpenCV** (already in the `vision` extra: Laplacian, optical flow, histogram); faces through `FaceBackend` (`docs/VISION.md`).

### Limits
- **Distorted sound far from the speakers** (clipping, room echo): the correlation is weaker; the confidence is reported per clip, and below the threshold the clip is not used.
- **Variable quality**: the score avoids the worst frames but can't make a bad clip good.
- Vertical phone clips in a 16:9 project: pillarbox or crop, configurable; in the vertical shorts they are an advantage.
- Upload over a busy venue Wi-Fi can be slow; the page resumes nothing in the first version (a failed upload is redone).

### To decide
- Whether the upload page needs a code/PIN shown with the QR (anyone on the same Wi-Fi could upload). Proposal: yes, a short code per session.
- The weights of the quality score.
