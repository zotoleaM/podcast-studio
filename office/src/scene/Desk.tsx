import { Html } from "@react-three/drei";
import type * as THREE from "three";
import type { DeskSpot } from "../layout";
import { Box, Cylinder } from "./Box";
import { MAT } from "./materials";

const TOP_Y = 0.74;
const TOP_T = 0.06;

/** A chair; its back is towards local -z (the person faces +z). */
export function Chair({ position }: { position: [number, number, number] }) {
  return (
    <group position={position}>
      <Cylinder radius={0.24} height={0.08} material={MAT.dark} position={[0, 0.46, 0]} />
      <Cylinder radius={0.03} height={0.4} material={MAT.metal} position={[0, 0.24, 0]} />
      <Cylinder radius={0.2} height={0.03} material={MAT.metal} position={[0, 0.03, 0]} />
      <Box size={[0.44, 0.42, 0.06]} material={MAT.dark} position={[0, 0.74, -0.22]} />
    </group>
  );
}

export function Monitor({ on, position }: { on: boolean; position: [number, number, number] }) {
  return (
    <group position={position}>
      <Box size={[0.16, 0.02, 0.12]} material={MAT.metal} position={[0, 0.01, 0]} />
      <Box size={[0.03, 0.12, 0.03]} material={MAT.metal} position={[0, 0.08, 0.02]} />
      {/* the screen faces the seat (-z); its back glows softly when it is on */}
      <Box size={[0.58, 0.34, 0.03]} material={on ? MAT.screenOn : MAT.screenOff} position={[0, 0.3, 0]} />
      <Box size={[0.6, 0.36, 0.02]} material={MAT.white} position={[0, 0.3, 0.025]} />
    </group>
  );
}

export interface DeskProps {
  spot: DeskSpot;
  /** Small coloured plate on the front edge: the character's shirt colour. */
  plateColor?: string;
  label?: string;
  monitorOn?: boolean;
  /** "Biroul tău" has no monitor, just a tray for the folders. */
  empty?: boolean;
  topMaterial?: THREE.Material;
  children?: React.ReactNode;
}

export function Desk({ spot, plateColor, label, monitorOn = false, empty = false, topMaterial, children }: DeskProps) {
  const [x, z] = spot.pos;
  const w = spot.kind === "glass" ? 1.9 : 1.6;
  const d = 0.8;
  const top = topMaterial ?? (spot.kind === "glass" ? MAT.white : MAT.wood);
  const legs: [number, number][] = [
    [-w / 2 + 0.06, -d / 2 + 0.06],
    [w / 2 - 0.06, -d / 2 + 0.06],
    [-w / 2 + 0.06, d / 2 - 0.06],
    [w / 2 - 0.06, d / 2 - 0.06],
  ];
  return (
    <group position={[x, 0, z]} rotation={[0, spot.rot, 0]}>
      <Box size={[w, TOP_T, d]} material={top} position={[0, TOP_Y - TOP_T / 2, 0]} />
      {legs.map(([lx, lz], i) => (
        <Box key={i} size={[0.05, TOP_Y - TOP_T, 0.05]} material={MAT.woodDark} grounded position={[lx, 0, lz]} />
      ))}
      {/* modesty panel on the camera side */}
      <Box size={[w - 0.14, 0.34, 0.03]} material={MAT.woodDark} position={[0, TOP_Y - 0.26, d / 2 - 0.08]} />
      {!empty && (
        <>
          <Monitor on={monitorOn} position={[0, TOP_Y, 0.12]} />
          <Box size={[0.42, 0.02, 0.14]} material={MAT.white} position={[0, TOP_Y + 0.01, -0.18]} />
          <Box size={[0.08, 0.02, 0.11]} material={MAT.white} position={[0.32, TOP_Y + 0.01, -0.18]} />
          <Cylinder radius={0.045} height={0.1} material={MAT.white} position={[-0.6, TOP_Y + 0.05, -0.05]} />
        </>
      )}
      {spot.kind === "reception" && (
        // a counter on the visitor side
        <Box size={[w + 0.2, 1.08, 0.12]} material={MAT.white} grounded position={[0, 0, d / 2 + 0.08]} />
      )}
      {plateColor && (
        <mesh position={[0, TOP_Y - 0.14, d / 2 - 0.06]} castShadow>
          <boxGeometry args={[0.36, 0.1, 0.02]} />
          <meshStandardMaterial color={plateColor} roughness={0.7} />
        </mesh>
      )}
      <Chair position={[0, 0, -0.85]} />
      {label && (
        <Html position={[0, 0.02, d / 2 + 0.35]} center className="desk-tag" zIndexRange={[10, 0]}>
          {label}
        </Html>
      )}
      {children}
    </group>
  );
}
