import type { AgentId, EventType, StudioEvent } from "../src/events/types";

let seq = 0;
export function resetSeq(): void {
  seq = 0;
}

/** A schema-shaped event `atSec` seconds after 2026-11-05T19:00:00Z. */
export function ev(
  agent: AgentId,
  type: EventType,
  atSec: number,
  extra: Partial<StudioEvent> = {},
): StudioEvent {
  return {
    seq: seq++,
    job_id: "t1",
    agent,
    type,
    message: `${agent} ${type}`,
    progress: null,
    handoff_to: null,
    artifact: null,
    approval_id: null,
    ts: new Date(Date.parse("2026-11-05T19:00:00.000Z") + atSec * 1000).toISOString(),
    ...extra,
  };
}
