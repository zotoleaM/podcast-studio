// Where everything is in the office, and who is who (characters from docs/SPEC.md).
// Units are metres. x → right, z → towards the camera; the camera looks from +x +z,
// so the two walls are at the back (z = -FLOOR.d/2) and on the left (x = -FLOOR.w/2).

import type { AgentId } from "./events/types";

export type Vec2 = readonly [x: number, z: number];

export interface Person {
  name: string;
  /** Short role for the label, in Romanian. */
  role: string;
  shirt: string;
  hair: string;
}

export const PEOPLE: Record<AgentId, Person> = {
  manager: { name: "Matei", role: "manager", shirt: "#3d5a80", hair: "#3b2a20" },
  reception: { name: "Ana", role: "recepție", shirt: "#e07a5f", hair: "#7a4a2a" },
  transcriber: { name: "Ioana", role: "transcriere", shirt: "#81b29a", hair: "#2e2018" },
  diarizer: { name: "Radu", role: "cine vorbește", shirt: "#f2cc8f", hair: "#1f1a17" },
  vision: { name: "Cristi", role: "imagine", shirt: "#6d9dc5", hair: "#5a3a22" },
  captioner: { name: "Sorina", role: "subtitrări", shirt: "#c08bbf", hair: "#a0522d" },
  editor: { name: "Victor", role: "montaj", shirt: "#4f7c6b", hair: "#2a2a2a" },
  clipper: { name: "Elena", role: "shorts", shirt: "#e9a03b", hair: "#3a2416" },
  producer: { name: "Andrei", role: "randare", shirt: "#8d6e63", hair: "#151515" },
  copywriter: { name: "Bianca", role: "texte", shirt: "#d4626b", hair: "#e3c08d" },
  analyst: { name: "Dana", role: "analiză", shirt: "#5c6bc0", hair: "#4b2e1e" },
};

export const FLOOR = { w: 26, d: 20 } as const;
export const WALL_HEIGHT = 3.2;

export interface DeskSpot {
  /** Centre of the desk top. */
  pos: Vec2;
  /** Rotation around Y (radians); 0 = the person sits on -z and faces +z (the camera side). */
  rot: number;
  kind: "desk" | "glass" | "reception";
}

const ROW_A = -2.6;
const ROW_B = 1.6;
const COLS = [-6.2, -3.0, 0.2, 3.4] as const;

export const DESKS: Record<AgentId, DeskSpot> = {
  // the pipeline in reading order: back row left→right, then the front row
  transcriber: { pos: [COLS[0], ROW_A], rot: 0, kind: "desk" },
  diarizer: { pos: [COLS[1], ROW_A], rot: 0, kind: "desk" },
  vision: { pos: [COLS[2], ROW_A], rot: 0, kind: "desk" },
  captioner: { pos: [COLS[3], ROW_A], rot: 0, kind: "desk" },
  editor: { pos: [COLS[0], ROW_B], rot: 0, kind: "desk" },
  clipper: { pos: [COLS[1], ROW_B], rot: 0, kind: "desk" },
  producer: { pos: [COLS[2], ROW_B], rot: 0, kind: "desk" },
  copywriter: { pos: [COLS[3], ROW_B], rot: 0, kind: "desk" },
  manager: { pos: [-9.6, -6.6], rot: 0, kind: "glass" },
  reception: { pos: [9.2, 5.4], rot: -Math.PI / 2, kind: "reception" },
  analyst: { pos: [-10.2, 3.2], rot: Math.PI / 2, kind: "desk" },
};

/** „Biroul tău”: the empty desk where agents come for a decision. */
export const YOUR_DESK: DeskSpot = { pos: [0.2, 6.4], rot: Math.PI, kind: "desk" };

export const ENTRANCE: Vec2 = [11.4, 8.4];
export const SERVER_RACK: Vec2 = [8.6, -9.1];
export const DELIVERED_SHELF: Vec2 = [3.4, -9.4];
/** Dana's wall with the charts (agreement score, shorts statistics). */
export const CHART_WALL: Vec2 = [-12.9, 3.2];
export const PLANTS: readonly Vec2[] = [
  [-12.2, -9.2],
  [11.8, -9.2],
  [-12.2, 8.6],
  [6.4, 8.2],
  [-6.8, -6.8],
];

/** Where the person stands/sits relative to a desk: 0.85 m behind it, on its local -z. */
export function seatOf(desk: DeskSpot, offset = 0.85): Vec2 {
  const [x, z] = desk.pos;
  return [x - Math.sin(desk.rot) * offset, z - Math.cos(desk.rot) * offset];
}

export const STUDIO_NAME = "Podcast Studio";
