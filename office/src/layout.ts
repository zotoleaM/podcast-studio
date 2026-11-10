// Who is who in the office and where everything is.
//
// The pipeline has 11 agents (ids in docs/EVENTS.md); the office has 8 characters. Some
// characters do two consecutive steps: events keep the agent id, and the office maps it to the
// character here. The label above the head shows the current step.
//
// Units are metres. x → right, z → towards the camera; the camera looks from +x +z, so the two
// walls are at the back (z = -FLOOR.d/2) and on the left (x = -FLOOR.w/2). The desks follow the
// job's flow like a road through the office: entrance → Ana → Ioana → Radu → Victor → Elena →
// Andrei → Matei (glass office) → the „Livrate” shelf. Dana sits off the road, by her charts.

import { AGENTS, type AgentId } from "./events/types";

export type Vec2 = readonly [x: number, z: number];

export const CHARACTERS = ["ana", "ioana", "radu", "victor", "elena", "andrei", "matei", "dana"] as const;
export type CharacterId = (typeof CHARACTERS)[number];

export interface Person {
  name: string;
  /** The whole job, in Romanian (label when idle). */
  role: string;
  /** The agents this character plays, in pipeline order. */
  agents: readonly AgentId[];
  shirt: string;
  hair: string;
}

export const PEOPLE: Record<CharacterId, Person> = {
  ana: { name: "Ana", role: "Recepție", agents: ["reception"], shirt: "#e07a5f", hair: "#7a4a2a" },
  ioana: {
    name: "Ioana",
    role: "Transcriere și subtitrări",
    agents: ["transcriber", "captioner"],
    shirt: "#81b29a",
    hair: "#2e2018",
  },
  radu: { name: "Radu", role: "Cine vorbește", agents: ["diarizer", "vision"], shirt: "#f2cc8f", hair: "#1f1a17" },
  victor: { name: "Victor", role: "Montaj", agents: ["editor"], shirt: "#4f7c6b", hair: "#2a2a2a" },
  elena: {
    name: "Elena",
    role: "Shorts și texte",
    agents: ["clipper", "copywriter"],
    shirt: "#e9a03b",
    hair: "#3a2416",
  },
  andrei: { name: "Andrei", role: "Randare", agents: ["producer"], shirt: "#8d6e63", hair: "#151515" },
  matei: { name: "Matei", role: "Manager", agents: ["manager"], shirt: "#3d5a80", hair: "#3b2a20" },
  dana: { name: "Dana", role: "Analiză", agents: ["analyst"], shirt: "#5c6bc0", hair: "#4b2e1e" },
};

/** The step each agent stands for, in Romanian (label while the character is on it). */
export const STEP_LABEL: Record<AgentId, string> = {
  reception: "Recepție",
  transcriber: "Transcriere",
  captioner: "Subtitrări",
  diarizer: "Cine vorbește",
  vision: "Viziune",
  editor: "Montaj",
  clipper: "Shorts",
  copywriter: "Texte",
  producer: "Randare",
  manager: "Manager",
  analyst: "Analiză",
};

export const CHARACTER_OF: Record<AgentId, CharacterId> = Object.fromEntries(
  CHARACTERS.flatMap((c) => PEOPLE[c].agents.map((a) => [a, c] as const)),
) as Record<AgentId, CharacterId>;

// Fail fast if an agent from the schema has no character (tests check this too).
for (const a of AGENTS) {
  if (!CHARACTER_OF[a]) throw new Error(`agent ${a} has no character in layout.ts`);
}

/** „Radu · Viziune” while on a step of a two-step character, otherwise „Victor · Montaj”. */
export function labelFor(id: CharacterId, activeAgent: AgentId | null): string {
  const p = PEOPLE[id];
  const step = p.agents.length > 1 && activeAgent && p.agents.includes(activeAgent) ? STEP_LABEL[activeAgent] : p.role;
  return `${p.name} · ${step}`;
}

export const FLOOR = { w: 26, d: 20 } as const;
export const WALL_HEIGHT = 3.2;

export interface DeskSpot {
  /** Centre of the desk top. */
  pos: Vec2;
  /** Rotation around Y (radians); 0 = the person sits on -z and faces +z (the camera side). */
  rot: number;
  kind: "desk" | "glass" | "reception";
}

export const ENTRANCE: Vec2 = [11.6, 8.8];

export const DESKS: Record<CharacterId, DeskSpot> = {
  ana: { pos: [9.4, 5.8], rot: 0, kind: "reception" },
  ioana: { pos: [4.6, 5.4], rot: 0, kind: "desk" },
  radu: { pos: [-0.2, 5.4], rot: 0, kind: "desk" },
  victor: { pos: [-5.8, 2.2], rot: Math.PI / 6, kind: "desk" },
  elena: { pos: [-2.4, -3.4], rot: 0, kind: "desk" },
  andrei: { pos: [2.4, -3.4], rot: 0, kind: "desk" },
  matei: { pos: [9.0, -6.6], rot: 0, kind: "glass" },
  dana: { pos: [-10.6, 6.2], rot: Math.PI / 2, kind: "desk" },
};

/** „Biroul tău”: the empty desk where agents come for a decision, in the middle of the road's bend. */
export const YOUR_DESK: DeskSpot = { pos: [3.2, 0.9], rot: Math.PI, kind: "desk" };

/** Matei's glass office: the back-right corner, from GLASS.x to the floor edge, up to GLASS.z. */
export const GLASS = { x: 6.4, z: -4.2, doorFrom: 6.6, doorTo: 7.8 } as const;
export const DELIVERED_SHELF: Vec2 = [11.0, -9.4];
export const SERVER_RACK: Vec2 = [-9.6, -9.1];
/** Dana's wall with the charts (agreement score, shorts statistics). */
export const CHART_WALL: Vec2 = [-12.9, 6.2];

/**
 * The road on the floor, in flow order: in front of each desk, then into the glass office and
 * to the shelf. Characters walk along it (waypoints, not pathfinding).
 */
export const FLOW_PATH: readonly Vec2[] = [
  ENTRANCE,
  [9.4, 7.4], // Ana
  [4.6, 7.0], // Ioana
  [-0.2, 7.0], // Radu
  [-4.6, 4.6], // Victor
  [-5.2, -1.6], // the bend
  [-2.4, -1.7], // Elena
  [2.4, -1.7], // Andrei
  [7.2, -3.2], // in front of the glass door
  [7.2, -5.2], // through the door
  [9.0, -5.2], // Matei
  [11.4, -5.4],
  [11.2, -8.6], // the shelf
];

export const PLANTS: readonly Vec2[] = [
  [-12.2, -9.2],
  [5.8, -9.3],
  [-12.2, 9.0],
  [12.2, 4.0],
  [-7.6, -5.8],
  [-2.6, 8.8],
];

/** Where the person sits relative to a desk: 0.85 m behind it, on its local -z. */
export function seatOf(desk: DeskSpot, offset = 0.85): Vec2 {
  const [x, z] = desk.pos;
  return [x - Math.sin(desk.rot) * offset, z - Math.cos(desk.rot) * offset];
}

export const STUDIO_NAME = "Podcast Studio";
