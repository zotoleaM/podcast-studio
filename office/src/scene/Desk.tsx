import { Html } from "@react-three/drei";
import * as THREE from "three";
import type { CharacterId, DeskSpot } from "../layout";
import { CHARACTER_COLORS, theme } from "../theme";
import { Box, Cylinder, RBox } from "./Box";
import { GEO, MAT, matte } from "./materials";
import { SmallPlant } from "./Plants";
import { useLiveScreen } from "./screens";
import { radialGlow } from "./textures";

export const TOP_Y = 0.74;
const TOP_T = 0.06;

/** An office chair; its back is towards local -z (the person faces +z). */
export function Chair({ position, color }: { position: [number, number, number]; color: string }) {
  const m = MAT();
  const seat = matte(color, 0.95);
  return (
    <group position={position}>
      <RBox size={[0.5, 0.1, 0.48]} radius={0.05} material={seat} position={[0, 0.47, 0]} />
      <RBox size={[0.46, 0.46, 0.08]} radius={0.05} material={seat} position={[0, 0.78, -0.24]} rotation={[-0.08, 0, 0]} />
      <Cylinder radius={0.03} height={0.38} material={m.metal} position={[0, 0.24, 0]} />
      {[0, 1, 2, 3, 4].map((i) => {
        const a = (i / 5) * Math.PI * 2;
        return (
          <RBox
            key={i}
            size={[0.04, 0.03, 0.26]}
            radius={0.012}
            material={m.ink}
            position={[Math.sin(a) * 0.12, 0.04, Math.cos(a) * 0.12]}
            rotation={[0, a, 0]}
          />
        );
      })}
    </group>
  );
}

function Monitor({ owner, position, yaw = 0 }: { owner: CharacterId; position: [number, number, number]; yaw?: number }) {
  const m = MAT();
  const screen = useLiveScreen(owner);
  return (
    <group position={position} rotation={[0, yaw, 0]}>
      <RBox size={[0.18, 0.02, 0.13]} radius={0.008} material={m.white} position={[0, 0.01, 0]} />
      <RBox size={[0.04, 0.16, 0.03]} radius={0.01} material={m.white} position={[0, 0.1, 0.03]} />
      <RBox size={[0.66, 0.42, 0.04]} radius={0.02} material={m.white} position={[0, 0.36, 0]} />
      {/* the live screen, slightly glowing, on the seat side (-z) */}
      <mesh position={[0, 0.37, -0.021]} rotation={[0, Math.PI, 0]} scale={[0.62, 0.38, 1]}>
        <planeGeometry />
        <meshStandardMaterial map={screen} emissiveMap={screen} emissive="#ffffff" emissiveIntensity={0.55} roughness={0.5} />
      </mesh>
    </group>
  );
}

/** A warm desk lamp and the pool of light it makes on the desk. */
export function DeskLamp({ position, flip = false }: { position: [number, number, number]; flip?: boolean }) {
  const m = MAT();
  const s = flip ? -1 : 1;
  return (
    <group position={position}>
      <Cylinder radius={0.07} height={0.025} material={m.ink} position={[0, 0.012, 0]} />
      <Cylinder radius={0.012} height={0.36} material={m.ink} position={[0.04 * s, 0.19, 0]} rotation={[0, 0, -0.25 * s]} />
      <mesh position={[0.12 * s, 0.36, 0]} rotation={[0, 0, 0.5 * s]} material={m.ink} castShadow>
        <coneGeometry args={[0.09, 0.12, 24, 1, true]} />
      </mesh>
      <mesh position={[0.135 * s, 0.33, 0]} geometry={GEO.sphere} scale={0.06} material={m.lampShade} />
      {/* the light pool on the desk top */}
      <mesh position={[0.2 * s, 0.003, 0]} rotation={[-Math.PI / 2, 0, 0]} scale={0.7}>
        <planeGeometry />
        <meshBasicMaterial map={radialGlow()} color={theme.lampGlow} transparent opacity={0.4} depthWrite={false} blending={THREE.AdditiveBlending} />
      </mesh>
    </group>
  );
}

function Mug({ position, color }: { position: [number, number, number]; color: string }) {
  const mat = matte(color, 0.6);
  return (
    <group position={position}>
      <Cylinder radius={0.045} height={0.1} material={mat} position={[0, 0.05, 0]} />
      <mesh position={[0.052, 0.055, 0]} rotation={[Math.PI / 2, 0, 0]} material={mat}>
        <torusGeometry args={[0.025, 0.008, 8, 16]} />
      </mesh>
    </group>
  );
}

export interface DeskProps {
  spot: DeskSpot;
  /** Whose desk: the colour of the chair/mug/plate and the live screen. */
  owner?: CharacterId;
  label?: string;
  /** "Biroul tău" has no monitor, just a tray for the folders. */
  empty?: boolean;
  plant?: boolean;
  /** Turn the monitor on the desk (radians), e.g. towards the camera. */
  monitorYaw?: number;
  topMaterial?: THREE.Material;
  children?: React.ReactNode;
}

export function Desk({ spot, owner, label, empty = false, plant = false, monitorYaw = 0, topMaterial, children }: DeskProps) {
  const m = MAT();
  const [x, z] = spot.pos;
  const w = spot.kind === "glass" ? 1.9 : 1.6;
  const d = 0.8;
  const color = owner ? CHARACTER_COLORS[owner].main : theme.lavender;
  const top = topMaterial ?? (spot.kind === "glass" ? m.white : m.woodLight);
  const legs: [number, number][] = [
    [-w / 2 + 0.08, -d / 2 + 0.08],
    [w / 2 - 0.08, -d / 2 + 0.08],
    [-w / 2 + 0.08, d / 2 - 0.08],
    [w / 2 - 0.08, d / 2 - 0.08],
  ];
  return (
    <group position={[x, 0, z]} rotation={[0, spot.rot, 0]}>
      <RBox size={[w, TOP_T, d]} radius={0.025} material={top} position={[0, TOP_Y - TOP_T / 2, 0]} />
      {spot.kind === "glass"
        ? // a cabinet base for the manager
          [-1, 1].map((s) => (
            <RBox key={s} size={[0.42, TOP_Y - TOP_T, d - 0.06]} radius={0.03} material={m.wood} grounded position={[s * (w / 2 - 0.23), 0, 0]} />
          ))
        : legs.map(([lx, lz], i) => (
            <RBox key={i} size={[0.05, TOP_Y - TOP_T, 0.05]} radius={0.015} material={m.woodLightDark} grounded position={[lx, 0, lz]} />
          ))}
      {spot.kind === "reception" && (
        // the counter on the visitor side
        <>
          <RBox size={[w + 0.3, 1.08, 0.16]} radius={0.05} material={m.cream} grounded position={[0, 0, d / 2 + 0.1]} />
          <RBox size={[w + 0.4, 0.05, 0.36]} radius={0.02} material={m.wood} position={[0, 1.1, d / 2 + 0.06]} />
        </>
      )}
      {!empty && owner && (
        <>
          <Monitor owner={owner} position={[0, TOP_Y, 0.14]} yaw={monitorYaw} />
          <RBox size={[0.44, 0.02, 0.14]} radius={0.008} material={m.white} position={[0, TOP_Y + 0.01, -0.16]} />
          <RBox size={[0.07, 0.025, 0.1]} radius={0.01} material={m.white} position={[0.33, TOP_Y + 0.012, -0.16]} />
          <Mug position={[-0.42, TOP_Y, -0.12]} color={color} />
          <DeskLamp position={[0.62, TOP_Y, 0.18]} flip />
        </>
      )}
      {plant && <SmallPlant position={[-0.62, TOP_Y, 0.2]} />}
      {owner && (
        <Box size={[0.3, 0.07, 0.012]} material={matte(color, 0.7)} position={[0, TOP_Y - 0.14, -d / 2 + 0.03]} />
      )}
      <Chair position={[0, 0, -0.9]} color={owner ? color : theme.lavenderLight} />
      {label && (
        <Html position={[0, 0.02, -d / 2 - 0.62]} center className="desk-tag" zIndexRange={[10, 0]}>
          {label}
        </Html>
      )}
      {children}
    </group>
  );
}

