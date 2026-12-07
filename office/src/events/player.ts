// Plays a recorded job (a list of StudioEvent) in "virtual time" taken from the events' ts,
// at 1×, 4× or 16×. Approvals: when the next event is the approval_resolved of an approval the
// user has not answered yet, the player holds before it; answering releases it immediately.
// With autoApprove (like --yes) it never holds.

import type { StudioEvent } from "./types";

export type Speed = 1 | 4 | 16;
export const SPEEDS: readonly Speed[] = [1, 4, 16];

export interface PlayerOptions {
  onEvent: (event: StudioEvent) => void;
  /** Called whenever playing/holding/position changes. */
  onState?: (state: PlayerState) => void;
  speed?: Speed;
  autoApprove?: boolean;
  /** Injectable for tests; defaults to Date.now. */
  now?: () => number;
}

export interface PlayerState {
  playing: boolean;
  speed: Speed;
  autoApprove: boolean;
  /** approval_id the player is holding for, if any. */
  holdingFor: string | null;
  /** Number of events already emitted. */
  position: number;
  total: number;
  /** Virtual ms since the first event. */
  elapsedMs: number;
  durationMs: number;
}

export class ReplayPlayer {
  private readonly events: StudioEvent[];
  private readonly offsets: number[];
  private readonly opts: PlayerOptions;
  private readonly now: () => number;
  private index = 0;
  private speed: Speed;
  private autoApprove: boolean;
  private playing = false;
  private holdingFor: string | null = null;
  private readonly answered = new Set<string>();
  /** Virtual time at `baseReal`. */
  private baseVirtual = 0;
  private baseReal = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;

  constructor(events: StudioEvent[], opts: PlayerOptions) {
    this.events = events;
    const t0 = events.length > 0 ? Date.parse(events[0]!.ts) : 0;
    this.offsets = events.map((e) => Date.parse(e.ts) - t0);
    this.opts = opts;
    this.now = opts.now ?? Date.now;
    this.speed = opts.speed ?? 1;
    this.autoApprove = opts.autoApprove ?? false;
  }

  state(): PlayerState {
    return {
      playing: this.playing,
      speed: this.speed,
      autoApprove: this.autoApprove,
      holdingFor: this.holdingFor,
      position: this.index,
      total: this.events.length,
      elapsedMs: this.virtualNow(),
      durationMs: this.offsets.at(-1) ?? 0,
    };
  }

  play(): void {
    if (this.playing) return;
    this.playing = true;
    this.baseReal = this.now();
    this.schedule();
    this.notify();
  }

  pause(): void {
    if (!this.playing) return;
    this.baseVirtual = this.virtualNow();
    this.playing = false;
    this.clearTimer();
    this.notify();
  }

  setSpeed(speed: Speed): void {
    this.rebase();
    this.speed = speed;
    this.schedule();
    this.notify();
  }

  setAutoApprove(on: boolean): void {
    this.autoApprove = on;
    if (on && this.holdingFor) this.answer(this.holdingFor);
    else this.notify();
  }

  /** The user answered an approval (from the card). */
  answer(approvalId: string): void {
    this.answered.add(approvalId);
    if (this.holdingFor !== approvalId) return;
    this.holdingFor = null;
    // Jump to the resolution so it plays right away instead of after the recorded wait.
    const next = this.offsets[this.index];
    if (next !== undefined) this.baseVirtual = Math.max(this.baseVirtual, next);
    this.baseReal = this.now();
    this.schedule();
    this.notify();
  }

  /** Back to the start; the caller resets its own state (the store). */
  restart(): void {
    this.clearTimer();
    this.index = 0;
    this.baseVirtual = 0;
    this.baseReal = this.now();
    this.holdingFor = null;
    this.answered.clear();
    if (this.playing) this.schedule();
    this.notify();
  }

  dispose(): void {
    this.clearTimer();
    this.playing = false;
  }

  private virtualNow(): number {
    if (!this.playing || this.holdingFor) return this.baseVirtual;
    return this.baseVirtual + (this.now() - this.baseReal) * this.speed;
  }

  private rebase(): void {
    this.baseVirtual = this.virtualNow();
    this.baseReal = this.now();
  }

  private clearTimer(): void {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
  }

  private shouldHold(event: StudioEvent): boolean {
    return (
      !this.autoApprove &&
      event.type === "approval_resolved" &&
      event.approval_id != null &&
      !this.answered.has(event.approval_id)
    );
  }

  private schedule(): void {
    this.clearTimer();
    if (!this.playing || this.holdingFor) return;
    const next = this.offsets[this.index];
    if (next === undefined) return;
    const delay = Math.max(0, (next - this.virtualNow()) / this.speed);
    this.timer = setTimeout(() => this.flush(), delay);
  }

  /** Emits every event that is due, then schedules the next one. */
  private flush(): void {
    this.timer = null;
    const vNow = this.virtualNow();
    let emitted = false;
    while (this.index < this.events.length && this.offsets[this.index]! <= vNow) {
      const event = this.events[this.index]!;
      if (this.shouldHold(event)) {
        this.baseVirtual = this.offsets[this.index]!;
        this.baseReal = this.now();
        this.holdingFor = event.approval_id!;
        break;
      }
      this.index++;
      emitted = true;
      this.opts.onEvent(event);
    }
    if (this.index >= this.events.length) {
      this.baseVirtual = this.offsets.at(-1) ?? 0;
      this.playing = false;
    }
    this.schedule();
    if (emitted || this.holdingFor || !this.playing) this.notify();
  }

  private notify(): void {
    this.opts.onState?.(this.state());
  }
}
