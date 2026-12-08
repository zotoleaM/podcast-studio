# FCPXML — notes for the generator

Final Cut has no scripting API: everything the tool does reaches FCP through an imported FCPXML file (File → Import → XML). The generator produces **the same version and the same structure** as the reference files exported by me from FCP. Any doubt → compare with the reference, not with memory.

## The reference files (I make them in FCP, before the milestone that requires them)
All in `backend/tests/fixtures/`. Each one: File → Export XML.
| File | What it contains | Required from milestone |
|---|---|---|
| `reference_multicam.fcpxml` | 2 short cameras (30 s), multicam made manually (sync by audio), project with 3–4 angle changes, a normal marker and a chapter marker | 2 |
| `reference_multiclip.fcpxml` | the same multicam, but with one angle made of 2 consecutive files (a camera that splits the recording) | 2 |
| `reference_vertical.fcpxml` | 1080×1920 project, same fps, ~15 s from the multicam with Spatial Conform = Fill and Transform moved onto a speaker; plus a 1080×1350 (4:5) project and a 1080×1080 (1:1) one | 3 |
| `reference_transform.fcpxml` | in the main project: a piece with zoom (Scale 150%) = punch-in; in the vertical one: position with 2–3 keyframes and a split screen (two clips on lanes, one on top, one on the bottom) | 6 |
| `reference_title.fcpxml` | vertical project with the Motion subtitle template applied on 2–3 pieces of text | 5 |

- FCP version: _(to be filled in)_
- Exported FCPXML version: _(to be filled in)_

## The target structure (simplified)
```xml
<fcpxml version="X.YZ">
  <resources>
    <format id="r1" frameDuration="1001/30000s" width="3840" height="2160" .../>
    <format id="r9" frameDuration="1001/30000s" width="1080" height="1920" .../>
    <asset id="r2" name="cam_wide" start="0s" duration="..." hasVideo="1" hasAudio="1" format="r1">
      <media-rep kind="original-media" src="file:///.../cam_wide.mp4"/>
    </asset>
    <media id="r5" name="ep01 Multicam">
      <multicam format="r1">
        <mc-angle name="Wide" angleID="A_WIDE">
          <asset-clip ref="r2" offset="..." duration="..." .../>
          <!-- angle with several files: consecutive asset-clips, with a gap where the image is missing -->
        </mc-angle>
        <mc-angle name="Cam A" angleID="A_CAM_A">...</mc-angle>
      </multicam>
    </media>
  </resources>
  <library>
    <event name="Podcast Studio · ep01">
      <project name="ep01 · auto">          <!-- main -->
        <sequence format="r1" ...><spine>
          <mc-clip ref="r5" offset="0s" start="..." duration="...">
            <mc-source angleID="A_WIDE" srcEnable="video"/>
            <mc-source angleID="A_WIDE" srcEnable="audio"/>
          </mc-clip>
          ...
        </spine></sequence>
      </project>
      <project name="ep01 · tight">...</project>
      <project name="ep01 · Short 03 · 9x16 · <title>">...</project>
    </event>
  </library>
</fcpxml>
```
The exact attributes (`mc-source` vs. `videoAngleID/audioAngleID`, `colorSpace`, `audioRate`, markers, transform, keyframes, titles) are taken from the references.

## The projects
The final FCPXML, with all the projects, is written by `editor(shorts)` (`docs/SPEC.md`).
- **Main** (`· auto`): all the cuts from `cuts.json`, punch-ins from `punchins.json`, markers from `markers.json`, chapters from `chapters.json`.
- **Tight** (`· tight`): the cuts from `plan_tight`; the same multicam source; no punch-ins.
- **Short** (`· Short NN · <format> · <title>`): one per approved short and per format from `[formats] shorts`. They reuse the same multicam `<media>`; the cuts are restricted to the clip's interval; framing = per-segment transform (static or with keyframes) from `vision/tracking.py`; split screen = two clips on lanes; subtitles = Motion titles or `<caption>` (`docs/SUBTITLES.md`).
- Audio: always the reference audio (from `setup.json`), regardless of the video angle.
- Virtual angles (`WIDE_ONLY`/`PARTIAL` mode): either separate `mc-angle`s with transform, or transform on the `mc-clip` — according to what FCP accepts in `reference_transform.fcpxml`.

## Strict rules
- **Times:** rational `"N/Ds"` strings, calculated with `fractions.Fraction`; `frameDuration` from `ffprobe` (`r_frame_rate`).
- **Frame alignment:** any `offset`, `start`, `duration` = integer multiple of `frameDuration` (otherwise FCP: "not on edit frame boundary"). Helper in `timeutil.py`: `snap_to_frame`.
- **Sync offsets** (from `sync.json`) go in as the `offset`/`start` of the `asset-clip`s in each `mc-angle`, not in the spine.
- **The timeline before the XML** (`pipeline/timeline.py`): each measured offset is snapped to the nearest frame (the error, at most half a frame, is kept in `sync_error`); a file that starts before zero loses its head (`start` into the media); files of one angle that overlap after snapping end where the next starts; a hole of up to one frame between them is closed by the earlier file, so a split recording doesn't flash black. The cuts end where the sound ends, which is rarely on a frame: the spine leaves that last part of a frame out. The writer turns these into XML following the references.
- **Connected clips** (titles, the second clip of a split screen): `offset` in the parent's local time, not the sequence's.
- **Paths:** `src` = absolute `file://` URL, with encoded spaces (`urllib.parse.quote`); the CFR copies from `work/<job>/media/` are referenced through their absolute path. Prefixes are rewritten according to `paths.media_root_map` (see below).
- **IDs:** unique in `resources` (`r1, r2, ...`); `text-style-def` unique in the whole document.
- Writing with `lxml`, `xml_declaration=True, encoding="UTF-8"`, with `<!DOCTYPE fcpxml>`.

## Path rewriting (`paths.media_root_map`)
An FCPXML generated on one system (e.g. Ubuntu) and imported on another (e.g. the Mac) needs paths from the importing system. `[paths] media_root_map` in `config/studio.toml` maps path prefixes:
```toml
media_root_map = { "/home/thinkpad/Desktop/projects/podcast-studio" = "/Users/<user>/Projects/podcast-studio" }
```
- It applies to every `src` (original media and CFR copies), before URL encoding.
- Only whole path components match (`/home/a` doesn't match `/home/ab`); with several matches, the longest prefix wins.
- Empty (default): the paths remain unchanged.
- A path that matches no prefix, when the map is not empty: it remains unchanged, with a `warning` and a note in `report.md`.
- It rewrites only the paths; the media must exist at the new path on the importing system.

## Testing
- structure against the corresponding reference; frame alignment; spine continuity; coverage (no `mc-clip` on an angle without image)
- the `fcpxml-reviewer` subagent before each manual import
- manual test (me): import into FCP, no warnings
