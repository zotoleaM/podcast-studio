// The diorama: a floor slab of wooden planks (visible on its cut edge too), two thick walls with a
// dark cut top, windows with pleated blinds and the sunlight they throw on the floor.
import { Html } from "@react-three/drei";
import { useMemo } from "react";
import * as THREE from "three";
import { ENTRANCE, FLOOR, WALL_HEIGHT } from "../layout";
import { theme } from "../theme";
import { Box, RBox } from "./Box";
import { GEO, MAT } from "./materials";
import { blinds, floorEdge, floorPlanks, PLANK_TILE, rug, softShadow, sunPatch, wallShade } from "./textures";

export const WALL_T = 0.4;
export const SLAB_T = 0.36;
const HALF_W = FLOOR.w / 2;
const HALF_D = FLOOR.d / 2;

/** Windows: on the left wall (centre z) and on the back wall (centre x). */
export const WINDOWS = {
  left: [-4.2, 0.8],
  back: [1.6],
} as const;
const WIN_W = 2.1;
const WIN_H = 1.7;
const WIN_Y = 1.75;

function Floor() {
  const top = useMemo(() => {
    const t = floorPlanks().clone();
    t.repeat.set(FLOOR.w / PLANK_TILE, FLOOR.d / PLANK_TILE);
    t.needsUpdate = true;
    return new THREE.MeshStandardMaterial({ map: t, roughness: 0.8 });
  }, []);
  const edges = useMemo(() => {
    const along = (len: number) => {
      const t = floorEdge().clone();
      t.repeat.set(len / 2, 1);
      t.needsUpdate = true;
      return new THREE.MeshStandardMaterial({ map: t, roughness: 0.9 });
    };
    return { x: along(FLOOR.w + WALL_T), z: along(FLOOR.d + WALL_T) };
  }, []);
  const m = MAT();
  // BoxGeometry face order: +x, -x, +y, -y, +z, -z
  const materials = [edges.z, edges.z, top, m.woodDark, edges.x, edges.x];
  const w = FLOOR.w + WALL_T;
  const d = FLOOR.d + WALL_T;
  return (
    <Box
      size={[w, SLAB_T, d]}
      material={materials}
      position={[-WALL_T / 2, -SLAB_T / 2, -WALL_T / 2]}
      castShadow={false}
    />
  );
}

/** A thick wall: taupe body, cream inner face with baked corner shading, dark cut top. */
function Wall({ axis }: { axis: "back" | "left" }) {
  const m = MAT();
  const inner = useMemo(() => {
    const t = wallShade().clone();
    t.wrapS = THREE.RepeatWrapping;
    // the corner (u = 0 in the texture) is at x = -HALF_W for the back wall; for the left wall it
    // is at z = -HALF_D, which is the plane's far end once rotated: mirror u
    t.repeat.set(axis === "back" ? 1 : -1, 1);
    t.needsUpdate = true;
    // a little self-light keeps the walls cream (a softly lit room), not grey
    return new THREE.MeshStandardMaterial({ map: t, roughness: 0.95, emissive: theme.wall, emissiveMap: t, emissiveIntensity: axis === "back" ? 0.3 : 0.32 });
  }, [axis]);
  const H = WALL_HEIGHT + SLAB_T;
  const y = -SLAB_T;
  if (axis === "back") {
    const len = FLOOR.w + WALL_T;
    const cx = -WALL_T / 2;
    const cz = -HALF_D - WALL_T / 2;
    return (
      <group>
        <Box size={[len, H, WALL_T]} material={m.wallSide} grounded position={[cx, y, cz]} receiveShadow={false} />
        <mesh position={[0, WALL_HEIGHT / 2, -HALF_D + 0.002]} scale={[FLOOR.w, WALL_HEIGHT, 1]} material={inner} receiveShadow>
          <planeGeometry />
        </mesh>
        <Box size={[len + 0.002, 0.03, WALL_T + 0.002]} material={m.wallCap} position={[cx, WALL_HEIGHT + 0.015, cz]} castShadow={false} />
      </group>
    );
  }
  const len = FLOOR.d;
  const cx = -HALF_W - WALL_T / 2;
  return (
    <group>
      <Box size={[WALL_T, H, len]} material={m.wallSide} grounded position={[cx, y, 0]} receiveShadow={false} />
      <mesh position={[-HALF_W + 0.002, WALL_HEIGHT / 2, 0]} rotation={[0, Math.PI / 2, 0]} scale={[FLOOR.d, WALL_HEIGHT, 1]} material={inner} receiveShadow>
        <planeGeometry />
      </mesh>
      <Box size={[WALL_T + 0.002, 0.03, len]} material={m.wallCap} position={[cx, WALL_HEIGHT + 0.015, 0]} castShadow={false} />
    </group>
  );
}

/** A window on a wall's inner face: frame, bright glass, a sill, pleated blinds part-way down. */
function Window({ blindsDown = 0.42 }: { blindsDown?: number }) {
  const m = MAT();
  const blindMat = useMemo(() => {
    const t = blinds().clone();
    t.repeat.set(1, (WIN_H * blindsDown) / 0.6);
    t.needsUpdate = true;
    return new THREE.MeshStandardMaterial({ map: t, roughness: 0.95, emissive: theme.sun, emissiveIntensity: 0.12 });
  }, [blindsDown]);
  const f = 0.07; // frame thickness
  const bh = WIN_H * blindsDown;
  return (
    <group position={[0, WIN_Y, 0]}>
      {/* the bright outside */}
      <mesh position={[0, 0, 0.004]} scale={[WIN_W, WIN_H, 1]} material={m.windowSky}>
        <planeGeometry />
      </mesh>
      <RBox size={[WIN_W + f, f, 0.1]} radius={0.02} material={m.white} position={[0, WIN_H / 2, 0.05]} />
      <RBox size={[WIN_W + f, f, 0.1]} radius={0.02} material={m.white} position={[0, -WIN_H / 2, 0.05]} />
      <RBox size={[f, WIN_H, 0.1]} radius={0.02} material={m.white} position={[-WIN_W / 2, 0, 0.05]} />
      <RBox size={[f, WIN_H, 0.1]} radius={0.02} material={m.white} position={[WIN_W / 2, 0, 0.05]} />
      <RBox size={[0.04, WIN_H, 0.06]} radius={0.01} material={m.white} position={[0, 0, 0.04]} />
      {/* sill */}
      <RBox size={[WIN_W + 0.3, 0.05, 0.24]} radius={0.02} material={m.white} position={[0, -WIN_H / 2 - 0.04, 0.12]} />
      {/* blinds */}
      <Box size={[WIN_W - 0.04, bh, 0.02]} material={blindMat} position={[0, WIN_H / 2 - bh / 2 - 0.03, 0.1]} />
      <RBox size={[WIN_W, 0.04, 0.05]} radius={0.015} material={m.cream} position={[0, WIN_H / 2 - bh - 0.03, 0.11]} />
    </group>
  );
}

/** Sunlight on the floor in front of a window: a soft warm patch, stretched into the room. */
function SunPatch({ length = 3.4, skew = 0.5 }: { length?: number; skew?: number }) {
  const geo = useMemo(() => {
    // a parallelogram on the floor: from the wall (local z = 0) into the room, sheared in x
    const g = new THREE.PlaneGeometry(WIN_W * 1.05, length);
    const p = g.attributes.position as THREE.BufferAttribute;
    for (let i = 0; i < p.count; i++) {
      const yy = p.getY(i); // +y ends up at the wall after the rotation below
      p.setX(i, p.getX(i) - (yy - length / 2) * skew * 0.5);
    }
    g.rotateX(-Math.PI / 2);
    g.translate(0, 0, length / 2);
    return g;
  }, [length, skew]);
  return (
    <mesh geometry={geo} position={[0, 0.008, 0.05]} renderOrder={2}>
      <meshBasicMaterial map={sunPatch()} color={theme.sun} transparent opacity={0.34} depthWrite={false} blending={THREE.AdditiveBlending} />
    </mesh>
  );
}

/** Darkening of the floor along the walls (baked ambient occlusion, cheap enough for "low"). */
function WallFloorShade() {
  const mat = useMemo(
    () => new THREE.MeshBasicMaterial({ map: softShadow(), color: theme.wallShadow, transparent: true, opacity: 0.35, depthWrite: false }),
    [],
  );
  const W = 1.1;
  return (
    <group>
      <mesh geometry={GEO.plane} material={mat} position={[0, 0.005, -HALF_D + W / 2]} rotation={[-Math.PI / 2, 0, 0]} scale={[FLOOR.w, W, 1]} renderOrder={1} />
      <mesh geometry={GEO.plane} material={mat} position={[-HALF_W + W / 2, 0.005, 0]} rotation={[-Math.PI / 2, 0, -Math.PI / 2]} scale={[FLOOR.d, W, 1]} renderOrder={1} />
    </group>
  );
}

/** A woven doormat at the entrance, the road's first step. */
function Doormat() {
  const mat = useMemo(() => new THREE.MeshStandardMaterial({ map: rug("kilim"), roughness: 1 }), []);
  return <RBox size={[1.3, 0.025, 0.8]} radius={0.01} material={mat} position={[ENTRANCE[0], 0.012, ENTRANCE[1]]} castShadow={false} />;
}

export function Room() {
  return (
    <group>
      <Floor />
      <WallFloorShade />
      <Wall axis="back" />
      <Wall axis="left" />
      {WINDOWS.left.map((z) => (
        <group key={`l${z}`} position={[-HALF_W, 0, z]} rotation={[0, Math.PI / 2, 0]}>
          <Window />
          <SunPatch length={3.6} skew={-0.55} />
        </group>
      ))}
      {WINDOWS.back.map((x) => (
        <group key={`b${x}`} position={[x, 0, -HALF_D]}>
          <Window blindsDown={0.3} />
          <SunPatch length={2.8} skew={0.7} />
        </group>
      ))}
      {/* entrance mat */}
      <Doormat />
      <Html position={[ENTRANCE[0], 0.05, ENTRANCE[1] + 0.85]} center className="floor-tag" zIndexRange={[10, 0]}>
        Intrare
      </Html>
    </group>
  );
}
