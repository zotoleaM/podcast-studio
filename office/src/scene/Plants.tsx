// Procedural plants: no models. Monstera (split leaves on stems), ficus (a small tree of instanced
// leaves), snake plant (upright blades), small desk pots.
import { useLayoutEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { PlantKind, Vec2 } from "../layout";
import { theme } from "../theme";
import { MAT, matte } from "./materials";
import { radialGlow, rng } from "./textures";

const leafMat = () => {
  const m = matte(theme.leaf, 0.75).clone();
  m.side = THREE.DoubleSide;
  return m;
};
let LEAF: THREE.MeshStandardMaterial | null = null;
let LEAF_LIGHT: THREE.MeshStandardMaterial | null = null;
function leaves() {
  LEAF ??= leafMat();
  if (!LEAF_LIGHT) {
    LEAF_LIGHT = LEAF.clone();
    LEAF_LIGHT.color.set(theme.leafLight);
  }
  return { dark: LEAF, light: LEAF_LIGHT };
}

/** A tapered round pot (lathe), with a dark soil disc. */
function Pot({ radius, height, color }: { radius: number; height: number; color: THREE.Material }) {
  const geo = useMemo(() => {
    const pts = [
      new THREE.Vector2(0, 0),
      new THREE.Vector2(radius * 0.78, 0),
      new THREE.Vector2(radius, height * 0.92),
      new THREE.Vector2(radius * 1.04, height),
      new THREE.Vector2(radius * 0.94, height),
    ];
    return new THREE.LatheGeometry(pts, 28);
  }, [radius, height]);
  return (
    <group>
      <mesh geometry={geo} material={color} castShadow receiveShadow />
      <mesh position={[0, height * 0.94, 0]} rotation={[-Math.PI / 2, 0, 0]} material={matte("#5b4636", 1)}>
        <circleGeometry args={[radius * 0.92, 24]} />
      </mesh>
    </group>
  );
}

/** A soft round shadow on the floor (cheap contact shadow, also on "low"). */
export function GroundShadow({ radius, opacity = 0.28 }: { radius: number; opacity?: number }) {
  return (
    <mesh position={[0, 0.006, 0]} rotation={[-Math.PI / 2, 0, 0]} scale={radius * 2.4} renderOrder={1}>
      <planeGeometry />
      <meshBasicMaterial map={radialGlow()} color="#000000" transparent opacity={opacity} depthWrite={false} />
    </mesh>
  );
}

/** One monstera leaf: a heart shape with slits from the edge, gently curved. */
function monsteraLeafGeometry(): THREE.BufferGeometry {
  const s = new THREE.Shape();
  const n = 48;
  for (let i = 0; i <= n; i++) {
    const a = (i / n) * Math.PI * 2;
    // heart-ish outline, pointing +y
    const r = 0.5 * (1 - 0.18 * Math.sin(a)) * (1 + 0.12 * Math.cos(2 * a));
    const x = Math.cos(a) * r * 0.95;
    const y = Math.sin(a) * r + 0.5;
    if (i === 0) s.moveTo(x, y);
    else s.lineTo(x, y);
  }
  // slits: thin holes from near the edge towards the midrib
  for (const side of [-1, 1]) {
    for (let k = 0; k < 3; k++) {
      const y = 0.32 + k * 0.2;
      const hole = new THREE.Path();
      hole.moveTo(side * 0.12, y);
      hole.lineTo(side * 0.4, y + 0.06);
      hole.lineTo(side * 0.4, y + 0.1);
      hole.lineTo(side * 0.12, y + 0.025);
      hole.closePath();
      s.holes.push(hole);
    }
  }
  const g = new THREE.ShapeGeometry(s, 8);
  // curve it: the sides droop a little
  const pos = g.attributes.position as THREE.BufferAttribute;
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const y = pos.getY(i);
    pos.setZ(i, -0.35 * x * x - 0.08 * y * y);
  }
  g.computeVertexNormals();
  return g;
}

let MONSTERA_LEAF: THREE.BufferGeometry | null = null;

export function Monstera({ scale = 1 }: { scale?: number }) {
  MONSTERA_LEAF ??= monsteraLeafGeometry();
  const m = MAT();
  const { dark, light } = leaves();
  const stems = useMemo(() => {
    const r = rng(42);
    return Array.from({ length: 11 }, (_, i) => {
      const yaw = (i / 11) * Math.PI * 2 + r() * 0.4;
      const tilt = 0.35 + r() * 0.5;
      const len = 0.9 + r() * 0.7;
      return { yaw, tilt, len, size: 0.55 + r() * 0.3, light: r() > 0.55 };
    });
  }, []);
  return (
    <group scale={scale}>
      <GroundShadow radius={0.4} />
      <Pot radius={0.3} height={0.5} color={m.potDark} />
      {stems.map((s, i) => (
        <group key={i} position={[0, 0.45, 0]} rotation={[0, s.yaw, 0]}>
          <group rotation={[s.tilt, 0, 0]}>
            <mesh position={[0, s.len / 2, 0]} material={dark} castShadow>
              <cylinderGeometry args={[0.012, 0.016, s.len, 6]} />
            </mesh>
            <mesh
              geometry={MONSTERA_LEAF!}
              material={s.light ? light : dark}
              position={[0, s.len - 0.05, 0]}
              rotation={[0.9 - s.tilt, 0, 0]}
              scale={s.size}
              castShadow
            />
          </group>
        </group>
      ))}
    </group>
  );
}

const FICUS_LEAVES = 260;

export function Ficus({ scale = 1 }: { scale?: number }) {
  const m = MAT();
  const ref = useRef<THREE.InstancedMesh>(null);
  const leafGeo = useMemo(() => {
    const g = new THREE.SphereGeometry(0.5, 8, 6);
    g.scale(0.11, 0.022, 0.06);
    return g;
  }, []);
  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const r = rng(9);
    const o = new THREE.Object3D();
    const clumps: [number, number, number, number][] = [
      [0, 1.95, 0, 0.42],
      [0.25, 1.6, 0.15, 0.36],
      [-0.25, 1.5, -0.1, 0.34],
      [0.05, 1.25, -0.2, 0.3],
    ];
    const c = new THREE.Color();
    for (let i = 0; i < FICUS_LEAVES; i++) {
      const [cx, cy, cz, cr] = clumps[i % clumps.length]!;
      const u = r() * Math.PI * 2;
      const v = Math.acos(2 * r() - 1);
      const rr = cr * (0.6 + r() * 0.4);
      o.position.set(cx + rr * Math.sin(v) * Math.cos(u), cy + rr * Math.cos(v) * 0.8, cz + rr * Math.sin(v) * Math.sin(u));
      o.rotation.set(r() * 1.2 - 0.6, r() * Math.PI * 2, r() * 1.2 - 0.6);
      o.updateMatrix();
      mesh.setMatrixAt(i, o.matrix);
      mesh.setColorAt(i, c.set(r() > 0.5 ? theme.leaf : r() > 0.5 ? theme.leafLight : theme.leafDark));
    }
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  }, []);
  const leafMaterial = useMemo(() => new THREE.MeshStandardMaterial({ roughness: 0.75 }), []);
  return (
    <group scale={scale}>
      <GroundShadow radius={0.38} />
      <Pot radius={0.26} height={0.42} color={m.pot} />
      <mesh position={[0, 0.95, 0]} material={m.woodDark} castShadow>
        <cylinderGeometry args={[0.03, 0.045, 1.2, 8]} />
      </mesh>
      <mesh position={[0.12, 1.35, 0.05]} rotation={[0, 0, -0.5]} material={m.woodDark} castShadow>
        <cylinderGeometry args={[0.015, 0.02, 0.5, 6]} />
      </mesh>
      <instancedMesh ref={ref} args={[leafGeo, leafMaterial, FICUS_LEAVES]} castShadow />
    </group>
  );
}

let BLADE: THREE.BufferGeometry | null = null;
function bladeGeometry() {
  const s = new THREE.Shape();
  s.moveTo(-0.05, 0);
  s.quadraticCurveTo(-0.07, 0.5, 0, 1);
  s.quadraticCurveTo(0.07, 0.5, 0.05, 0);
  s.closePath();
  return new THREE.ShapeGeometry(s, 6);
}

export function SnakePlant({ scale = 1 }: { scale?: number }) {
  BLADE ??= bladeGeometry();
  const m = MAT();
  const { dark, light } = leaves();
  const blades = useMemo(() => {
    const r = rng(3);
    return Array.from({ length: 9 }, (_, i) => ({
      yaw: (i / 9) * Math.PI * 2 + r() * 0.3,
      tilt: 0.05 + r() * 0.22,
      h: 0.7 + r() * 0.5,
      off: 0.04 + r() * 0.08,
      light: i % 3 === 0,
    }));
  }, []);
  return (
    <group scale={scale}>
      <GroundShadow radius={0.3} />
      <Pot radius={0.22} height={0.36} color={m.cream} />
      {blades.map((b, i) => (
        <group key={i} position={[0, 0.33, 0]} rotation={[0, b.yaw, 0]}>
          <mesh geometry={BLADE!} material={b.light ? light : dark} position={[0, 0, b.off]} rotation={[b.tilt, 0, 0]} scale={[1, b.h, 1]} castShadow />
        </group>
      ))}
    </group>
  );
}

/** A small pot for a desk top. */
export function SmallPlant({ position }: { position: [number, number, number] }) {
  BLADE ??= bladeGeometry();
  const m = MAT();
  const { dark, light } = leaves();
  return (
    <group position={position}>
      <Pot radius={0.07} height={0.1} color={m.pot} />
      {[0, 1, 2, 3, 4].map((i) => (
        <mesh
          key={i}
          geometry={BLADE!}
          material={i % 2 ? light : dark}
          position={[0, 0.09, 0]}
          rotation={[0.5, (i / 5) * Math.PI * 2, 0]}
          scale={[1.3, 0.2, 1]}
          castShadow
        />
      ))}
    </group>
  );
}

export function Plant({ at, kind, scale }: { at: Vec2; kind: PlantKind; scale?: number }) {
  return (
    <group position={[at[0], 0, at[1]]}>
      {kind === "monstera" && <Monstera scale={scale} />}
      {kind === "ficus" && <Ficus scale={scale} />}
      {kind === "snake" && <SnakePlant scale={scale} />}
      {kind === "small" && <SmallPlant position={[0, 0, 0]} />}
    </group>
  );
}
