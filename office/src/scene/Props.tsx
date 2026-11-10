import { Html } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { CHART_WALL, DELIVERED_SHELF, DESKS, FLOOR, FLOW_PATH, GLASS, SERVER_RACK, WALL_HEIGHT, type Vec2 } from "../layout";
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

/** Matei's glass office: glass on the left and in front of the back-right corner, with a door. */
export function GlassOffice() {
  const [mx, mz] = DESKS.matei.pos;
  const left = GLASS.x;
  const front = GLASS.z;
  const right = FLOOR.w / 2;
  const back = -FLOOR.d / 2;
  const frame = MAT.woodDark;
  const H = 2.3;
  return (
    <group>
      {/* left glass wall, from the back wall to the front glass */}
      <Box size={[0.04, H, front - back]} material={MAT.glass} grounded position={[left, 0, (front + back) / 2]} castShadow={false} />
      <Box size={[0.08, 0.06, front - back]} material={frame} position={[left, H + 0.03, (front + back) / 2]} />
      {/* front glass wall, in two parts around the door */}
      <Box size={[GLASS.doorFrom - left, H, 0.04]} material={MAT.glass} grounded position={[(left + GLASS.doorFrom) / 2, 0, front]} castShadow={false} />
      <Box size={[right - GLASS.doorTo, H, 0.04]} material={MAT.glass} grounded position={[(GLASS.doorTo + right) / 2, 0, front]} castShadow={false} />
      <Box size={[right - left, 0.06, 0.08]} material={frame} position={[(left + right) / 2, H + 0.03, front]} />
      {[left, GLASS.doorFrom, GLASS.doorTo, right].map((x) => (
        <Box key={x} size={[0.08, H + 0.06, 0.08]} material={frame} grounded position={[x, 0, front]} />
      ))}
      <Box size={[2.4, 0.01, 1.8]} material={MAT.rug} position={[mx, 0.006, mz - 0.1]} castShadow={false} />
    </group>
  );
}

/** The road through the office: a soft runner along FLOW_PATH, from the entrance to the shelf. */
export function FlowRoad() {
  const segments = useMemo(
    () =>
      FLOW_PATH.slice(1).map((b, i) => {
        const a = FLOW_PATH[i]!;
        const dx = b[0] - a[0];
        const dz = b[1] - a[1];
        return {
          key: i,
          pos: [(a[0] + b[0]) / 2, 0.004, (a[1] + b[1]) / 2] as [number, number, number],
          len: Math.hypot(dx, dz),
          rot: Math.atan2(dx, dz),
        };
      }),
    [],
  );
  const W = 0.9;
  return (
    <group>
      {segments.map((s) => (
        <mesh key={s.key} geometry={GEO.box} material={MAT.road} position={s.pos} rotation={[0, s.rot, 0]} scale={[W, 0.008, s.len]} receiveShadow />
      ))}
      {/* round joints so the bends look like one path */}
      {FLOW_PATH.map(([x, z], i) => (
        <mesh key={i} geometry={GEO.cylinder} material={MAT.road} position={[x, 0.004, z]} scale={[W, 0.008, W]} receiveShadow />
      ))}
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
