// The office state, derived only from events: the state of each agent, the animation queue per
// character, the feed, the warnings for the report panel, pending approvals and "Livrate".
// `reduce` is pure (tested in tests/agents.store.test.ts); the zustand store wraps it.

import { create } from "zustand";
import { AGENTS, type AgentId, type StudioEvent } from "../events/types";

export type AgentStatus = "idle" | "working" | "done" | "waiting";

/** Long actions that must not interrupt each other: they wait in the character's queue. */
export type AgentAction =
  | { kind: "handoff"; to: AgentId; artifact: string | null }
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

export interface AgentState {
  id: AgentId;
  status: AgentStatus;
  progress: number | null;
  bubble: Bubble | null;
  /** Sticky marker above the head until the next task starts. */
  alert: "warning" | "error" | null;
  lastArtifact: string | null;
  /** Latest messages, newest first (agent panel). */
  recent: StudioEvent[];
  queue: AgentAction[];
}

export interface PendingApproval {
  approvalId: string;
  agent: AgentId;
  message: string;
  seq: number;
}

export interface OfficeState {
  jobId: string | null;
  jobRunning: boolean;
  delivered: number;
  agents: Record<AgentId, AgentState>;
  /** All events seen, newest last. */
  feed: StudioEvent[];
  warnings: StudioEvent[];
  errors: StudioEvent[];
  pendingApprovals: PendingApproval[];
  lastSeq: number;
}

export const RECENT_PER_AGENT = 10;
export const LOCAL_MODEL_AGENTS: readonly AgentId[] = ["transcriber", "diarizer", "vision"];

function initialAgent(id: AgentId): AgentState {
  return {
    id,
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
    agents: Object.fromEntries(AGENTS.map((id) => [id, initialAgent(id)])) as Record<AgentId, AgentState>,
    feed: [],
    warnings: [],
    errors: [],
    pendingApprovals: [],
    lastSeq: -1,
  };
}

function patchAgent(state: OfficeState, id: AgentId, patch: (a: AgentState) => Partial<AgentState>): OfficeState {
  const agent = state.agents[id];
  return { ...state, agents: { ...state.agents, [id]: { ...agent, ...patch(agent) } } };
}

export function reduce(state: OfficeState, event: StudioEvent): OfficeState {
  // Events are applied once, in order (replays and a WebSocket snapshot may repeat some).
  if (state.jobId === event.job_id && event.seq <= state.lastSeq) return state;

  let next: OfficeState = {
    ...state,
    jobId: event.job_id,
    lastSeq: event.seq,
    feed: [...state.feed, event],
  };
  next = patchAgent(next, event.agent, (a) => ({
    recent: [event, ...a.recent].slice(0, RECENT_PER_AGENT),
    lastArtifact: event.artifact ?? a.lastArtifact,
  }));

  const bubble = (tone: BubbleTone): Bubble => ({ text: event.message, tone, seq: event.seq });
  const enqueue = (action: AgentAction) => (a: AgentState) => ({ queue: [...a.queue, action] });

  switch (event.type) {
    case "job_started":
      next = { ...next, jobRunning: true };
      return patchAgent(next, event.agent, () => ({ status: "working", bubble: bubble("info") }));
    case "task_started":
      return patchAgent(next, event.agent, () => ({
        status: "working",
        progress: 0,
        alert: null,
        bubble: bubble("info"),
      }));
    case "progress":
      return patchAgent(next, event.agent, (a) => ({
        status: "working",
        progress: event.progress ?? a.progress,
        bubble: bubble("info"),
      }));
    case "log":
      return patchAgent(next, event.agent, () => ({ bubble: bubble("log") }));
    case "warning":
      next = { ...next, warnings: [...next.warnings, event] };
      return patchAgent(next, event.agent, () => ({ alert: "warning", bubble: bubble("warning") }));
    case "error":
      next = { ...next, errors: [...next.errors, event] };
      return patchAgent(next, event.agent, () => ({ alert: "error", bubble: bubble("error") }));
    case "task_done":
      return patchAgent(next, event.agent, () => ({ status: "done", progress: 1, bubble: bubble("done") }));
    case "waiting":
      return patchAgent(next, event.agent, () => ({ status: "waiting", bubble: bubble("info") }));
    case "handoff":
      if (!event.handoff_to) return next;
      return patchAgent(next, event.agent, (a) => ({
        ...enqueue({ kind: "handoff", to: event.handoff_to!, artifact: event.artifact ?? null })(a),
        bubble: bubble("info"),
      }));
    case "approval_requested": {
      const id = event.approval_id;
      if (!id) return next;
      next = {
        ...next,
        pendingApprovals: [
          ...next.pendingApprovals,
          { approvalId: id, agent: event.agent, message: event.message, seq: event.seq },
        ],
      };
      return patchAgent(next, event.agent, (a) => ({
        ...enqueue({ kind: "go_to_your_desk", approvalId: id })(a),
        status: "waiting",
        bubble: bubble("info"),
      }));
    }
    case "approval_resolved": {
      const id = event.approval_id;
      if (!id) return next;
      next = { ...next, pendingApprovals: next.pendingApprovals.filter((p) => p.approvalId !== id) };
      return patchAgent(next, event.agent, (a) => ({
        ...enqueue({ kind: "back_from_your_desk", approvalId: id })(a),
        status: "working",
        bubble: bubble("done"),
      }));
    }
    case "job_done":
      next = { ...next, jobRunning: false, delivered: next.delivered + 1 };
      return patchAgent(next, event.agent, (a) => ({
        ...enqueue({ kind: "celebrate" })(a),
        status: "done",
        bubble: bubble("done"),
      }));
  }
}

/** The character finished the action at the head of its queue. */
export function finishAction(state: OfficeState, id: AgentId): OfficeState {
  return patchAgent(state, id, (a) => ({ queue: a.queue.slice(1) }));
}

/** The server rack pulses while a local model runs. */
export function isRackActive(state: OfficeState): boolean {
  return LOCAL_MODEL_AGENTS.some((id) => state.agents[id].status === "working");
}

interface OfficeStore extends OfficeState {
  apply: (event: StudioEvent) => void;
  applyMany: (events: StudioEvent[]) => void;
  finishAction: (id: AgentId) => void;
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
