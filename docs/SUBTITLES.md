# SUBTITLES — Romanian subtitles + presets

Agent: `captioner` (**Ioana**, step „Subtitrări”). Runs after `diarizer`/`vision` (it needs the transcript and the speakers) and before `editor`. It writes only `captions.json` and the `.srt`; the `.ass` files are generated after shorts approval.

## Files
| File | Contents |
|---|---|
| `work/<job>/captions.json` | groups of words with times, after normalization, proofreading and splitting into lines |
| `work/<job>/out/captions.srt` | simple subtitles for the whole episode (YouTube); a fixed name, because a step's outputs can't depend on the job id |
| `work/<job>/shorts/short_XX.ass` | styled subtitles per short, generated after approval, used by `producer` |
| in the FCPXML | Motion titles in the vertical projects (see below) |

## Steps in `captioner`
1. **Diacritics normalization:** ş→ș, ţ→ț, Ş→Ș, Ţ→Ț (cedilla → comma). Dedicated test.
2. **Glossary:** `episode.toml` → `glossary = ["Zomed", "LSAC", "Final Cut", ...]`. It is given as a hint to the transcription (`initial_prompt`) and applied afterwards, with fuzzy matching on words (e.g. „zo med” → „Zomed”).
3. **LLM proofreading (optional, `subtitles.llm_proofread = true`):** text segments are sent with the index of each word; the LLM returns only replacements `{index, nou}` for punctuation/obvious mistakes. The times never change; the number of words stays the same (replacements that would merge/split words are rejected).
4. **Grouping:** words are grouped into "cards" of 1–4 words (according to the preset), cutting at pauses > 0.3 s, at punctuation and at `max_chars_per_line`. A card never crosses a speaker change.
5. **Lines:** max `max_lines` (default 2) lines, max `max_chars_per_line` (default 30) characters.
6. **Fillers:** „ăă”, „ăăm”, „mm” ("uh", "um", "mm") are removed from the subtitles (they remain in the transcript and get markers, see `docs/EDIT_RULES.md` §5).

## How the captioner decides (`pipeline/captions.py`)
- Order: diacritics → glossary → LLM proofreading → fillers → speakers → cards. The proofreader sees the fillers, so its indexes are those of the transcript after the glossary.
- `transcript.json` (written by `transcribe`) allows words with no duration and small overlaps, as alignment gives them. The captioner puts the words in order, starts an overlapping word where the previous one ends, and joins a word left with no duration to the previous one („da da”); how many it fixed goes in a `log`.
- `captions.json`: `preset` and the cards `{start, end, speaker, words: [{text, start, end, line}]}`. A card lasts from its first word to its last.
- Glossary: a term is compared without case, diacritics and spaces with 1–3 consecutive words (never over punctuation); similarity ≥ 0.85 and at most a fifth of the length in difference. Terms of up to 4 letters must match exactly ("LSAC", not "las"). Joined words take the start of the first and the end of the last; a term of two words ("Final Cut") stays a single unit on the card.
- Fillers: the words in `subtitles.fillers`, or in `subtitles.fillers_by_language` for the language spoken in the episode (`language` in `episodes/<ep>.toml`: "um" in English), with every letter allowed to stretch ("ăă" also catches "ăăăă"); a filler's punctuation ("deci ăă, bine") moves to the word before it, so the card still ends there.
- Speaker of a word: the turn it overlaps most; a tie goes to the turn that started last (a short „da” inside someone else's long turn). Outside every turn: the nearest turn up to 1 s away, else nobody. Without turns at all (`strategy = "none"`), the cards split only by pauses, punctuation and size, with a `warning`.
- A word longer than `max_chars_per_line` gets a card of its own, with a `warning`.
- LLM proofreading: a correction is refused if its index is out of range, it repeats an index, it is empty, or it changes the number of words. Until `llm.py` exists, `llm_proofread = true` only gives a `warning`.

## Presets (`presets/subtitles/*.toml`)
A preset describes the style once; it is translated into ASS (for MP4) and into the Motion title parameters (for FCP).
Fields: `name`, `font`, `font_size`, `bold`, `text_color`, `active_color`, `outline_color`, `outline_width`, `shadow`, `uppercase`, `position` (`bottom`/`center`/`lower-third`), `margin_v`, `words_per_card`, `max_chars_per_line`, `max_lines`, `animation` (`none`/`fade`/`pop`/`karaoke`/`word-by-word`).
Colors are written in the config as hex `#RRGGBB`; the conversion to ASS (`&H00BBGGRR`) and to FCP (`"r g b a"` 0–1) is done in code, with tests.
The preset is chosen on the CLI (`--subtitle-preset`, an unknown name is refused before the job starts), else in the episode settings (`subtitle_preset = "bold-pop"`), else `subtitles.default_preset`. A preset named in the episode that doesn't exist falls back to the default with a `warning`; a preset file that doesn't parse, or a missing default, stops the job. The captions are made again when the preset (or its file), the glossary or `[subtitles]` change.

## Variant 1: ASS + FFmpeg (rendered shorts)
`pipeline/ass.py` (`build_ass`) makes the file from `captions.json` for the interval of a short; `producer` will write it and burn it in.
- Presets are written for 1080×1920: the font size, outline and shadow follow the width, `margin_v` follows the height. `bottom` and `lower-third` are bottom-centered at `margin_v`; `center` is in the middle and ignores `margin_v`.
- Times are rounded to centiseconds once per boundary, so the pieces of a card add up exactly. A card cut by the edges of the short keeps only its words inside.
- With an `active_color` different from `text_color`, `none`/`fade`/`pop` give one event per word (the spoken word colored); `pop` and the fade-in only on the first, the fade-out only on the last.
- `karaoke`: one event per card; the sung words take the active color (primary) and the others the text color (secondary).
- `word-by-word`: one event per word; the words not spoken yet are there but transparent, so the layout never moves.
- One `.ass` file per short, generated by `producer` after approval, with times relative to the beginning of the clip.
- Animations through ASS tags:
  - `fade` → `{\fad(80,80)}`
  - `pop` → scale from 80% to 100% in ~100 ms: `{\fscx80\fscy80\t(0,100,\fscx100\fscy100)}`
  - `karaoke` → the whole card visible, the active word colored with `\k` / `\kf` (durations in centiseconds)
  - `word-by-word` → each word appears when it is spoken
- `producer` burns in the subtitles: `-vf "...,subtitles=short_XX.ass:fontsdir=<assets/fonts>"`. First check that FFmpeg has libass (`ffmpeg -filters | grep subtitles`).
- The fonts in `assets/fonts/` (free licenses, e.g. Google Fonts): see "Fonts" below.

## Fonts (`assets/fonts/`)
- The font files sit **directly** in `assets/fonts/`, named as Google Fonts does: `<Family without spaces>-<Style>.ttf` (`Inter-Bold.ttf`, `Montserrat-Regular.ttf`). libass reads `fontsdir` without its subfolders, so a folder per family wouldn't be seen.
- The **static** TTFs Regular and Bold: libass can't choose a weight from a variable font, so it would fake the bold.
- The licenses and the credits are in `assets/fonts/licenses/` (`<Family>-OFL.txt`, `CREDITS.md`: source, version, license); libass ignores a folder there.
- FFmpeg gets `fontsdir=assets/fonts`, so libass finds the fonts without installing them on the system.
- Two checks, because libass changes the font without saying so:
  - before rendering, `presets.font_files(font, fonts_dir)`: no file for the preset's family → `warning` `FONT_MISSING` („fontul X lipsește din assets/fonts; libass va folosi un font de sistem”), and the render continues;
  - after rendering, the `fontselect` lines of libass (FFmpeg at `-v info`, read by `media.font_choices`): a font from `fontsdir` is named by itself, a system font by its path. Any system font → `warning` („libass a folosit NotoSans-Bold.ttf pentru Montserrat…”), even one of the same family installed on the computer.
- FFmpeg without libass (no `subtitles` filter) is a missing required tool: it stops, with FFmpeg's real output.

## Preview (`studio subtitle-preview`)
A tool for choosing and tuning a preset on a real episode, before `producer` exists. It isn't a pipeline step: it has no cache, the orchestrator doesn't run it, and it writes nothing another step reads.

```bash
uv run studio subtitle-preview --job ep03 [--preset bold-pop] [--start 754.5] [--seconds 20] [--format 9:16]
```
- `--preset`: chosen as for the job (CLI → episode → `default_preset`); an unknown name is refused. If it differs from the `preset` of `captions.json`, the words of `captions.json` (already after glossary, proofreading and fillers) are grouped again in memory with `group_cards` for that preset; `captions.json` doesn't change.
- `--start` (seconds on the reference timeline): default = the start of the first card. `--seconds`: default 20, cut at the end of `audio.wav`. A start outside `audio.wav` is refused.
- `--format`: `9:16` (1080×1920, default), `4:5` (1080×1350), `1:1` (1080×1080); anything else is refused.
- Inputs from `work/<job>/`: `captions.json` (missing → stops with „rulează întâi `studio step captions`”), `audio.wav`, `setup.json`, `sync.json`, `cuts.json` if it exists.
- **Camera: a single clip for the whole interval, not the edit.** Candidates in order: the angle with the most time in `cuts.json` over the interval, then the wide (the camera whose `shows` has all the speakers), then the other cameras. The first one with a clip (not excluded, its CFR copy if it has one) that covers the whole interval wins; the clip's local time = start − offset from `sync.json`. None covers it → black background with a `warning` (only audio and subtitles).
- Frame: a centered crop to the format's aspect, then scaled to its size (no face tracking: that comes with `vision`). The ASS is `build_ass(cards, start, start + seconds, preset, width, height)`.
- Sound: `audio.wav` for the same interval (mono 16 kHz: it's for checking the timing, not the sound).
- Output: `work/<job>/previews/subtitles/<preset>_<format>_<start>s.mp4` (e.g. `bold-pop_9x16_754.5s.mp4`), with its `.ass` next to it, H.264 + AAC. Not in `out/`, which only has deliverables. The path is printed at the end.
- FFmpeg only through `media.py` (`render_subtitle_preview`); the logic (choosing the camera, the interval, the name) is in pure functions in `studio/subtitle_preview.py`. Warnings are printed in the terminal, in Romanian.

## Variant 2: Motion titles in FCPXML (editable in FCP)
Manual steps (me, once):
1. In Apple Motion I create a title template "Studio Caption" with the desired animation and **publish the parameters** (text color, active color, size).
2. In FCP I put the title in a test vertical project and export `backend/tests/fixtures/reference_title.fcpxml`.

In the generator:
- `<effect>` in `resources` with the template's `uid` copied from the reference.
- Generated for each short format; in split screen the subtitles sit in the middle, between the two frames.
- One `<title>` per card, as a **connected clip** (`lane="1"`) attached to the spine clip it falls over, with `<text>` / `<text-style-def>` and the published `<param>`s.
- Attention: the `offset` of a connected clip is in the parent clip's local time (relative to its `start`), not in the sequence's time. A card that crosses a cut is split or attached to the clip where it starts — a decision taken after you compare with the reference.
- `text-style-def` with unique ids in the whole document; reuse a single style per preset where possible.
- The template must exist on my Mac; if it is missing, FCP shows the title as "missing". Fallback: `subtitles.fcp_mode = "captions"` → instead of titles, it generates simple `<caption>`s (iTT/SRT role), without animations.

## Translated subtitles (planned)
Status: **planned**, after this milestone (subtitles). Order: `docs/ROADMAP.md` ("Order of work").

- **The problem**: an episode or a concert in Romanian reaches a wider audience with English subtitles (and other languages for artists who tour); translating by hand and re-timing is slow.
- **What it receives**: `captions.json` (the cards already made, with their times), the target languages (`subtitles.translate_to = ["en"]` in `studio.toml`, overridden by the episode or the artist preset, `docs/ARTIST_PRESETS.md`), the glossary (terms that are not translated: names, brands).
- **What it does**:
  1. Sends the cards in order, numbered, with some context before/after, to the LLM (`llm.py`), which returns **one translated text per card** (`{index, text}`).
  2. **The times and the split into cards never change**: the number of cards stays the same; an answer with a missing, extra or repeated index is refused (and retried once, as in `llm.py`).
  3. Each translated card is split into lines with the same `max_chars_per_line` / `max_lines` rules as the original; a translation that doesn't fit gets a `warning` (the card stays, on more lines or with a smaller font, never cut).
  4. Glossary terms are kept as they are (checked in code after the answer).
  5. The words of a translated card have no own times: the animations that need word times (`karaoke`, `word-by-word`) fall back to `fade` for a translated language, with a `warning`.
- **What it produces**: `captions.<lang>.json` and `out/captions.<lang>.srt` per language; in the preset / export, the language or languages of the burned-in subtitles (one language burned in per clip; the others as `.srt` next to it, and as `<caption>` in the FCPXML per language).
- **How**: pure functions for the checks (number of cards, glossary terms, line split); the LLM only for the text.
- **Limits**: a translation can be longer than the original (German, French) and not fit the same card; jokes and wordplay translate poorly; the LLM sees text only.
- **To decide**: whether the user reviews the translations in an approval card before rendering; the default languages.

## Tests
- diacritics normalization
- color conversions
- grouping: no card over `max_chars_per_line`, no card over a speaker change, coverage of all the words (except fillers)
- LLM proofreading rejects replacements that change the number of words (test with mock LLM response)
- valid ASS: parsed back, increasing times, karaoke = the sum of `\k` equal to the card's duration (±1 cs)
- FCPXML: `fcpxml-reviewer` also checks the titles against `reference_title.fcpxml`
- fonts: every preset's font is in `assets/fonts/` (Regular + Bold + license); a missing family gives `FONT_MISSING`; the `fontselect` lines are told apart (fontsdir / system)
- preview (fast): the camera choice (cuts → wide → others → black), the interval cut at the end of the audio, the file name, regrouping for another preset
- preview (`-m media`, on the synthetic fixtures, nothing from `samples/`): the MP4 has the format's size and the asked duration (±1 frame), and the subtitle area of a frame with a card differs from the same frame rendered without subtitles
