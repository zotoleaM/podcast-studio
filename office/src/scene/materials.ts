// Shared geometries and materials: created once, reused by every desk/prop (performance target:
// 60 fps on the MacBook, see docs/OFFICE_3D.md).
import * as THREE from "three";

const std = (color: string, extra: THREE.MeshStandardMaterialParameters = {}) =>
  new THREE.MeshStandardMaterial({ color, roughness: 0.85, metalness: 0, ...extra });

export const PALETTE = {
  floor: "#f1e7d4",
  wall: "#fbf6ec",
  wallTrim: "#e8dcc6",
  wood: "#d8b78a",
  woodDark: "#b8926a",
  white: "#fffaf0",
  metal: "#9a948a",
  dark: "#3a3631",
  screenOff: "#2f3236",
  screenOn: "#bfe3ff",
  glass: "#cfe8ef",
  plant: "#7fae6a",
  plantDark: "#5d8c4e",
  pot: "#d9a57a",
  rug: "#efd9b4",
  road: "#e6d3b0",
  yourDesk: "#e9b872",
  accent: "#c8874a",
} as const;

export const MAT = {
  floor: std(PALETTE.floor, { roughness: 0.95 }),
  wall: std(PALETTE.wall, { roughness: 0.95 }),
  wallTrim: std(PALETTE.wallTrim),
  wood: std(PALETTE.wood, { roughness: 0.7 }),
  woodDark: std(PALETTE.woodDark, { roughness: 0.75 }),
  white: std(PALETTE.white),
  metal: std(PALETTE.metal, { roughness: 0.5, metalness: 0.3 }),
  dark: std(PALETTE.dark, { roughness: 0.6 }),
  screenOff: std(PALETTE.screenOff, { roughness: 0.3 }),
  screenOn: std(PALETTE.screenOn, { emissive: PALETTE.screenOn, emissiveIntensity: 0.9, roughness: 0.3 }),
  glass: new THREE.MeshPhysicalMaterial({
    color: PALETTE.glass,
    roughness: 0.1,
    transmission: 0,
    transparent: true,
    opacity: 0.28,
    depthWrite: false,
  }),
  plant: std(PALETTE.plant),
  plantDark: std(PALETTE.plantDark),
  pot: std(PALETTE.pot),
  rug: std(PALETTE.rug, { roughness: 1 }),
  road: std(PALETTE.road, { roughness: 1 }),
  yourDesk: std(PALETTE.yourDesk, { roughness: 0.7 }),
  window: std("#dff1fb", { emissive: "#eaf6ff", emissiveIntensity: 0.35, roughness: 0.2 }),
} as const;

export const GEO = {
  box: new THREE.BoxGeometry(1, 1, 1),
  cylinder: new THREE.CylinderGeometry(0.5, 0.5, 1, 24),
  sphere: new THREE.SphereGeometry(0.5, 24, 16),
  roundedBoxish: new THREE.CapsuleGeometry(0.5, 1, 6, 12),
} as const;
