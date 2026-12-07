import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { Ajv2020 } from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { describe, expect, it } from "vitest";
import { buildDemoEvents, toJsonl } from "../src/demo/timeline";
import { AGENTS, EVENT_TYPES, MESSAGE_HARD_LIMIT, MESSAGE_SOFT_LIMIT, parseJsonl } from "../src/events/types";

// The schema lives in docs/ and is read in place, never copied.
const schemaPath = fileURLToPath(new URL("../../docs/event.schema.json", import.meta.url));
const schema = JSON.parse(readFileSync(schemaPath, "utf8"));
const demoPath = fileURLToPath(new URL("../public/demo-events.jsonl", import.meta.url));
const demoText = readFileSync(demoPath, "utf8");
const demo = parseJsonl(demoText);

const ajv = new Ajv2020({ allErrors: true, strict: true });
addFormats.default(ajv);
const validate = ajv.compile(schema);

describe("event types mirror docs/event.schema.json", () => {
  it("has the same agents", () => {
    expect([...AGENTS]).toEqual(schema.$defs.agent.enum);
  });
  it("has the same event types", () => {
    expect([...EVENT_TYPES]).toEqual(schema.properties.type.enum);
  });
  it("has the same message limit", () => {
    expect(MESSAGE_HARD_LIMIT).toBe(schema.properties.message.maxLength);
  });
});

describe("public/demo-events.jsonl", () => {
  it("is up to date with src/demo/timeline.ts (npm run demo:events)", () => {
    expect(demoText).toBe(toJsonl(buildDemoEvents()));
  });

  it("validates every line against the schema", () => {
    const failures = demo.flatMap(({ ...event }) => {
      const seq = event.seq;
      return validate(event) ? [] : [{ seq, errors: ajv.errorsText(validate.errors) }];
    });
    expect(failures).toEqual([]);
  });

  it("rejects an event the schema forbids (the validator is really on)", () => {
    expect(validate({ ...demo[0], agent: "michael" })).toBe(false);
    expect(validate({ ...demo[0], extra: 1 })).toBe(false);
    expect(validate({ ...demo[0], ts: "yesterday" })).toBe(false);
  });

  it("has one job and strictly increasing seq and non-decreasing ts", () => {
    expect(new Set(demo.map((e) => e.job_id)).size).toBe(1);
    demo.forEach((e, i) => expect(e.seq).toBe(i));
    for (let i = 1; i < demo.length; i++) {
      expect(Date.parse(demo[i]!.ts)).toBeGreaterThanOrEqual(Date.parse(demo[i - 1]!.ts));
    }
  });

  it("keeps messages within the bubble's recommended length", () => {
    const long = demo.filter((e) => e.message.length > MESSAGE_SOFT_LIMIT).map((e) => e.message);
    expect(long).toEqual([]);
  });

  it("follows the event rules from docs/EVENTS.md", () => {
    expect(demo[0]!.type).toBe("job_started");
    expect(demo.at(-1)!.type).toBe("job_done");
    for (const e of demo) {
      const isApproval = e.type === "approval_requested" || e.type === "approval_resolved";
      expect(e.approval_id != null, `approval_id on seq ${e.seq}`).toBe(isApproval);
      expect(e.handoff_to != null, `handoff_to on seq ${e.seq}`).toBe(e.type === "handoff");
      if (e.type !== "progress") expect(e.progress ?? null).toBeNull();
    }
  });

  it("throttles progress to at most 1/sec per agent", () => {
    const last = new Map<string, number>();
    for (const e of demo.filter((x) => x.type === "progress")) {
      const t = Date.parse(e.ts);
      const prev = last.get(e.agent);
      if (prev !== undefined) expect(t - prev).toBeGreaterThanOrEqual(1000);
      last.set(e.agent, t);
    }
  });

  it("resolves every approval it requests", () => {
    const requested = demo.filter((e) => e.type === "approval_requested").map((e) => e.approval_id);
    const resolved = demo.filter((e) => e.type === "approval_resolved").map((e) => e.approval_id);
    expect(requested.length).toBeGreaterThan(0);
    expect(resolved).toEqual(requested);
  });

  it("covers every event type", () => {
    expect(new Set(demo.map((e) => e.type))).toEqual(new Set(EVENT_TYPES));
  });
});
