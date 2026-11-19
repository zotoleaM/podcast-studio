# SUBTITLES — Romanian subtitles + presets

Agent: `captioner` (**Sorina**). Runs after `diarizer`/`vision` (it needs the transcript and the speakers) and before `editor`. It writes only `captions.json` and the `.srt`; the `.ass` files are generated after shorts approval.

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
- Fillers: the words in `subtitles.fillers`, with every letter allowed to stretch ("ăă" also catches "ăăăă"); a filler's punctuation ("deci ăă, bine") moves to the word before it, so the card still ends there.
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
- The fonts in `assets/fonts/` (free licenses, e.g. Google Fonts), with `CREDITS.md`.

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

## Tests
- diacritics normalization
- color conversions
- grouping: no card over `max_chars_per_line`, no card over a speaker change, coverage of all the words (except fillers)
- LLM proofreading rejects replacements that change the number of words (test with mock LLM response)
- valid ASS: parsed back, increasing times, karaoke = the sum of `\k` equal to the card's duration (±1 cs)
- FCPXML: `fcpxml-reviewer` also checks the titles against `reference_title.fcpxml`
