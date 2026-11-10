// Shared geometries and materials: created once, reused everywhere (target: 60 fps on the
// MacBook; see docs/OFFICE_3D.md). Matte materials only, colours from src/theme.ts.
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { theme } from "../theme";
import { floorEdge, floorPlanks, wallShade } from "./textures";

const matteCache = new Map<string, THREE.MeshStandardMaterial>();

/** A matte material for a colour, shared by everything with that colour. */
export function matte(color: string, roughness = 0.88): THREE.MeshStandardMaterial {
  const key = `${color}/${roughness}`;
  let m = matteCache.get(key);
  if (!m) {
    m = new THREE.MeshStandardMaterial({ color, roughness, metalness: 0 });
    matteCache.set(key, m);
  }
  return m;
}

/** A material that glows a little (screens, lamp shades, windows). */
export function glow(color: string, intensity = 0.8): THREE.MeshStandardMaterial {
  const key = `glow:${color}/${intensity}`;
  let m = matteCache.get(key);
  if (!m) {
    m = new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: intensity, roughness: 0.6 });
    matteCache.set(key, m);
  }
  return m;
}

let lazy: ReturnType<typeof buildMat> | null = null;
function buildMat() {
  return {
    wall: new THREE.MeshStandardMaterial({ map: wallShade(), roughness: 0.95 }),
    wallFlat: matte(theme.wall, 0.95),
    wallCap: matte(theme.wallCap, 0.9),
    wallSide: matte(theme.wallSide, 0.95),
    floorTop: new THREE.MeshStandardMaterial({ map: floorPlanks(), roughness: 0.8 }),
    floorEdge: new THREE.MeshStandardMaterial({ map: floorEdge(), roughness: 0.9 }),
    wood: matte(theme.wood, 0.75),
    woodDark: matte(theme.woodDark, 0.8),
    woodLight: matte(theme.woodLight, 0.7),
    woodLightDark: matte(theme.woodLightDark, 0.75),
    cream: matte(theme.cream),
    white: matte(theme.white),
    ink: matte(theme.ink, 0.55),
    metal: new THREE.MeshStandardMaterial({ color: theme.metal, roughness: 0.45, metalness: 0.4 }),
    lavender: matte(theme.lavender, 0.95),
    lavenderLight: matte(theme.lavenderLight, 0.95),
    lavenderDark: matte(theme.lavenderDark, 0.9),
    sage: matte(theme.sage, 0.95),
    sageDark: matte(theme.sageDark, 0.95),
    pot: matte(theme.pot, 0.8),
    potDark: matte(theme.potDark, 0.8),
    screenOff: matte(theme.screenOff, 0.35),
    glass: new THREE.MeshPhysicalMaterial({
      color: theme.glass,
      roughness: 0.08,
      transparent: true,
      opacity: 0.3,
      depthWrite: false,
    }),
    windowSky: glow(theme.windowSky, 0.9),
    lampShade: glow(theme.lampGlow, 1.4),
  };
}

/** The common materials (built on first use, because some need a canvas). */
export function MAT() {
  lazy ??= buildMat();
  return lazy;
}

export const GEO = {
  box: new THREE.BoxGeometry(1, 1, 1),
  plane: new THREE.PlaneGeometry(1, 1),
  cylinder: new THREE.CylinderGeometry(0.5, 0.5, 1, 28),
  sphere: new THREE.SphereGeometry(0.5, 24, 16),
  circle: new THREE.CircleGeometry(0.5, 32),
} as const;

const roundedCache = new Map<string, RoundedBoxGeometry>();

/** A rounded box geometry for a size, shared between all boxes of that size. */
export function roundedBox(w: number, h: number, d: number, radius?: number): RoundedBoxGeometry {
  const r = Math.min(radius ?? 0.035, w / 2 - 1e-3, h / 2 - 1e-3, d / 2 - 1e-3);
  const key = [w, h, d, r].map((n) => n.toFixed(3)).join(",");
  let g = roundedCache.get(key);
  if (!g) {
    g = new RoundedBoxGeometry(w, h, d, 3, Math.max(r, 0.001));
    roundedCache.set(key, g);
  }
  return g;
}
