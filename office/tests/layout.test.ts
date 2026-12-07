import { describe, expect, it } from "vitest";
import { AGENTS } from "../src/events/types";
import { CHARACTER_OF, CHARACTERS, DESKS, FLOW_PATH, labelFor, PEOPLE, STEP_LABEL } from "../src/layout";

describe("agent → character mapping", () => {
  it("gives every agent from the schema exactly one character", () => {
    const played = CHARACTERS.flatMap((c) => PEOPLE[c].agents);
    expect([...played].sort()).toEqual([...AGENTS].sort());
    for (const a of AGENTS) expect(PEOPLE[CHARACTER_OF[a]].agents).toContain(a);
  });

  it("has 8 characters, each with a desk", () => {
    expect(CHARACTERS).toHaveLength(8);
    for (const c of CHARACTERS) expect(DESKS[c]).toBeDefined();
  });

  it("matches the agreed mapping", () => {
    expect(CHARACTER_OF).toEqual({
      reception: "ana",
      transcriber: "ioana",
      captioner: "ioana",
      diarizer: "radu",
      vision: "radu",
      editor: "victor",
      clipper: "elena",
      copywriter: "elena",
      producer: "andrei",
      manager: "matei",
      analyst: "dana",
    });
  });

  it("has a step label for every agent", () => {
    for (const a of AGENTS) expect(STEP_LABEL[a]).toBeTruthy();
  });
});

describe("labelFor", () => {
  it("shows the current step for two-step characters", () => {
    expect(labelFor("radu", "vision")).toBe("Radu · Viziune");
    expect(labelFor("radu", "diarizer")).toBe("Radu · Cine vorbește");
    expect(labelFor("ioana", "captioner")).toBe("Ioana · Subtitrări");
    expect(labelFor("elena", "copywriter")).toBe("Elena · Texte");
  });

  it("shows the whole role when idle", () => {
    expect(labelFor("ioana", null)).toBe("Ioana · Transcriere și subtitrări");
    expect(labelFor("elena", null)).toBe("Elena · Shorts și texte");
  });

  it("shows the role of one-step characters", () => {
    expect(labelFor("victor", "editor")).toBe("Victor · Montaj");
    expect(labelFor("matei", null)).toBe("Matei · Manager");
  });
});

describe("the road through the office", () => {
  it("visits the desks in flow order", () => {
    const order = ["ana", "ioana", "radu", "victor", "elena", "andrei", "matei"] as const;
    // the closest road point to each desk must come later than the previous desk's
    const nearest = (c: (typeof order)[number]) => {
      const [x, z] = DESKS[c].pos;
      let best = 0;
      FLOW_PATH.forEach(([px, pz], i) => {
        const [bx, bz] = FLOW_PATH[best]!;
        if (Math.hypot(px - x, pz - z) < Math.hypot(bx - x, bz - z)) best = i;
      });
      return best;
    };
    const idx = order.map(nearest);
    expect([...idx].sort((a, b) => a - b)).toEqual(idx);
    expect(new Set(idx).size).toBe(idx.length);
  });
});
