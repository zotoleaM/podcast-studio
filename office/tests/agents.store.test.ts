import { beforeEach, describe, expect, it } from "vitest";
import { buildDemoEvents } from "../src/demo/timeline";
import { finishAction, initialOffice, isRackActive, reduce, type OfficeState } from "../src/store/agents";
import { ev, resetSeq } from "./helpers";

const run = (events: ReturnType<typeof ev>[], from: OfficeState = initialOffice()) => events.reduce(reduce, from);

beforeEach(resetSeq);

describe("reduce", () => {
  it("drives status and progress through a task", () => {
    let s = run([ev("transcriber", "task_started", 0)]);
    expect(s.agents.transcriber.status).toBe("working");
    expect(s.agents.transcriber.progress).toBe(0);
    s = run([ev("transcriber", "progress", 1, { progress: 0.4 })], s);
    expect(s.agents.transcriber.progress).toBe(0.4);
    s = run([ev("transcriber", "task_done", 2, { artifact: "transcript.json" })], s);
    expect(s.agents.transcriber.status).toBe("done");
    expect(s.agents.transcriber.lastArtifact).toBe("transcript.json");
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
    expect(s.agents.producer.alert).toBe("warning");
    s = run([ev("producer", "log", 3)], s);
    expect(s.agents.producer.alert).toBe("warning");
    s = run([ev("producer", "task_started", 4)], s);
    expect(s.agents.producer.alert).toBeNull();
  });

  it("queues long actions in order and does not let progress interrupt them", () => {
    let s = run([
      ev("vision", "handoff", 0, { handoff_to: "captioner", artifact: "vision.json" }),
      ev("vision", "approval_requested", 1, { approval_id: "a1" }),
      ev("vision", "progress", 2, { progress: 0.5 }),
      ev("vision", "approval_resolved", 3, { approval_id: "a1" }),
    ]);
    expect(s.agents.vision.queue.map((a) => a.kind)).toEqual(["handoff", "go_to_your_desk", "back_from_your_desk"]);
    expect(s.agents.vision.progress).toBe(0.5);
    s = finishAction(s, "vision");
    expect(s.agents.vision.queue.map((a) => a.kind)).toEqual(["go_to_your_desk", "back_from_your_desk"]);
  });

  it("tracks pending approvals", () => {
    let s = run([ev("clipper", "approval_requested", 0, { approval_id: "shorts-1" })]);
    expect(s.pendingApprovals.map((p) => p.approvalId)).toEqual(["shorts-1"]);
    s = run([ev("clipper", "approval_resolved", 1, { approval_id: "shorts-1" })], s);
    expect(s.pendingApprovals).toEqual([]);
  });

  it("counts deliveries and keeps the counter across resets", () => {
    const s = run([ev("manager", "job_started", 0), ev("manager", "job_done", 1)]);
    expect(s.delivered).toBe(1);
    expect(s.jobRunning).toBe(false);
    expect(s.agents.manager.queue).toEqual([{ kind: "celebrate" }]);
    expect(initialOffice(s.delivered).delivered).toBe(1);
  });

  it("keeps a bounded list of recent messages per agent", () => {
    const s = run(Array.from({ length: 15 }, (_, i) => ev("editor", "log", i)));
    expect(s.agents.editor.recent).toHaveLength(10);
    expect(s.agents.editor.recent[0]!.seq).toBe(14);
  });

  it("pulses the rack only while a local model runs", () => {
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
    expect(s.agents.analyst.status).toBe("idle");
  });
});
