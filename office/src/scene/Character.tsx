// A chibi character built only from primitives (docs/OFFICE_3D.md): a big sphere head, a capsule
// body, small capsule arms and legs, black sphere eyes, flattened sphere shoes and a simple
// hairstyle. Matte materials; colours from CHARACTER_COLORS in theme.ts.
//
// Origin at the feet, facing local +z. Pose "sit" puts the hips at seat height in front of the
// origin's chair: place the character at the seat and turn it like the desk.
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import type { CharacterId } from "../layout";
import { CHARACTER_COLORS, theme, type HairStyle } from "../theme";
import { GEO, matte } from "./materials";

export type Pose = "stand" | "sit";

const HIP_Y = 0.36; // standing
const SEAT_Y = 0.54; // top of the chair cushion
const HEAD_R = 0.24;

// shared geometries
const G = {
  torso: new THREE.CapsuleGeometry(0.16, 0.2, 6, 16),
  limb: new THREE.CapsuleGeometry(0.05, 0.16, 4, 10),
  leg: new THREE.CapsuleGeometry(0.06, 0.1, 4, 10),
  head: new THREE.SphereGeometry(HEAD_R, 32, 24),
};

export interface CharacterProps {
  id: CharacterId;
  pose?: Pose;
  /** Turn the head around Y (radians), e.g. to look at an angled monitor. */
  headYaw?: number;
  /** Breathing / typing motion; off for still screenshots. */
  animate?: boolean;
  typing?: boolean;
}

export function Character({ id, pose = "stand", headYaw = 0, animate = true, typing = false }: CharacterProps) {
  const look = CHARACTER_COLORS[id];
  const mats = useMemo(
    () => ({
      shirt: matte(look.main, 0.9),
      skin: matte(look.skin, 0.75),
      hair: matte(look.hair, 0.8),
      pants: matte(look.pants, 0.9),
      shoe: matte(theme.ink, 0.6),
      eye: matte("#1d1b20", 0.3),
      cheek: new THREE.MeshStandardMaterial({ color: "#f29a8e", roughness: 0.9, transparent: true, opacity: 0.55 }),
    }),
    [look],
  );
  const body = useRef<THREE.Group>(null);
  const armL = useRef<THREE.Group>(null);
  const armR = useRef<THREE.Group>(null);
  const seated = pose === "sit";
  const rootY = seated ? SEAT_Y - HIP_Y + 0.02 : 0;

  useFrame(({ clock }) => {
    if (!animate) return;
    const t = clock.elapsedTime + id.length; // a little offset per character
    if (body.current) body.current.scale.y = 1 + Math.sin(t * 2.2) * 0.02; // breathing ±2%
    if (typing && armL.current && armR.current) {
      armL.current.rotation.x = -1.15 + Math.sin(t * 14) * 0.08;
      armR.current.rotation.x = -1.15 + Math.sin(t * 14 + Math.PI) * 0.08;
    }
  });

  // arms: forward on the keyboard when seated, hanging when standing
  const armX = seated ? -1.15 : 0.08;
  return (
    <group position={[0, rootY, 0]}>
      {/* legs: thigh + shin; seated = thighs forward, shins down */}
      {[-1, 1].map((s) => (
        <group key={s} position={[s * 0.085, HIP_Y, 0]} rotation={[seated ? -Math.PI / 2 : 0, 0, 0]}>
          <mesh geometry={G.leg} material={mats.pants} position={[0, -0.1, 0]} castShadow />
          <group position={[0, -0.2, 0]} rotation={[seated ? Math.PI / 2 : 0, 0, 0]}>
            <mesh geometry={G.leg} material={mats.pants} position={[0, -0.09, 0]} castShadow />
            <mesh geometry={GEO.sphere} material={mats.shoe} position={[0, -0.19, 0.04]} scale={[0.13, 0.08, 0.2]} castShadow />
          </group>
        </group>
      ))}
      <group ref={body} position={[0, HIP_Y, 0]}>
        {/* torso */}
        <mesh geometry={G.torso} material={mats.shirt} position={[0, 0.22, 0]} castShadow />
        {/* arms from the shoulders */}
        {[-1, 1].map((s) => (
          <group key={s} ref={s < 0 ? armL : armR} position={[s * 0.2, 0.38, 0]} rotation={[armX, 0, s * (seated ? 0.12 : 0.16)]}>
            <mesh geometry={G.limb} material={mats.shirt} position={[0, -0.11, 0]} castShadow />
            <mesh geometry={GEO.sphere} material={mats.skin} position={[0, -0.24, 0]} scale={0.1} castShadow />
          </group>
        ))}
        {/* head */}
        <group position={[0, 0.72, 0]} rotation={[0, headYaw, 0]}>
          <mesh geometry={G.head} material={mats.skin} castShadow />
          {[-1, 1].map((s) => (
            <group key={s}>
              <mesh geometry={GEO.sphere} material={mats.eye} position={[s * 0.085, 0.0, HEAD_R - 0.015]} scale={[0.05, 0.065, 0.04]} />
              <mesh geometry={GEO.sphere} material={mats.cheek} position={[s * 0.14, -0.07, HEAD_R - 0.04]} scale={[0.07, 0.04, 0.03]} />
            </group>
          ))}
          <mesh geometry={GEO.box} material={mats.eye} position={[0, -0.08, HEAD_R - 0.01]} scale={[0.05, 0.012, 0.01]} />
          <Hair style={look.hairStyle} material={mats.hair} />
        </group>
      </group>
    </group>
  );
}

/** Hairstyles from a few spheres/capsules, sitting on the head (head centre = origin). */
function Hair({ style, material }: { style: HairStyle; material: THREE.Material }) {
  const R = HEAD_R + 0.022;
  // the cap: a sphere pushed back and up so the face stays free
  const cap = <mesh geometry={GEO.sphere} material={material} position={[0, 0.06, -0.035]} scale={[R * 2, R * 1.75, R * 2]} castShadow />;
  switch (style) {
    case "short":
      return (
        <>
          {cap}
          <mesh geometry={GEO.sphere} material={material} position={[0.05, 0.17, 0.13]} scale={[0.3, 0.1, 0.16]} rotation={[0.5, 0, -0.2]} />
        </>
      );
    case "side":
      return (
        <>
          {cap}
          <mesh geometry={GEO.sphere} material={material} position={[-0.08, 0.16, 0.14]} scale={[0.34, 0.12, 0.18]} rotation={[0.4, 0, 0.35]} />
        </>
      );
    case "bob":
      return (
        <>
          {cap}
          {[-1, 1].map((s) => (
            <mesh key={s} geometry={GEO.sphere} material={material} position={[s * 0.2, -0.05, -0.02]} scale={[0.14, 0.32, 0.34]} castShadow />
          ))}
          <mesh geometry={GEO.sphere} material={material} position={[0, 0.15, 0.15]} scale={[0.4, 0.1, 0.16]} rotation={[0.45, 0, 0]} />
        </>
      );
    case "bun":
      return (
        <>
          {cap}
          <mesh geometry={GEO.sphere} material={material} position={[0, 0.25, -0.12]} scale={0.18} castShadow />
        </>
      );
    case "long":
      return (
        <>
          {cap}
          <mesh geometry={GEO.sphere} material={material} position={[0, -0.14, -0.13]} scale={[0.44, 0.52, 0.22]} castShadow />
          {[-1, 1].map((s) => (
            <mesh key={s} geometry={GEO.sphere} material={material} position={[s * 0.2, -0.1, -0.02]} scale={[0.11, 0.36, 0.26]} castShadow />
          ))}
        </>
      );
    case "curly":
      return (
        <>
          {Array.from({ length: 14 }, (_, i) => {
            const a = (i / 14) * Math.PI * 2;
            const up = i % 2 ? 0.12 : 0.04;
            return (
              <mesh
                key={i}
                geometry={GEO.sphere}
                material={material}
                position={[Math.sin(a) * 0.19, up + 0.06, Math.cos(a) * 0.19 - 0.06]}
                scale={0.15}
                castShadow
              />
            );
          })}
          <mesh geometry={GEO.sphere} material={material} position={[0, 0.16, -0.05]} scale={[0.42, 0.26, 0.42]} castShadow />
        </>
      );
  }
}
