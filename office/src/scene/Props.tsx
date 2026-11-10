import { Html } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { CHART_WALL, DELIVERED_SHELF, DESKS, FLOOR, SERVER_RACK, WALL_HEIGHT, type Vec2 } from "../layout";
import { Box, Cylinder } from "./Box";
import { GEO, MAT, PALETTE } from "./materials";

export function Plant({ at, scale = 1 }: { at: Vec2; scale?: number }) {
  return (
    <group position={[at[0], 0, at[1]]} scale={scale}>
      <Cylinder radius={0.22} height={0.42} material={MAT.pot} position={[0, 0.21, 0]} />
      <mesh geometry={GEO.sphere} material={MAT.plant} position={[0, 0.72, 0]} scale={[0.62, 0.7, 0.62]} castShadow />
      <mesh geometry={GEO.sphere} material={MAT.plantDark} position={[0.16, 0.98, 0.05]} scale={0.38} castShadow />
      <mesh geometry={GEO.sphere} material={MAT.plant} position={[-0.12, 1.08, -0.06]} scale={0.32} castShadow />
    </group>
  );
}

/** Matei's glass office: two glass walls in the back-left corner, with a door gap. */
export function GlassOffice() {
  const [x, z] = DESKS.manager.pos;
  const right = x + 2.4;
  const front = z + 2.2;
  const left = -FLOOR.w / 2;
  const back = -FLOOR.d / 2;
  const frame = MAT.woodDark;
  return (
    <group>
      {/* right glass wall, from the back wall to the front glass */}
      <Box size={[0.04, 2.3, front - back]} material={MAT.glass} grounded position={[right, 0, (front + back) / 2]} castShadow={false} />
      <Box size={[0.08, 0.06, front - back]} material={frame} position={[right, 2.33, (front + back) / 2]} />
      {/* front glass wall, leaving a door on the right */}
      <Box size={[right - left - 1.1, 2.3, 0.04]} material={MAT.glass} grounded position={[(left + right - 1.1) / 2, 0, front]} castShadow={false} />
      <Box size={[right - left, 0.06, 0.08]} material={frame} position={[(left + right) / 2, 2.33, front]} />
      <Box size={[0.08, 2.36, 0.08]} material={frame} grounded position={[right, 0, front]} />
      <Box size={[0.08, 2.36, 0.08]} material={frame} grounded position={[right - 1.1, 0, front]} />
      <Box size={[2.2, 0.01, 1.6]} material={MAT.rug} position={[x, 0.006, z - 0.2]} castShadow={false} />
    </group>
  );
}

/** Server rack: decor; the LEDs pulse while a local model runs. */
export function ServerRack({ active }: { active: boolean }) {
  const [x, z] = SERVER_RACK;
  const led = useMemo(
    () => new THREE.MeshStandardMaterial({ color: "#5fd38d", emissive: "#5fd38d", emissiveIntensity: 0.2 }),
    [],
  );
  const activeRef = useRef(active);
  activeRef.current = active;
  useFrame(({ clock }) => {
    led.emissiveIntensity = activeRef.current ? 0.6 + 0.6 * Math.sin(clock.elapsedTime * 8) : 0.15;
  });
  const units = [0.45, 0.75, 1.05, 1.35, 1.65];
  return (
    <group position={[x, 0, z]}>
      <Box size={[0.9, 2.0, 0.8]} material={MAT.dark} grounded />
      {units.map((y) => (
        <group key={y}>
          <Box size={[0.78, 0.22, 0.02]} material={MAT.metal} position={[0, y, 0.41]} />
          <mesh geometry={GEO.sphere} material={led} position={[0.3, y, 0.43]} scale={0.04} />
          <mesh geometry={GEO.sphere} material={led} position={[0.22, y, 0.43]} scale={0.04} />
        </group>
      ))}
    </group>
  );
}

const BOX_COLORS = ["#d9a57a", "#c99566", "#e2b68b"];

/** Shelf with the „livrate” boxes: one per finished job (the latest 12 are visible). */
export function DeliveredShelf({ delivered }: { delivered: number }) {
  const [x, z] = DELIVERED_SHELF;
  const w = 3.2;
  const levels = [0.45, 1.1, 1.75];
  const perLevel = 4;
  const visible = Math.min(delivered, levels.length * perLevel);
  return (
    <group position={[x, 0, z]}>
      {levels.map((y) => (
        <Box key={y} size={[w, 0.05, 0.5]} material={MAT.wood} position={[0, y, 0]} />
      ))}
      {[-w / 2, w / 2].map((sx) => (
        <Box key={sx} size={[0.05, 2.1, 0.5]} material={MAT.woodDark} grounded position={[sx, 0, 0]} />
      ))}
      {Array.from({ length: visible }, (_, i) => {
        const level = Math.floor(i / perLevel);
        const slot = i % perLevel;
        const bx = -w / 2 + 0.45 + slot * 0.76;
        const by = levels[level]! + 0.025;
        return (
          <mesh
            key={i}
            geometry={GEO.box}
            position={[bx, by + 0.18, 0]}
            scale={[0.56, 0.36, 0.4]}
            rotation={[0, ((i * 37) % 11) / 60 - 0.08, 0]}
            castShadow
          >
            <meshStandardMaterial color={BOX_COLORS[i % BOX_COLORS.length]} roughness={0.9} />
          </mesh>
        );
      })}
      <Html position={[0, 2.35, 0.3]} center className="floor-tag" zIndexRange={[10, 0]}>
        Livrate: {delivered}
      </Html>
    </group>
  );
}

/** Dana's wall: two boards with simple charts (agreement score, shorts statistics). */
export function ChartWall() {
  const [x, z] = CHART_WALL;
  const bars = [0.42, 0.58, 0.51, 0.72, 0.8];
  const line = [0.3, 0.5, 0.45, 0.7, 0.62, 0.86];
  const accent = useMemo(() => new THREE.MeshStandardMaterial({ color: PALETTE.accent, roughness: 0.7 }), []);
  const blue = useMemo(() => new THREE.MeshStandardMaterial({ color: "#6d9dc5", roughness: 0.7 }), []);
  return (
    <group position={[x + 0.06, 0, z]} rotation={[0, Math.PI / 2, 0]}>
      {/* board 1: bars */}
      <Box size={[1.6, 1.1, 0.04]} material={MAT.white} position={[-0.95, 1.75, 0]} />
      {bars.map((h, i) => (
        <Box key={i} size={[0.18, h, 0.03]} material={accent} position={[-1.55 + i * 0.3, 1.27 + h / 2, 0.03]} />
      ))}
      {/* board 2: a line made of dots */}
      <Box size={[1.6, 1.1, 0.04]} material={MAT.white} position={[0.95, 1.75, 0]} />
      {line.map((h, i) => (
        <mesh key={i} geometry={GEO.sphere} material={blue} position={[0.35 + i * 0.24, 1.27 + h * 0.85, 0.04]} scale={0.07} />
      ))}
      <Box size={[3.6, 0.04, 0.06]} material={MAT.woodDark} position={[0, WALL_HEIGHT - 0.9, 0.02]} />
    </group>
  );
}
