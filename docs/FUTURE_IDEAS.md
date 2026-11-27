# FUTURE_IDEAS

> **Not planned for implementation yet.** These are ideas kept for later. Nothing here is in `docs/ROADMAP.md`, and nothing here should be built without a new decision.

## 1. Automatic posting through a cloud service (Supabase)
Today the tool never posts (`docs/CALENDAR.md` produces a plan, `.ics` and CSV). The idea for later:
- **Storage** for the approved clips (Supabase Storage), **the calendar in the database** (Postgres), and **a scheduled job** (cron / edge function) that publishes at the set time even when the laptop is closed.
- **A human approval is mandatory for every post**: a post without an explicit approval is never published.
- **Tokens stored encrypted** (Keychain on the Mac, secrets in Supabase), **never in files or in the repo**.
- **A new agent in the office**, "the one who posts".
- The platforms' conditions, **to be checked in their official documentation at implementation** (they change):
  - **TikTok Content Posting API**: unaudited apps can post only privately; there is also an upload as a draft (the user finishes the post in the app).
  - **Instagram** (Graph API): a professional account, permissions approved by Meta, the video must be at a public URL at publishing time, a limit of posts per 24 h, no native scheduling (the scheduled job does it).
  - **YouTube Data API**: native scheduling with `publishAt` (upload as private + publish time), daily quotas, project verification for public uploads.
- **To decide then**: an own service on Supabase, or an existing one (Postiz, Ayrshare, Buffer).

## 2. Automatic A/B testing of hooks and covers
- Variants of the hook / cover per clip, published and compared on the platform's statistics.
- Only if there is enough data (several hundred views per variant at least); with little data the results are noise.
- The platforms have their own tools for this (e.g. thumbnail testing on YouTube, trial reels on Instagram); prefer those over building our own.

## 3. Footage from fans
- Fans upload their clips from a concert **over the internet** (not only in the local network, as in `docs/MUSIC_LIVE.md` §3).
- **Explicit consent for use** at upload (who filmed, the right to use and edit it, credit).
- Needs the cloud service from §1 (storage, a public upload page, moderation).
