# IMPORT — getting the footage in

Status: **planned**. It belongs with the app's **Import** screen (`docs/SPEC.md`, "Direction: a local app for anyone") and with `studio init`, its terminal version. Order: `docs/ROADMAP.md` ("Order of work").

## The problem
Today the footage must already be in a folder (`samples/<ep>/`). For anyone other than the author, the hard part starts before: copying the right files from a camera card, downloading from a link a colleague sent, getting the separate tracks out of Riverside or Zoom.

**The tool does not download from YouTube or any other platform** (their terms of use, and the rights over the content). For one's own videos, it only guides the user to the platform's official download (§5).

## What it receives
One of: a camera card (or any connected disk), a cloud link, an export from a recording service, a folder already on disk (today's case).

## What it does, step by step

### 1. From a camera card
1. Recognizes a mounted card by its structure (`DCIM/`, `PRIVATE/M4ROOT/` (Sony), `CLIP/`, DJI's naming, `.MP4` + sidecars), shows its make/model when the metadata says it.
2. Shows what is on it, grouped by recording; **split files are grouped** as in `docs/SETUP_DETECTION.md` (the same function).
3. Copies **only what is needed**: the video and audio of the chosen recordings (no thumbnails, proxies or caches unless asked), with a check after the copy (size + a hash), into the episode folder; never deletes anything from the card.
4. Continues with `studio init` / the Import screen on the copied folder.

### 2. From cloud links (Google Drive, Dropbox, WeTransfer)
1. The user pastes a link to **files shared with them**.
2. Download through the service's public/official way for shared links (direct download URLs, or the official API with the user's own login where a link isn't enough), resumable where the service allows it, with progress.
3. Archives (zip) are unpacked into the episode folder.
4. A link the tool can't download (login required, expired, too many files) → a clear message and the advice to download it in the browser into the episode folder.

### 3. From recording services (Riverside, Zoom, StreamYard)
1. The user exports from the service (each has its own download page) and gives the folder, or the export's files.
2. The tool recognizes the export's naming (one audio/video track per participant) and maps the **separate tracks per speaker** onto the **microphones mode** (`audio_mode` with separate mics, `docs/SETUP_DETECTION.md`), with the participant's name from the file name as the speaker's name.
3. Asks to confirm the mapping (approval), as for any setup.

### 4. A folder on disk
Today's case: the folder is used as it is.

### 5. One's own videos from YouTube
A guided step only: it explains how to download one's own video from **YouTube Studio** (the official download of your own uploads) and where to put the file. The tool itself never fetches from YouTube.

## What it produces
- The episode folder with the footage, ready for `setup`.
- `import.json` in the episode's work folder: where each file came from (card, link, service), when, and its check hash.
- The proposed `episodes/<ep>.toml` (through `studio init` / the Import screen).

## How it is implemented
- Card recognition and copy: pure functions over a listing (testable without a card), copy with `shutil` + hash with `hashlib`; no new dependency.
- Cloud links: standard HTTP for direct links; an official SDK only if a service needs it (new dependency → ask).
- Service exports: name patterns in a data file, tested with fake folder listings.

## Limits
- Card formats differ by maker; unknown structures fall back to "show all media files".
- Cloud services change their download pages and limits; a link that doesn't work is reported, not worked around.
- No downloading from YouTube/TikTok/Instagram or other platforms, by design.

## To decide
- Where the copied footage goes by default (inside the app's library folder or a folder the user chooses).
- Whether Google Drive goes through its official API (needs a login) or only public links.
