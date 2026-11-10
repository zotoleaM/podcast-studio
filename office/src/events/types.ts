// Mirrors docs/event.schema.json exactly. tests/events.schema.test.ts keeps them in sync.

export const AGENTS = [
  "manager",
  "reception",
  "transcriber",
  "diarizer",
  "vision",
  "captioner",
  "editor",
  "clipper",
  "producer",
  "copywriter",
  "analyst",
] as const;

export type AgentId = (typeof AGENTS)[number];

export const EVENT_TYPES = [
  "job_started",
  "task_started",
  "progress",
  "log",
  "warning",
  "task_done",
  "handoff",
  "approval_requested",
  "approval_resolved",
  "waiting",
  "error",
  "job_done",
] as const;

export type EventType = (typeof EVENT_TYPES)[number];

/** Recommended bubble length (docs/EVENTS.md); the schema's hard limit is 120. */
export const MESSAGE_SOFT_LIMIT = 60;
export const MESSAGE_HARD_LIMIT = 120;

export interface StudioEvent {
  seq: number;
  job_id: string;
  agent: AgentId;
  type: EventType;
  /** Romanian, short. */
  message: string;
  progress?: number | null;
  handoff_to?: AgentId | null;
  /** Path relative to work/<job>/. */
  artifact?: string | null;
  approval_id?: string | null;
  /** ISO 8601 date-time. */
  ts: string;
}

export function parseJsonl(text: string): StudioEvent[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0)
    .map((line) => JSON.parse(line) as StudioEvent);
}
