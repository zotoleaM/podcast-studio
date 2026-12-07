import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ReplayPlayer } from "../src/events/player";
import type { StudioEvent } from "../src/events/types";
import { ev, resetSeq } from "./helpers";

function setup(events: StudioEvent[], opts: Partial<ConstructorParameters<typeof ReplayPlayer>[1]> = {}) {
  const seen: number[] = [];
  const player = new ReplayPlayer(events, { onEvent: (e) => seen.push(e.seq), ...opts });
  return { player, seen };
}

beforeEach(() => {
  resetSeq();
  vi.useFakeTimers();
});
afterEach(() => vi.useRealTimers());

describe("ReplayPlayer", () => {
  const timeline = () => [ev("manager", "job_started", 0), ev("reception", "task_started", 10), ev("reception", "task_done", 20)];

  it("plays in the recorded time at 1×", () => {
    const { player, seen } = setup(timeline());
    player.play();
    vi.advanceTimersByTime(0);
    expect(seen).toEqual([0]);
    vi.advanceTimersByTime(9_999);
    expect(seen).toEqual([0]);
    vi.advanceTimersByTime(1);
    expect(seen).toEqual([0, 1]);
    vi.advanceTimersByTime(10_000);
    expect(seen).toEqual([0, 1, 2]);
    expect(player.state().playing).toBe(false);
  });

  it.each([4, 16] as const)("is %i× faster", (speed) => {
    const { player, seen } = setup(timeline(), { speed });
    player.play();
    vi.advanceTimersByTime(20_000 / speed);
    expect(seen).toEqual([0, 1, 2]);
  });

  it("changes speed mid-way without jumping", () => {
    const { player, seen } = setup(timeline());
    player.play();
    vi.advanceTimersByTime(5_000); // virtual 5 s
    player.setSpeed(16);
    vi.advanceTimersByTime(312); // virtual 9.992 s
    expect(seen).toEqual([0]);
    vi.advanceTimersByTime(1);
    expect(seen).toEqual([0, 1]);
  });

  it("pauses and resumes", () => {
    const { player, seen } = setup(timeline());
    player.play();
    vi.advanceTimersByTime(5_000);
    player.pause();
    vi.advanceTimersByTime(60_000);
    expect(seen).toEqual([0]);
    player.play();
    vi.advanceTimersByTime(5_000);
    expect(seen).toEqual([0, 1]);
  });

  const withApproval = () => [
    ev("vision", "approval_requested", 0, { approval_id: "m1" }),
    ev("captioner", "waiting", 2),
    ev("vision", "approval_resolved", 10, { approval_id: "m1" }),
    ev("vision", "task_done", 12),
  ];

  it("holds before an unanswered approval_resolved, still playing what comes before", () => {
    const { player, seen } = setup(withApproval());
    player.play();
    vi.advanceTimersByTime(60_000);
    expect(seen).toEqual([0, 1]);
    expect(player.state().holdingFor).toBe("m1");
    player.answer("m1");
    vi.advanceTimersByTime(0);
    expect(seen).toEqual([0, 1, 2]);
    expect(player.state().holdingFor).toBeNull();
    vi.advanceTimersByTime(2_000);
    expect(seen).toEqual([0, 1, 2, 3]);
  });

  it("does not hold if answered early", () => {
    const { player, seen } = setup(withApproval());
    player.play();
    vi.advanceTimersByTime(1_000);
    player.answer("m1");
    vi.advanceTimersByTime(9_000);
    expect(seen).toEqual([0, 1, 2]);
  });

  it("never holds with autoApprove, and releases a hold when switched on", () => {
    const a = setup(withApproval(), { autoApprove: true });
    a.player.play();
    vi.advanceTimersByTime(12_000);
    expect(a.seen).toEqual([0, 1, 2, 3]);

    resetSeq();
    const b = setup(withApproval());
    b.player.play();
    vi.advanceTimersByTime(30_000);
    expect(b.player.state().holdingFor).toBe("m1");
    b.player.setAutoApprove(true);
    vi.advanceTimersByTime(2_000);
    expect(b.seen).toEqual([0, 1, 2, 3]);
  });

  it("restarts from the beginning", () => {
    const { player, seen } = setup(timeline());
    player.play();
    vi.advanceTimersByTime(20_000);
    player.restart();
    player.play();
    vi.advanceTimersByTime(0);
    expect(seen).toEqual([0, 1, 2, 0]);
  });
});
