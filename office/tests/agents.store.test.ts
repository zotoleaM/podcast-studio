import { beforeEach, describe, expect, it } from "vitest";
import { buildDemoEvents } from "../src/demo/timeline";
import { finishAction, initialOffice, isRackActive, reduce, type OfficeState } from "../src/store/agents";
import { ev, resetSeq } from "./helpers";

const run = (events: ReturnType<typeof ev>[], from: OfficeState = initialOffice()) => events.reduce(reduce, from);

beforeEach(resetSeq);

describe("reduce", () => {
  it("applies an agent's events to its character", () => {
    let s = run([ev("transcriber", "task_started", 0)]);
    expect(s.characters.ioana.status).toBe("working");
    expect(s.characters.ioana.activeAgent).toBe("transcriber");
    expect(s.characters.ioana.progress).toBe(0);
    s = run([ev("transcriber", "progress", 1, { progress: 0.4 })], s);
    expect(s.characters.ioana.progress).toBe(0.4);
    s = run([ev("transcriber", "task_done", 2, { artifact: "transcript.json" })], s);
    expect(s.characters.ioana.status).toBe("done");
    expect(s.characters.ioana.lastArtifact).toBe("transcript.json");
    // the same character's second step
    s = run([ev("captioner", "task_started", 3)], s);
    expect(s.characters.ioana.activeAgent).toBe("captioner");
    expect(s.characters.ioana.status).toBe("working");
  });

  it("ignores events it has already applied (same job, seq not newer)", () => {
    const e = ev("reception", "warning", 0);
    const s = run([e, e]);
    expect(s.warnings).toHaveLength(1);
    expect(s.feed).toHaveLength(1);
  });

  it("collects warnings and errors and keeps the alert until the next task", () => {
    let s = run([ev("producer", "task_started", 0), ev("producer", "error", 1), ev("producer", "warning", 2)]);
    expect(s.errors).toHaveLength(1);
    expect(s.warnings).toHaveLength(1);
    expect(s.characters.andrei.alert).toBe("warning");
    s = run([ev("producer", "log", 3)], s);
    expect(s.characters.andrei.alert).toBe("warning");
    s = run([ev("producer", "task_started", 4)], s);
    expect(s.characters.andrei.alert).toBeNull();
  });

  it("walks for a handoff to another character, but only switches step for its own", () => {
    const s = run([
      ev("diarizer", "handoff", 0, { handoff_to: "vision", artifact: "speakers.json" }),
      ev("vision", "handoff", 1, { handoff_to: "captioner", artifact: "vision.json" }),
    ]);
    expect(s.characters.radu.queue).toEqual([
      { kind: "switch_step", from: "diarizer", toAgent: "vision", artifact: "speakers.json" },
      { kind: "handoff", from: "vision", to: "ioana", toAgent: "captioner", artifact: "vision.json" },
    ]);
  });

  it("queues long actions in order and does not let progress interrupt them", () => {
    let s = run([
      ev("vision", "handoff", 0, { handoff_to: "editor" }),
      ev("vision", "approval_requested", 1, { approval_id: "a1" }),
      ev("vision", "progress", 2, { progress: 0.5 }),
      ev("vision", "approval_resolved", 3, { approval_id: "a1" }),
    ]);
    expect(s.characters.radu.queue.map((a) => a.kind)).toEqual(["handoff", "go_to_your_desk", "back_from_your_desk"]);
    expect(s.characters.radu.progress).toBe(0.5);
    s = finishAction(s, "radu");
    expect(s.characters.radu.queue.map((a) => a.kind)).toEqual(["go_to_your_desk", "back_from_your_desk"]);
  });

  it("tracks pending approvals with their character", () => {
    let s = run([ev("clipper", "approval_requested", 0, { approval_id: "shorts-1" })]);
    expect(s.pendingApprovals.map((p) => [p.approvalId, p.character])).toEqual([["shorts-1", "elena"]]);
    s = run([ev("clipper", "approval_resolved", 1, { approval_id: "shorts-1" })], s);
    expect(s.pendingApprovals).toEqual([]);
  });

  it("counts deliveries and keeps the counter across resets", () => {
    const s = run([ev("manager", "job_started", 0), ev("manager", "job_done", 1)]);
    expect(s.delivered).toBe(1);
    expect(s.jobRunning).toBe(false);
    expect(s.characters.matei.queue).toEqual([{ kind: "celebrate" }]);
    expect(initialOffice(s.delivered).delivered).toBe(1);
  });

  it("keeps a bounded list of recent messages per character", () => {
    const s = run(Array.from({ length: 15 }, (_, i) => ev(i % 2 ? "clipper" : "copywriter", "log", i)));
    expect(s.characters.elena.recent).toHaveLength(10);
    expect(s.characters.elena.recent[0]!.seq).toBe(14);
  });

  it("pulses the rack only while a local model step runs", () => {
    let s = run([ev("captioner", "task_started", 0)]);
    expect(isRackActive(s)).toBe(false);
    s = run([ev("diarizer", "task_started", 1)], s);
    expect(isRackActive(s)).toBe(true);
    s = run([ev("diarizer", "task_done", 2)], s);
    expect(isRackActive(s)).toBe(false);
  });

  it("ends the demo job delivered, with nothing pending", () => {
    const s = buildDemoEvents().reduce(reduce, initialOffice());
    expect(s.delivered).toBe(1);
    expect(s.pendingApprovals).toEqual([]);
    expect(s.warnings.length).toBeGreaterThan(0);
    expect(s.characters.dana.status).toBe("idle");
  });
});
