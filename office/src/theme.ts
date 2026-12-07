// The whole palette of the office, in one place. A restrained set: cream, warm wood,
// lavender-grey and sage, with three accents (terracotta, dusty blue, mustard). Each character
// has a colour of its own, repeated discreetly at its desk (mug, chair, plate).

import type { CharacterId } from "./layout";

export const theme = {
  /** The page background and the inside of the walls: the same cream, so the diorama floats. */
  page: "#ebe2d4",
  wall: "#efe7da",
  wallCap: "#7f7585", // the cut top of the walls (section), dark lavender
  wallSide: "#cdbfb0", // the cut ends of the walls
  wallShadow: "#5a4a3c", // ambient-occlusion tint near corners

  floor: "#e6be92",
  floorAlt: "#dcb083",
  floorSeam: "#b8865a",
  floorEdge: "#c48c58",
  floorEdgeDark: "#9a6a42",

  wood: "#a9714f", // warm wood: cabinets, frames
  woodDark: "#7d5039",
  woodLight: "#dcb88e", // light wood: desk tops
  woodLightDark: "#bd956a",

  lavender: "#938c9b",
  lavenderLight: "#bab4c1",
  lavenderDark: "#6d6775",
  sage: "#aac0a1",
  sageDark: "#7f9a7b",

  cream: "#f4ecdf",
  white: "#fbf8f2",
  ink: "#34323a",
  metal: "#8f8b92",
  glass: "#d8eaee",

  leaf: "#4c8644",
  leafLight: "#6ea65a",
  leafDark: "#386633",
  pot: "#e6ded2",
  potDark: "#5c5860",

  accent: {
    terracotta: "#cf7a50",
    blue: "#5a8cc4",
    mustard: "#dfb052",
  },

  screenOff: "#2c2b31",
  screenBg: "#f7f3ec",
  lampGlow: "#ffd8a0",
  sun: "#ffe7c2",
  windowSky: "#f6f1e4",
} as const;

export type HairStyle = "short" | "bob" | "bun" | "long" | "curly" | "side";

export interface CharacterColors {
  /** The character's own colour: shirt, chair, mug, desk plate. */
  main: string;
  hair: string;
  hairStyle: HairStyle;
  skin: string;
  pants: string;
}

export const CHARACTER_COLORS: Record<CharacterId, CharacterColors> = {
  ana: { main: "#cf7a50", hair: "#7a4a2a", hairStyle: "bun", skin: "#f1c9a5", pants: "#5d5866" }, // terracotta
  ioana: { main: "#8fae86", hair: "#2e2018", hairStyle: "long", skin: "#f3d1b3", pants: "#4f4a58" }, // sage
  radu: { main: "#dfb052", hair: "#1f1a17", hairStyle: "curly", skin: "#d9a57f", pants: "#3f4a5e" }, // mustard
  victor: { main: "#5a8cc4", hair: "#2a2a2a", hairStyle: "short", skin: "#eac09c", pants: "#5d5866" }, // dusty blue
  elena: { main: "#d38c8c", hair: "#3a2416", hairStyle: "bob", skin: "#f3d1b3", pants: "#6d6775" }, // dusty rose
  andrei: { main: "#8f86b3", hair: "#151515", hairStyle: "side", skin: "#c99572", pants: "#3f3d45" }, // lavender
  matei: { main: "#4f6c80", hair: "#3b2a20", hairStyle: "short", skin: "#eec7a4", pants: "#34323a" }, // slate
  dana: { main: "#9b6f8d", hair: "#4b2e1e", hairStyle: "long", skin: "#e2b590", pants: "#4f4a58" }, // plum
};

export type Quality = "low" | "high";

export interface QualityPreset {
  shadows: boolean;
  softShadows: boolean;
  /** Ambient occlusion, bloom: through @react-three/postprocessing. */
  post: boolean;
  environment: boolean;
  dpr: number | [number, number];
  /** How often the live monitor screens are redrawn. */
  screenFps: number;
}

export const QUALITY: Record<Quality, QualityPreset> = {
  low: { shadows: false, softShadows: false, post: false, environment: false, dpr: 1, screenFps: 4 },
  high: { shadows: true, softShadows: true, post: true, environment: true, dpr: [1, 2], screenFps: 12 },
};
