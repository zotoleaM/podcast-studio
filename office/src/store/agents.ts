// The office state, derived only from events. Events carry agent ids (docs/EVENTS.md); the office
// shows 8 characters, so each event is applied to CHARACTER_OF[agent] (src/layout.ts).
// State per character, the animation queue per character, the feed, the warnings for the report
// panel, pending approvals and "Livrate". `reduce` is pure (tests/agents.store.test.ts); the
// zustand store wraps it.

import { create } from "zustand";
import type { AgentId, StudioEvent } from "../events/types";
import { CHARACTER_OF, CHARACTERS, type CharacterId } from "../layout";

export type CharacterStatus = "idle" | "working" | "done" | "waiting";

/** Long actions that must not interrupt each other: they wait in the character's queue. */
export type CharacterAction =
  /** Walks to another character's desk with a folder and comes back. */
  | { kind: "handoff"; from: AgentId; to: CharacterId; toAgent: AgentId; artifact: string | null }
  /** Handoff between two agents of the same character: a short animation at the desk, no walk. */
  | { kind: "switch_step"; from: AgentId; toAgent: AgentId; artifact: string | null }
  | { kind: "go_to_your_desk"; approvalId: string }
  | { kind: "back_from_your_desk"; approvalId: string }
  | { kind: "celebrate" };

export type BubbleTone = "info" | "log" | "warning" | "error" | "done";

export interface Bubble {
  text: string;
  tone: BubbleTone;
  /** seq of the event that set it: lets the UI restart its fade timer. */
  seq: number;
}

export interface CharacterState {
  id: CharacterId;
  /** The step the character is on (or did last): drives the label of two-step characters. */
  activeAgent: AgentId | null;
  status: CharacterStatus;
  progress: number | null;
  bubble: Bubble | null;
  /** Sticky marker above the head until the next task starts. */
  alert: "warning" | "error" | null;
  lastArtifact: string | null;
  /** Latest messages, newest first (agent panel). */
  recent: StudioEvent[];
  queue: CharacterAction[];
}

export interface PendingApproval {
  approvalId: string;
  agent: AgentId;
  character: CharacterId;
  message: string;
  seq: number;
}

export interface OfficeState {
  jobId: string | null;
  jobRunning: boolean;
  delivered: number;
  characters: Record<CharacterId, CharacterState>;
  /** All events seen, newest last. */
  feed: StudioEvent[];
  warnings: StudioEvent[];
  errors: StudioEvent[];
  pendingApprovals: PendingApproval[];
  lastSeq: number;
}

export const RECENT_PER_CHARACTER = 10;
export const LOCAL_MODEL_AGENTS: readonly AgentId[] = ["transcriber", "diarizer", "vision"];

function initialCharacter(id: CharacterId): CharacterState {
  return {
    id,
    activeAgent: null,
    status: "idle",
    progress: null,
    bubble: null,
    alert: null,
    lastArtifact: null,
    recent: [],
    queue: [],
  };
}

export function initialOffice(delivered = 0): OfficeState {
  return {
    jobId: null,
    jobRunning: false,
    delivered,
    characters: Object.fromEntries(CHARACTERS.map((id) => [id, initialCharacter(id)])) as Record<
      CharacterId,
      CharacterState
    >,
    feed: [],
    warnings: [],
    errors: [],
    pendingApprovals: [],
    lastSeq: -1,
  };
}

function patch(
  state: OfficeState,
  id: CharacterId,
  fn: (c: CharacterState) => Partial<CharacterState>,
): OfficeState {
  const c = state.characters[id];
  return { ...state, characters: { ...state.characters, [id]: { ...c, ...fn(c) } } };
}

export function reduce(state: OfficeState, event: StudioEvent): OfficeState {
  // Events are applied once, in order (replays and a WebSocket snapshot may repeat some).
  if (state.jobId === event.job_id && event.seq <= state.lastSeq) return state;

  const who = CHARACTER_OF[event.agent];
  let next: OfficeState = {
    ...state,
    jobId: event.job_id,
    lastSeq: event.seq,
    feed: [...state.feed, event],
  };
  next = patch(next, who, (c) => ({
    recent: [event, ...c.recent].slice(0, RECENT_PER_CHARACTER),
    lastArtifact: event.artifact ?? c.lastArtifact,
  }));

  const bubble = (tone: BubbleTone): Bubble => ({ text: event.message, tone, seq: event.seq });
  const enqueue = (action: CharacterAction) => (c: CharacterState) => ({ queue: [...c.queue, action] });
  // The character is now on this event's step (a handoff only announces the next one).
  const onStep = { activeAgent: event.agent };

  switch (event.type) {
    case "job_started":
      next = { ...next, jobRunning: true };
      return patch(next, who, () => ({ ...onStep, status: "working", bubble: bubble("info") }));
    case "task_started":
      return patch(next, who, () => ({
        ...onStep,
        status: "working",
        progress: 0,
        alert: null,
        bubble: bubble("info"),
      }));
    case "progress":
      return patch(next, who, (c) => ({
        ...onStep,
        status: "working",
        progress: event.progress ?? c.progress,
        bubble: bubble("info"),
      }));
    case "log":
      return patch(next, who, () => ({ ...onStep, bubble: bubble("log") }));
    case "warning":
      next = { ...next, warnings: [...next.warnings, event] };
      return patch(next, who, () => ({ ...onStep, alert: "warning", bubble: bubble("warning") }));
    case "error":
      next = { ...next, errors: [...next.errors, event] };
      return patch(next, who, () => ({ ...onStep, alert: "error", bubble: bubble("error") }));
    case "task_done":
      return patch(next, who, () => ({ ...onStep, status: "done", progress: 1, bubble: bubble("done") }));
    case "waiting":
      return patch(next, who, () => ({ ...onStep, status: "waiting", bubble: bubble("info") }));
    case "handoff": {
      const toAgent = event.handoff_to;
      if (!toAgent) return next;
      const to = CHARACTER_OF[toAgent];
      const artifact = event.artifact ?? null;
      const action: CharacterAction =
        to === who
          ? { kind: "switch_step", from: event.agent, toAgent, artifact }
          : { kind: "handoff", from: event.agent, to, toAgent, artifact };
      return patch(next, who, (c) => ({ ...enqueue(action)(c), bubble: bubble("info") }));
    }
    case "approval_requested": {
      const id = event.approval_id;
      if (!id) return next;
      next = {
        ...next,
        pendingApprovals: [
          ...next.pendingApprovals,
          { approvalId: id, agent: event.agent, character: who, message: event.message, seq: event.seq },
        ],
      };
      return patch(next, who, (c) => ({
        ...enqueue({ kind: "go_to_your_desk", approvalId: id })(c),
        ...onStep,
        status: "waiting",
        bubble: bubble("info"),
      }));
    }
    case "approval_resolved": {
      const id = event.approval_id;
      if (!id) return next;
      next = { ...next, pendingApprovals: next.pendingApprovals.filter((p) => p.approvalId !== id) };
      return patch(next, who, (c) => ({
        ...enqueue({ kind: "back_from_your_desk", approvalId: id })(c),
        ...onStep,
        status: "working",
        bubble: bubble("done"),
      }));
    }
    case "job_done":
      next = { ...next, jobRunning: false, delivered: next.delivered + 1 };
      return patch(next, who, (c) => ({
        ...enqueue({ kind: "celebrate" })(c),
        ...onStep,
        status: "done",
        bubble: bubble("done"),
      }));
  }
}

/** The character finished the action at the head of its queue. */
export function finishAction(state: OfficeState, id: CharacterId): OfficeState {
  return patch(state, id, (c) => ({ queue: c.queue.slice(1) }));
}

/** The server rack pulses while a local model runs. */
export function isRackActive(state: OfficeState): boolean {
  return CHARACTERS.some((id) => {
    const c = state.characters[id];
    return c.status === "working" && c.activeAgent !== null && LOCAL_MODEL_AGENTS.includes(c.activeAgent);
  });
}

interface OfficeStore extends OfficeState {
  apply: (event: StudioEvent) => void;
  applyMany: (events: StudioEvent[]) => void;
  finishAction: (id: CharacterId) => void;
  /** New job/replay: clears everything except the delivered counter. */
  reset: () => void;
}

export const useOffice = create<OfficeStore>((set) => ({
  ...initialOffice(),
  apply: (event) => set((s) => reduce(s, event)),
  applyMany: (events) => set((s) => events.reduce(reduce, s as OfficeState)),
  finishAction: (id) => set((s) => finishAction(s, id)),
  reset: () => set((s) => initialOffice(s.delivered)),
}));
