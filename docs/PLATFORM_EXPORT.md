# PLATFORM_EXPORT — an export for each platform

Status: **planned**, after shorts (milestone 3) and subtitles (milestone 5). Order: `docs/ROADMAP.md` ("Order of work").

## The problem
Each platform has its own size, length limits and, above all, its own interface over the video: buttons, the description, the progress bar. A subtitle or a logo placed well for YouTube Shorts can be hidden by TikTok's buttons. Today the shorts are rendered per format (9:16, 4:5, 1:1), not per platform.

## What it receives
- The approved shorts (`approvals.json`), their captions, the artist preset (`docs/ARTIST_PRESETS.md`) if any.
- The platforms chosen at Import or in the approval card (default from the preset / `studio.toml`).
- **Platform profiles** in a data file: `presets/platforms/<platform>.toml`, one per platform.

## The profile (data, not code)
| Field | Meaning |
|---|---|
| `name`, `id` | e.g. "TikTok", `tiktok` |
| `verified_on`, `sources` | date of the last check + links to the official documentation it was taken from |
| `format`, `width`, `height`, `fps` | output frame |
| `max_duration`, `min_duration` | seconds |
| `safe_zones` | rectangles **relative 0–1** of the frame where the platform's UI does **not** cover the video (or, alternatively, the covered rectangles) |
| `encoding` | codec, profile, bitrate or CRF, audio codec/bitrate, container |
| `loudness_target` | integrated LUFS + true peak |
| `cover` | the cover's size, whether it is a frame or an uploaded image, where the text must sit |
| `description` | max length, hashtags max count |

**The values are taken from each platform's official documentation, with `verified_on` per profile — never from memory.** A profile older than a set age (e.g. 6 months) gives a `warning` "profilul X n-a mai fost verificat din …". Platforms change these often.

Profiles in the first version: **TikTok, Instagram Reels, YouTube Shorts**. After: Instagram feed 4:5, YouTube 16:9, LinkedIn, X.

## What it does, step by step
1. For each approved short × chosen platform: take the profile.
2. **Layout inside the safe zone**: the subtitles (the preset's `position`/`margin_v` are adjusted so the whole text box is inside the safe zone), the logo and the lower third (moved to the nearest safe corner), the face crop (the face's target position kept out of the covered areas where possible) — pure functions, tested.
3. **Check before export** (pure function): duration within limits, every element inside the safe zone, loudness target reachable, the description and hashtags within the limits. Problems → in the approval card and `report.md`; a short that breaks a hard limit (too long) is not exported for that platform, with a `warning`.
4. **Preview in the app** with a **mask of the platform's interface** over the frame (the covered rectangles drawn semi-transparent), so the user sees what will be hidden.
5. Render per platform (FFmpeg, the profile's encoding and loudness).
6. **Package per platform**: the video, the **cover** with the hook written on it (a chosen frame + text in the preset's font), the description adapted to the platform's length with the hashtags.

## What it produces
- `out/platforms/<platform>/short_XX.mp4`, `short_XX_cover.jpg`, `short_XX.txt` (description + hashtags).
- In the FCPXML: **a project per format** (as today) plus a **guide layer with the safe zones** of each platform (a connected still/shape, disabled by default), so the user can switch it on while editing.
- `report.md`: per platform, what was exported, what was adjusted, what was not exported and why.

## How it is implemented
- Profiles: TOML + pydantic model; tests that every profile has `verified_on` and `sources`.
- Layout and checks: pure functions over relative rectangles.
- Render: `media.py` (FFmpeg: scale/crop, `subtitles`, `overlay`, `loudnorm` two-pass, the profile's encoder settings).
- Cover: FFmpeg (frame extraction + `drawtext`/ASS with the preset's font).
- Guide layer in FCPXML: built after a reference file exported by the user (no FCPXML from memory, `docs/FCPXML.md`).

## Limits
- **Platforms change their interface and their rules**; the profiles go stale. Hence `verified_on` and the warning.
- **Safe zones are approximate**: the UI differs by device, by language, by the length of the description. The zones are conservative, not exact.
- **Platforms re-encode** every upload: the tool controls only what it sends, not what is shown.

## To decide
- Safe zones as "free" rectangles or as "covered" rectangles (the mask is easier from the covered ones).
- Whether a platform profile can override the artist preset's formats.
