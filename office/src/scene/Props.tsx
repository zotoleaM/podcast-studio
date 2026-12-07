import { Html } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { CHART_WALL, DELIVERED_SHELF, DESKS, FLOOR, FLOW_PATH, GLASS, SERVER_RACK } from "../layout";
import { theme } from "../theme";
import { Box, Cylinder, RBox } from "./Box";
import { GEO, MAT, matte } from "./materials";
import { GroundShadow } from "./Plants";
import { chartBoard, rug } from "./textures";

/** Matei's glass office: glass on the left and in front of the back-right corner, with a door. */
export function GlassOffice() {
  const m = MAT();
  const [mx, mz] = DESKS.matei.pos;
  const left = GLASS.x;
  const front = GLASS.z;
  const right = FLOOR.w / 2;
  const back = -FLOOR.d / 2;
  const H = 2.3;
  const rugMat = useMemo(() => new THREE.MeshStandardMaterial({ map: rug("border"), roughness: 1 }), []);
  return (
    <group>
      <Box size={[0.04, H, front - back]} material={m.glass} grounded position={[left, 0, (front + back) / 2]} castShadow={false} receiveShadow={false} />
      <Box size={[GLASS.doorFrom - left, H, 0.04]} material={m.glass} grounded position={[(left + GLASS.doorFrom) / 2, 0, front]} castShadow={false} receiveShadow={false} />
      <Box size={[right - GLASS.doorTo, H, 0.04]} material={m.glass} grounded position={[(GLASS.doorTo + right) / 2, 0, front]} castShadow={false} receiveShadow={false} />
      <RBox size={[0.05, 0.05, front - back]} radius={0.012} material={m.woodLightDark} position={[left, H + 0.035, (front + back) / 2]} />
      <RBox size={[right - left, 0.05, 0.05]} radius={0.012} material={m.woodLightDark} position={[(left + right) / 2, H + 0.035, front]} />
      {[left, GLASS.doorFrom, GLASS.doorTo, right - 0.04].map((x) => (
        <RBox key={x} size={[0.05, H + 0.05, 0.05]} radius={0.012} material={m.woodLightDark} grounded position={[x, 0, front]} />
      ))}
      <RBox size={[2.6, 0.02, 1.9]} radius={0.008} material={rugMat} position={[mx, 0.01, mz + 0.3]} castShadow={false} />
    </group>
  );
}

/** The road through the office: a woven runner along FLOW_PATH, from the entrance to the shelf. */
export function FlowRoad() {
  const W = 0.8;
  const segments = useMemo(
    () =>
      FLOW_PATH.slice(1).map((b, i) => {
        const a = FLOW_PATH[i]!;
        const dx = b[0] - a[0];
        const dz = b[1] - a[1];
        const len = Math.hypot(dx, dz);
        const t = rug("runner").clone();
        t.repeat.set(len / 2.2, 1);
        t.needsUpdate = true;
        return {
          key: i,
          pos: [(a[0] + b[0]) / 2, 0.006, (a[1] + b[1]) / 2] as [number, number, number],
          len,
          rot: Math.atan2(dx, dz),
          mat: new THREE.MeshStandardMaterial({ map: t, roughness: 1 }),
        };
      }),
    [],
  );
  const joint = matte(theme.cream, 1);
  return (
    <group>
      {segments.map((s) => (
        // the runner's length is along its local x (texture u), so turn it by -90° first
        <mesh key={s.key} geometry={GEO.box} material={s.mat} position={s.pos} rotation={[0, s.rot - Math.PI / 2, 0]} scale={[s.len, 0.01, W]} receiveShadow />
      ))}
      {FLOW_PATH.map(([x, z], i) => (
        <mesh key={i} geometry={GEO.cylinder} material={joint} position={[x, 0.0055, z]} scale={[W, 0.01, W]} receiveShadow />
      ))}
    </group>
  );
}

/** Server rack: decor; the LEDs pulse while a local model runs. */
export function ServerRack({ active }: { active: boolean }) {
  const m = MAT();
  const [x, z] = SERVER_RACK;
  const led = useMemo(() => new THREE.MeshStandardMaterial({ color: "#6fd39a", emissive: "#6fd39a", emissiveIntensity: 0.2 }), []);
  const activeRef = useRef(active);
  activeRef.current = active;
  useFrame(({ clock }) => {
    led.emissiveIntensity = activeRef.current ? 1.2 + 1.0 * Math.sin(clock.elapsedTime * 8) : 0.15;
  });
  const units = [0.4, 0.68, 0.96, 1.24, 1.52];
  return (
    <group position={[x, 0, z]}>
      <GroundShadow radius={0.6} opacity={0.22} />
      <RBox size={[0.9, 1.9, 0.8]} radius={0.04} material={m.lavenderDark} grounded />
      {units.map((y) => (
        <group key={y}>
          <RBox size={[0.78, 0.22, 0.02]} radius={0.01} material={m.ink} position={[0, y, 0.405]} />
          <mesh geometry={GEO.sphere} material={led} position={[0.3, y, 0.42]} scale={0.035} />
          <mesh geometry={GEO.sphere} material={led} position={[0.22, y, 0.42]} scale={0.035} />
        </group>
      ))}
    </group>
  );
}

const BOX_COLORS = ["#d9a57a", "#c99566", "#e2b68b"];

/** Shelf with the „livrate” boxes: one per finished job (the latest 9 are visible). */
export function DeliveredShelf({ delivered }: { delivered: number }) {
  const m = MAT();
  const [x, z] = DELIVERED_SHELF;
  const w = 2.0;
  const levels = [0.42, 1.06, 1.7];
  const perLevel = 3;
  const visible = Math.min(delivered, levels.length * perLevel);
  return (
    <group position={[x, 0, z]}>
      {levels.map((y) => (
        <RBox key={y} size={[w, 0.05, 0.46]} radius={0.012} material={m.wood} position={[0, y, 0]} />
      ))}
      {[-w / 2, w / 2].map((sx) => (
        <RBox key={sx} size={[0.06, 2.0, 0.46]} radius={0.015} material={m.woodDark} grounded position={[sx, 0, 0]} />
      ))}
      {Array.from({ length: visible }, (_, i) => {
        const level = Math.floor(i / perLevel);
        const slot = i % perLevel;
        const bx = -w / 2 + 0.36 + slot * 0.64;
        const by = levels[level]! + 0.025;
        return (
          <group key={i} position={[bx, by + 0.17, 0]} rotation={[0, ((i * 37) % 11) / 60 - 0.08, 0]}>
            <RBox size={[0.5, 0.32, 0.36]} radius={0.02} material={matte(BOX_COLORS[i % BOX_COLORS.length]!, 0.95)} />
            <Box size={[0.1, 0.325, 0.365]} material={matte(theme.cream, 0.9)} castShadow={false} />
          </group>
        );
      })}
      <Html position={[0, 2.3, 0.3]} center className="floor-tag" zIndexRange={[10, 0]}>
        Livrate: {delivered}
      </Html>
    </group>
  );
}

/** Dana's wall: two boards (agreement score, shorts statistics) and a small shelf. */
export function ChartWall() {
  const m = MAT();
  const [x, z] = CHART_WALL;
  const bars = useMemo(() => new THREE.MeshStandardMaterial({ map: chartBoard("bars"), roughness: 0.6 }), []);
  const line = useMemo(() => new THREE.MeshStandardMaterial({ map: chartBoard("line"), roughness: 0.6 }), []);
  return (
    <group position={[x, 0, z]} rotation={[0, Math.PI / 2, 0]}>
      {[
        { at: -0.95, mat: bars },
        { at: 0.95, mat: line },
      ].map((b) => (
        <group key={b.at} position={[b.at, 1.85, 0.03]}>
          <RBox size={[1.66, 1.16, 0.05]} radius={0.02} material={m.woodDark} castShadow={false} />
          <mesh position={[0, 0, 0.027]} scale={[1.56, 1.06, 1]} material={b.mat}>
            <planeGeometry />
          </mesh>
        </group>
      ))}
      <RBox size={[1.2, 0.04, 0.22]} radius={0.01} material={m.wood} position={[0, 1.05, 0.12]} />
      <Cylinder radius={0.06} height={0.16} material={matte(theme.accent.mustard, 0.7)} position={[-0.3, 1.15, 0.12]} />
      <RBox size={[0.36, 0.26, 0.04]} radius={0.01} material={m.cream} position={[0.25, 1.2, 0.06]} rotation={[-0.1, 0, 0]} />
    </group>
  );
}
