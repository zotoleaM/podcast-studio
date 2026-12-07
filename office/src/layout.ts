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
  /** The agents this character plays, in pipeline order. Colours: CHARACTER_COLORS in theme.ts. */
  agents: readonly AgentId[];
}

export const PEOPLE: Record<CharacterId, Person> = {
  ana: { name: "Ana", role: "Recepție", agents: ["reception"] },
  ioana: {
    name: "Ioana",
    role: "Transcriere și subtitrări",
    agents: ["transcriber", "captioner"],
  },
  radu: { name: "Radu", role: "Cine vorbește", agents: ["diarizer", "vision"] },
  victor: { name: "Victor", role: "Montaj", agents: ["editor"] },
  elena: {
    name: "Elena",
    role: "Shorts și texte",
    agents: ["clipper", "copywriter"],
  },
  andrei: { name: "Andrei", role: "Randare", agents: ["producer"] },
  matei: { name: "Matei", role: "Manager", agents: ["manager"] },
  dana: { name: "Dana", role: "Analiză", agents: ["analyst"] },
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

export const FLOOR = { w: 20, d: 15 } as const;
export const WALL_HEIGHT = 3.2;

export interface DeskSpot {
  /** Centre of the desk top. */
  pos: Vec2;
  /**
   * Rotation around Y (radians). 0 = the person sits on local -z and faces +z. Most desks use
   * PI: the person sits on the camera side with their back to us, so the live screen faces us.
   */
  rot: number;
  kind: "desk" | "glass" | "reception";
}

export const ENTRANCE: Vec2 = [8.8, 6.6];

const BACK = Math.PI;

export const DESKS: Record<CharacterId, DeskSpot> = {
  ana: { pos: [7.2, 4.4], rot: -Math.PI / 2, kind: "reception" },
  ioana: { pos: [3.2, 4.0], rot: BACK, kind: "desk" },
  radu: { pos: [-0.8, 4.0], rot: BACK, kind: "desk" },
  victor: { pos: [-5.6, 1.6], rot: BACK + 0.5, kind: "desk" },
  elena: { pos: [-2.6, -2.6], rot: BACK, kind: "desk" },
  andrei: { pos: [1.2, -2.6], rot: BACK, kind: "desk" },
  matei: { pos: [7.2, -6.0], rot: BACK, kind: "glass" },
  dana: { pos: [-8.0, 4.6], rot: BACK, kind: "desk" },
};

/** „Biroul tău”: the empty desk where agents come for a decision, in the middle of the road's bend. */
export const YOUR_DESK: DeskSpot = { pos: [1.8, 1.4], rot: BACK, kind: "desk" };

/** Matei's glass office: the back-right corner, from GLASS.x to the floor edge, up to GLASS.z. */
export const GLASS = { x: 4.4, z: -3.6, doorFrom: 4.5, doorTo: 5.6 } as const;
export const DELIVERED_SHELF: Vec2 = [8.9, -7.25];
export const SERVER_RACK: Vec2 = [-9.4, -7.0];
/** Dana's wall with the charts (agreement score, shorts statistics). */
export const CHART_WALL: Vec2 = [-9.95, 4.6];
/** The coffee corner on the back wall, behind Elena: sofa, low table, rug, the counter. */
export const COFFEE = { sofa: [-5.6, -6.95] as Vec2, counter: [-1.8, -7.18] as Vec2 } as const;
/** Victor's whiteboard with the notes, next to his desk. */
export const WHITEBOARD: Vec2 = [-7.9, 0.2];

/**
 * The road on the floor, in flow order: in front of each desk, then into the glass office and
 * to the shelf. Characters walk along it (waypoints, not pathfinding).
 */
export const FLOW_PATH: readonly Vec2[] = [
  ENTRANCE,
  [6.0, 6.0], // Ana, in front of the counter
  [3.2, 5.9], // Ioana
  [-0.8, 5.9], // Radu
  [-3.6, 4.0], // Victor
  [-3.9, -0.9], // the bend
  [-2.6, -0.9], // Elena
  [1.2, -0.9], // Andrei
  [5.05, -2.6], // in front of the glass door
  [5.05, -4.2], // through the door
  [7.2, -4.2], // Matei
  [9.3, -4.4],
  [9.2, -6.4], // the shelf
];

export type PlantKind = "monstera" | "ficus" | "snake" | "small";
export const PLANTS: readonly { at: Vec2; kind: PlantKind; scale?: number }[] = [
  { at: [-7.9, -6.9], kind: "monstera", scale: 1.15 },
  { at: [-9.3, 6.8], kind: "ficus" },
  { at: [9.4, 2.4], kind: "ficus", scale: 0.9 },
  { at: [3.95, -3.2], kind: "snake" },
  { at: [-9.4, -3.0], kind: "snake", scale: 0.9 },
  { at: [-3.4, 6.9], kind: "monstera", scale: 0.8 },
  { at: [9.5, -2.9], kind: "snake", scale: 0.8 },
];

/** Where the person sits relative to a desk: 0.85 m behind it, on its local -z. */
export function seatOf(desk: DeskSpot, offset = 0.85): Vec2 {
  const [x, z] = desk.pos;
  return [x - Math.sin(desk.rot) * offset, z - Math.cos(desk.rot) * offset];
}

export const STUDIO_NAME = "Podcast Studio";
