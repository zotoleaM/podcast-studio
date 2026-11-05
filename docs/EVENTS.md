# EVENTS

The pipeline emits events. The 3D office, the log and SQLite consume them. JSON schema: `docs/event.schema.json`.

## Format
```json
{
  "seq": 42,
  "job_id": "ep12",
  "agent": "transcriber",
  "type": "progress",
  "message": "Transcriu minutul 18 din 48",
  "progress": 0.37,
  "handoff_to": null,
  "artifact": null,
  "approval_id": null,
  "ts": "2026-11-05T03:40:00.123Z"
}
```
- `seq`: increasing per job, assigned by `events.emit`.
- `agent`: `manager, reception, transcriber, diarizer, vision, captioner, editor, clipper, producer, copywriter, analyst`.
- `message`: in Romanian (the example above means "Transcribing minute 18 of 48"), recommended max ~60 characters (the bubble above the character), hard limit 120 characters (`docs/event.schema.json`).
- `progress`: 0.0–1.0 or `null`.
- `artifact`: path relative to `work/<job>/` (on `task_done` / `handoff`).
- `approval_id`: only on `approval_requested` / `approval_resolved`.

## Types
| type | When | What the office does |
|---|---|---|
| `job_started` | manager starts the job | Matei stands up, the lights come on |
| `task_started` | an agent starts | the character sits down, types |
| `progress` | periodically (max 1/sec per agent) | the progress bar |
| `log` | short info (including a skipped step and the reason) | text bubble for 3 s |
| `warning` | a limit from SETUP_DETECTION §6 | yellow bubble, appears in the report panel |
| `task_done` | the agent finishes | leans back, green check mark |
| `handoff` | output handed over | carries a folder to the `handoff_to` desk |
| `approval_requested` | my decision is needed | the agent comes to „Biroul tău” ("Your Desk"), the approval card appears |
| `approval_resolved` | I answered (or `--yes`) | goes back to the desk and continues |
| `waiting` | waiting for something else | drinks coffee |
| `error` | error | red "!"; the message in the bubble |
| `job_done` | everything is ready | „Livrate” ("Delivered") +1, new box on the shelf |

## Rules
- Each step emits at least: `task_started` → (`progress`/`log`/`warning`)* → `task_done` → `handoff` (if it has a next agent).
- `events.emit` is synchronous and cheap; the sinks (file `work/<job>/events.jsonl`, SQLite, WebSocket) are registered in the orchestrator/server.
- Throttling of `progress` in `events.py`, not in each step.
- The content of an approval (the options, the list of shorts) is not in the event, but in SQLite / `approvals.json`; the event has only `approval_id`.
