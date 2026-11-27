# ARTIST_PRESETS — a brand kit per artist

Status: **planned**, after subtitles and presets (milestone 5). Order: `docs/ROADMAP.md` ("Order of work").

## The problem
An artist, a label or a show has a look: colors, a font, a logo, a way of writing. Today every clip gets the same subtitle preset and the texts sound the same for everyone. A social media team that works for several artists would redo the branding by hand on every clip.

## What it receives
A preset per artist (or show / podcast), in `presets/artists/<id>.toml` with its files in `presets/artists/<id>/`:
- **colors**: primary, secondary, text, background (hex `#RRGGBB`, as the subtitle presets);
- **font**: family + files (Regular/Bold, static TTF), given by the artist with their license;
- **subtitle style**: one of the existing subtitle presets (`presets/subtitles/`), **recolored** with the artist's colors and font — no new subtitle engine;
- **logo / watermark**: PNG with transparency, position (corner + margin, relative 0–1), size, opacity;
- **lower third**: the name label (text, colors, position, duration);
- **tone for texts**: a short description („direct, cu umor, fără emoji”) plus **examples of past posts** given to the LLM as examples;
- **fixed hashtags**, **languages** (for texts and translated subtitles, `docs/SUBTITLES.md`);
- **default formats** (9:16, 4:5, 1:1) and platforms (`docs/PLATFORM_EXPORT.md`);
- later: **intro/outro** clips and a **LUT** (`.cube`).

## What it does, step by step
1. The preset is chosen at **Import** (the app's Import screen, `studio init`, or `artist = "<id>"` in `episodes/<ep>.toml`).
2. It is validated (pydantic): the font files exist, the logo reads, colors are valid; anything missing → a `warning` and the default for that field, never a stop.
3. It is applied to **all the output** of the job:
   - subtitles: the chosen subtitle preset with the artist's colors and font, in the `.ass` and in the FCP titles;
   - the logo and the lower third on the rendered clips, placed inside the platform's safe zone;
   - the copywriter's prompt gets the tone, the examples and the fixed hashtags;
   - the default formats/platforms of the export.
4. `report.md` says which preset was used and what fell back to the default.

### Creating a preset
- **Manual**: a screen in the app with a live preview (a frame of the episode with the subtitles, logo and lower third drawn on it; the same rendering as `studio subtitle-preview`).
- **Semi-automatic**, always confirmed by the user before saving:
  - the color palette extracted from the logo (k-means on the logo's opaque pixels; a few candidates);
  - the tone deduced from old posts the user pastes in (LLM: a short description of the tone + the 3–5 most typical posts kept as examples).

## What it produces
- `presets/artists/<id>.toml` + its folder (font, logo, examples).
- On every job that uses it: branded MP4 clips, branded FCP projects, texts in the artist's tone.

## How it is implemented
- **MP4 (FFmpeg)**: the subtitles as today (ASS, `fontsdir` = the artist's font folder + `assets/fonts/`); logo and lower third with `overlay` (+ `drawtext` or a pre-rendered PNG for the lower third); later intro/outro with `concat` and the LUT with `lut3d`.
- **FCPXML**: the logo as a connected still image; the lower third as a title **built after a reference file exported by the user** (as `reference_title.fcpxml`, `docs/FCPXML.md`). No FCPXML from memory.
- Palette: numpy k-means (no new dependency) on the logo.
- Everything in pure functions (preset → ASS styles, preset → overlay filter graph), tested.

## Limits
- **Licensed fonts**: the tool doesn't download fonts; the artist provides the files and the right to use them. A font that is missing falls back to the subtitle preset's font, with the `FONT_MISSING` warning.
- **A LUT made for one camera looks wrong on another**: a LUT per source (camera) instead of per preset, or no LUT; the first version has no LUT.
- The lower third and the logo in FCP depend on the reference template existing on the user's Mac.

## First version
Colors + font in the subtitles, the logo (position, size, opacity), the tone of the texts (description + examples + fixed hashtags). Lower third, intro/outro and LUT come after.

## To decide
- One preset per artist, or a preset with variants (e.g. "tour", "studio").
- Whether a preset can be shared as a single file (zip) between users/teams, and how the font license travels with it.
