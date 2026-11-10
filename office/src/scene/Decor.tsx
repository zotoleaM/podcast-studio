// What makes the office lived-in: frames and posters on the walls, a clock, Victor's whiteboard,
// the coffee corner (sofa, cushions, low table, counter) and patterned rugs.
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { COFFEE, FLOOR, WHITEBOARD, type Vec2 } from "../layout";
import { theme } from "../theme";
import { Box, Cylinder, RBox } from "./Box";
import { GEO, MAT, matte } from "./materials";
import { GroundShadow } from "./Plants";
import { artwork, fabric, rug, whiteboard, type RugPattern } from "./textures";

const HALF_W = FLOOR.w / 2;
const HALF_D = FLOOR.d / 2;

function artMaterial(variant: number) {
  return new THREE.MeshStandardMaterial({ map: artwork(variant), roughness: 0.9 });
}

/** A picture frame on a wall (local +z = into the room). */
function Frame({ w, h, variant, at, frame = "wood" }: { w: number; h: number; variant: number; at: [number, number]; frame?: "wood" | "white" | "dark" }) {
  const m = MAT();
  const art = useMemo(() => artMaterial(variant), [variant]);
  const fm = frame === "wood" ? m.wood : frame === "white" ? m.white : m.ink;
  return (
    <group position={[at[0], at[1], 0.03]}>
      <RBox size={[w, h, 0.05]} radius={0.012} material={fm} castShadow={false} />
      <Box size={[w - 0.08, h - 0.08, 0.01]} material={m.cream} position={[0, 0, 0.026]} castShadow={false} />
      <mesh position={[0, 0, 0.033]} scale={[w - 0.22, h - 0.22, 1]} material={art}>
        <planeGeometry />
      </mesh>
    </group>
  );
}

/** A gallery of frames, laid out on a wall plane (x along the wall, y up). */
function Gallery({ frames }: { frames: { w: number; h: number; at: [number, number]; frame?: "wood" | "white" | "dark" }[] }) {
  return (
    <>
      {frames.map((f, i) => (
        <Frame key={i} {...f} variant={i + frames.length} />
      ))}
    </>
  );
}

/** A wall clock showing the real time. */
function Clock() {
  const m = MAT();
  const hour = useRef<THREE.Group>(null);
  const minute = useRef<THREE.Group>(null);
  useFrame(() => {
    const now = new Date();
    const min = now.getMinutes() + now.getSeconds() / 60;
    const hr = (now.getHours() % 12) + min / 60;
    if (minute.current) minute.current.rotation.z = -(min / 60) * Math.PI * 2;
    if (hour.current) hour.current.rotation.z = -(hr / 12) * Math.PI * 2;
  });
  return (
    <group>
      <Cylinder radius={0.34} height={0.06} material={m.ink} rotation={[Math.PI / 2, 0, 0]} position={[0, 0, 0.03]} castShadow={false} />
      <Cylinder radius={0.31} height={0.065} material={m.white} rotation={[Math.PI / 2, 0, 0]} position={[0, 0, 0.032]} castShadow={false} />
      {Array.from({ length: 12 }, (_, i) => {
        const a = (i / 12) * Math.PI * 2;
        return <Box key={i} size={[0.015, i % 3 ? 0.03 : 0.06, 0.005]} material={m.ink} position={[Math.sin(a) * 0.26, Math.cos(a) * 0.26, 0.067]} rotation={[0, 0, -a]} castShadow={false} />;
      })}
      <group ref={hour} position={[0, 0, 0.07]}>
        <Box size={[0.025, 0.16, 0.006]} material={m.ink} position={[0, 0.07, 0]} castShadow={false} />
      </group>
      <group ref={minute} position={[0, 0, 0.075]}>
        <Box size={[0.016, 0.24, 0.006]} material={m.ink} position={[0, 0.11, 0]} castShadow={false} />
      </group>
    </group>
  );
}

/** A fabric pennant hanging from a stick: the studio's mic logo, drawn with primitives. */
function Pennant() {
  const m = MAT();
  return (
    <group>
      <Cylinder radius={0.012} height={0.62} material={m.woodDark} rotation={[0, 0, Math.PI / 2]} position={[0, 0.42, 0.04]} castShadow={false} />
      <mesh position={[0, 0.06, 0.03]} material={m.cream}>
        <shapeGeometry
          args={[
            (() => {
              const s = new THREE.Shape();
              s.moveTo(-0.27, 0.36);
              s.lineTo(0.27, 0.36);
              s.lineTo(0.27, -0.24);
              s.lineTo(0, -0.38);
              s.lineTo(-0.27, -0.24);
              s.closePath();
              return s;
            })(),
          ]}
        />
      </mesh>
      {/* microphone */}
      <RBox size={[0.11, 0.18, 0.02]} radius={0.05} material={m.ink} position={[0, 0.12, 0.04]} castShadow={false} />
      <Box size={[0.02, 0.1, 0.01]} material={m.ink} position={[0, -0.02, 0.04]} castShadow={false} />
      <Box size={[0.12, 0.02, 0.01]} material={m.ink} position={[0, -0.07, 0.04]} castShadow={false} />
    </group>
  );
}

/** Everything hung on the back wall (z = -HALF_D) and on the left wall (x = -HALF_W). */
export function WallDecor() {
  return (
    <group>
      {/* back wall: a gallery above the sofa, a clock next to the window */}
      <group position={[COFFEE.sofa[0], 0, -HALF_D]}>
        <Gallery
          frames={[
            { w: 0.7, h: 0.9, at: [-1.0, 2.05] },
            { w: 0.5, h: 0.5, at: [-0.25, 2.35], frame: "white" },
            { w: 0.5, h: 0.4, at: [-0.25, 1.75] },
            { w: 0.9, h: 0.65, at: [0.6, 2.1], frame: "dark" },
            { w: 0.36, h: 0.46, at: [1.35, 2.35] },
            { w: 0.36, h: 0.36, at: [1.35, 1.8], frame: "white" },
            { w: 0.3, h: 0.3, at: [-1.6, 1.65], frame: "white" },
          ]}
        />
      </group>
      <group position={[3.4, 2.4, -HALF_D]}>
        <Clock />
      </group>
      {/* left wall: frames between the windows, the pennant near Dana */}
      <group position={[-HALF_W, 0, -1.7]} rotation={[0, Math.PI / 2, 0]}>
        <Gallery
          frames={[
            { w: 0.6, h: 0.8, at: [-0.5, 2.0] },
            { w: 0.45, h: 0.45, at: [0.25, 2.2], frame: "white" },
            { w: 0.45, h: 0.35, at: [0.25, 1.7] },
          ]}
        />
      </group>
      <group position={[-HALF_W, 1.85, 6.85]} rotation={[0, Math.PI / 2, 0]}>
        <Pennant />
      </group>
    </group>
  );
}

/** A rug lying on the floor with a pattern. */
export function Rug({ at, size, pattern, rotation = 0 }: { at: Vec2; size: [number, number]; pattern: RugPattern; rotation?: number }) {
  const mat = useMemo(() => new THREE.MeshStandardMaterial({ map: rug(pattern), roughness: 1 }), [pattern]);
  if (pattern === "round") {
    return (
      <mesh position={[at[0], 0.012, at[1]]} rotation={[-Math.PI / 2, 0, rotation]} scale={[size[0], size[1], 1]} material={mat} receiveShadow>
        <circleGeometry args={[0.5, 40]} />
      </mesh>
    );
  }
  return (
    <group position={[at[0], 0, at[1]]} rotation={[0, rotation, 0]}>
      <RBox size={[size[0], 0.02, size[1]]} radius={0.008} material={mat} position={[0, 0.01, 0]} castShadow={false} />
    </group>
  );
}

function Cushion({ position, rotation, color, size = [0.42, 0.42, 0.14] }: { position: [number, number, number]; rotation: [number, number, number]; color: string; size?: [number, number, number] }) {
  return <RBox size={size} radius={0.06} material={matte(color, 1)} position={position} rotation={rotation} />;
}

/** The coffee corner: a lavender sofa against the back wall, cushions, a throw, a low table. */
export function CoffeeCorner() {
  const m = MAT();
  const [sx, sz] = COFFEE.sofa;
  const throwMat = useMemo(() => new THREE.MeshStandardMaterial({ map: fabric(theme.accent.terracotta, theme.cream), roughness: 1 }), []);
  const L = 2.6;
  return (
    <group>
      <Rug at={[sx, sz + 1.5]} size={[3.6, 2.6]} pattern="blocks" />
      <group position={[sx, 0, sz]}>
        <GroundShadow radius={1.3} opacity={0.18} />
        {/* base and seat */}
        <RBox size={[L, 0.3, 0.9]} radius={0.08} material={m.lavender} grounded position={[0, 0.1, 0.05]} />
        {[-1, 0, 1].map((i) => (
          <RBox key={i} size={[L / 3 - 0.04, 0.16, 0.72]} radius={0.07} material={m.lavenderLight} grounded position={[(i * L) / 3, 0.4, 0.13]} />
        ))}
        {/* back cushions */}
        {[-1, 0, 1].map((i) => (
          <RBox key={i} size={[L / 3 - 0.04, 0.5, 0.22]} radius={0.09} material={m.lavender} grounded position={[(i * L) / 3, 0.42, -0.26]} rotation={[-0.12, 0, 0]} />
        ))}
        {/* arms */}
        {[-1, 1].map((s) => (
          <RBox key={s} size={[0.22, 0.52, 0.9]} radius={0.09} material={m.lavender} grounded position={[s * (L / 2 + 0.06), 0.1, 0.05]} />
        ))}
        {/* legs */}
        {[-1, 1].map((sx2) =>
          [-1, 1].map((sz2) => <Cylinder key={`${sx2}${sz2}`} radius={0.025} height={0.1} material={m.woodDark} position={[sx2 * (L / 2), 0.05, sz2 * 0.38 + 0.05]} />),
        )}
        <Cushion position={[-0.85, 0.78, -0.05]} rotation={[-0.35, 0.25, 0.1]} color={theme.sage} />
        <Cushion position={[-0.4, 0.74, -0.02]} rotation={[-0.35, -0.1, -0.05]} color={theme.cream} size={[0.36, 0.36, 0.12]} />
        <Cushion position={[0.95, 0.78, -0.05]} rotation={[-0.3, -0.3, -0.12]} color={theme.sageDark} />
        {/* a throw over the right arm */}
        <RBox size={[0.5, 0.04, 0.95]} radius={0.02} material={throwMat} position={[L / 2 + 0.02, 0.63, 0.05]} rotation={[0, 0, -0.08]} />
        <RBox size={[0.04, 0.4, 0.95]} radius={0.02} material={throwMat} position={[L / 2 + 0.28, 0.43, 0.05]} />
      </group>
      {/* low round table with mugs */}
      <group position={[sx, 0, sz + 1.45]}>
        <GroundShadow radius={0.5} opacity={0.2} />
        <Cylinder radius={0.5} height={0.06} material={m.woodLight} position={[0, 0.4, 0]} />
        <Cylinder radius={0.42} height={0.04} material={m.woodLightDark} position={[0, 0.12, 0]} />
        {[0, 1, 2].map((i) => {
          const a = (i / 3) * Math.PI * 2;
          return <Cylinder key={i} radius={0.025} height={0.38} material={m.woodDark} position={[Math.sin(a) * 0.32, 0.2, Math.cos(a) * 0.32]} />;
        })}
        <Cylinder radius={0.045} height={0.1} material={matte(theme.accent.mustard, 0.6)} position={[0.15, 0.48, 0.05]} />
        <Cylinder radius={0.045} height={0.1} material={matte(theme.sage, 0.6)} position={[-0.12, 0.48, -0.1]} />
        <RBox size={[0.3, 0.05, 0.22]} radius={0.01} material={matte(theme.accent.blue, 0.8)} position={[-0.05, 0.455, 0.2]} rotation={[0, 0.3, 0]} />
        <RBox size={[0.28, 0.04, 0.2]} radius={0.01} material={m.cream} position={[-0.05, 0.5, 0.2]} rotation={[0, 0.1, 0]} />
      </group>
      <CoffeeCounter />
    </group>
  );
}

/** The counter on the back wall: wooden cabinets, a coffee machine, mugs, a shelf with jars. */
function CoffeeCounter() {
  const m = MAT();
  const [cx, cz] = COFFEE.counter;
  const W = 2.2;
  const D = 0.6;
  return (
    <group position={[cx, 0, cz]}>
      <RBox size={[W, 0.86, D]} radius={0.03} material={m.wood} grounded position={[0, 0, 0]} />
      {[-1, 0, 1].map((i) => (
        <group key={i}>
          <RBox size={[W / 3 - 0.06, 0.7, 0.02]} radius={0.01} material={m.woodDark} position={[(i * W) / 3, 0.45, D / 2 + 0.005]} />
          <Box size={[0.12, 0.02, 0.02]} material={m.cream} position={[(i * W) / 3, 0.72, D / 2 + 0.02]} />
        </group>
      ))}
      <RBox size={[W + 0.06, 0.05, D + 0.04]} radius={0.015} material={m.cream} position={[0, 0.885, 0]} />
      {/* coffee machine */}
      <RBox size={[0.36, 0.42, 0.34]} radius={0.04} material={m.ink} grounded position={[-0.6, 0.91, -0.05]} />
      <RBox size={[0.22, 0.04, 0.12]} radius={0.01} material={m.metal} position={[-0.6, 1.02, 0.14]} />
      <mesh position={[-0.52, 1.22, 0.125]} geometry={GEO.sphere} scale={0.03} material={MAT().lampShade} />
      {[0.0, 0.14, 0.28].map((x, i) => (
        <Cylinder key={i} radius={0.045} height={0.1} material={matte([theme.cream, theme.sage, theme.accent.terracotta][i]!, 0.6)} position={[x, 0.96, 0.08]} />
      ))}
      <Cylinder radius={0.09} height={0.22} material={m.white} position={[0.7, 1.02, -0.05]} />
      {/* shelf with jars */}
      <RBox size={[W * 0.8, 0.04, 0.24]} radius={0.01} material={m.wood} position={[0, 1.75, -0.18]} />
      {[-0.6, -0.3, 0, 0.35, 0.65].map((x, i) => (
        <Cylinder key={i} radius={0.065} height={0.18 + (i % 2) * 0.06} material={i % 2 ? m.cream : m.glass} position={[x, 1.86 + (i % 2) * 0.03, -0.18]} />
      ))}
    </group>
  );
}

/** Victor's whiteboard on wheels, with the timeline sketch and sticky notes. */
export function Whiteboard() {
  const m = MAT();
  const board = useMemo(() => new THREE.MeshStandardMaterial({ map: whiteboard(), roughness: 0.4 }), []);
  const [x, z] = WHITEBOARD;
  return (
    <group position={[x, 0, z]} rotation={[0, 0.55, 0]}>
      <GroundShadow radius={0.7} opacity={0.15} />
      <RBox size={[1.7, 1.12, 0.05]} radius={0.02} material={m.white} position={[0, 1.45, 0]} />
      <mesh position={[0, 1.45, 0.027]} scale={[1.6, 1.02, 1]} material={board}>
        <planeGeometry />
      </mesh>
      <RBox size={[1.7, 0.05, 0.12]} radius={0.015} material={m.metal} position={[0, 0.88, 0.04]} />
      {[-0.8, 0.8].map((s) => (
        <group key={s}>
          <RBox size={[0.04, 1.85, 0.04]} radius={0.01} material={m.metal} grounded position={[s, 0.06, 0]} />
          <RBox size={[0.04, 0.04, 0.5]} radius={0.01} material={m.metal} position={[s, 0.08, 0]} />
          {[-0.22, 0.22].map((w) => (
            <Cylinder key={w} radius={0.035} height={0.03} material={m.ink} rotation={[0, 0, Math.PI / 2]} position={[s, 0.035, w]} />
          ))}
        </group>
      ))}
    </group>
  );
}

/** A floor lamp with a warm shade. */
export function FloorLamp({ at }: { at: Vec2 }) {
  const m = MAT();
  return (
    <group position={[at[0], 0, at[1]]}>
      <GroundShadow radius={0.3} opacity={0.18} />
      <Cylinder radius={0.16} height={0.03} material={m.ink} position={[0, 0.015, 0]} />
      <Cylinder radius={0.014} height={1.5} material={m.ink} position={[0, 0.78, 0]} />
      <mesh position={[0, 1.62, 0]} material={m.lampShade} castShadow>
        <cylinderGeometry args={[0.16, 0.24, 0.3, 28, 1, true]} />
      </mesh>
    </group>
  );
}


const BOOK_COLORS = [theme.sage, theme.accent.terracotta, theme.lavender, theme.cream, theme.accent.blue, theme.accent.mustard, theme.sageDark];

/** A row of books on a shelf, `w` wide, starting at the shelf's left end. */
function Books({ w, seed }: { w: number; seed: number }) {
  const items = useMemo(() => {
    const out: { x: number; h: number; t: number; c: string; lean: number }[] = [];
    let x = 0.04;
    let i = seed;
    while (x < w - 0.3) {
      const t = 0.04 + ((i * 7) % 5) * 0.008;
      const h = 0.2 + ((i * 13) % 7) * 0.012;
      out.push({ x: x + t / 2, h, t, c: BOOK_COLORS[i % BOOK_COLORS.length]!, lean: i % 9 === 4 ? 0.25 : 0 });
      x += t + 0.006;
      i++;
      if (i % 11 === 0) x += 0.18; // a gap
    }
    return out;
  }, [w, seed]);
  return (
    <>
      {items.map((b, i) => (
        <RBox key={i} size={[b.t, b.h, 0.17]} radius={0.006} material={matte(b.c, 0.9)} position={[b.x - w / 2, b.h / 2, 0]} rotation={[0, 0, b.lean]} castShadow={false} />
      ))}
    </>
  );
}

/** A low bookcase against the left wall, under the frames between the windows. */
export function Bookcase() {
  const m = MAT();
  const W = 1.8;
  const levels = [0.06, 0.5, 0.94];
  return (
    <group position={[-HALF_W + 0.2, 0, -1.7]} rotation={[0, Math.PI / 2, 0]}>
      <GroundShadow radius={0.8} opacity={0.15} />
      <RBox size={[W, 1.3, 0.36]} radius={0.02} material={m.woodLight} grounded />
      {levels.map((y, i) => (
        <group key={y} position={[0, y + 0.06, 0.04]}>
          <RBox size={[W - 0.08, 0.4, 0.3]} radius={0.01} material={m.woodLightDark} position={[0, 0.2, -0.01]} castShadow={false} />
          <group position={[0, 0.02, 0.04]}>
            <Books w={W - 0.12} seed={i * 17 + 3} />
          </group>
        </group>
      ))}
      <group position={[0.55, 1.3, 0]}>
        <Cylinder radius={0.09} height={0.14} material={m.pot} position={[0, 0.07, 0]} />
        <mesh position={[0, 0.2, 0]} geometry={GEO.sphere} scale={[0.22, 0.16, 0.22]} material={matte(theme.leafLight, 0.8)} castShadow />
      </group>
      <RBox size={[0.3, 0.22, 0.04]} radius={0.01} material={m.cream} position={[-0.4, 1.42, -0.05]} rotation={[-0.15, 0.1, 0]} />
    </group>
  );
}

/** By the entrance: a coat rack, a bench with a basket and an umbrella stand. */
export function EntranceCorner() {
  const m = MAT();
  return (
    <group>
      {/* bench along the front edge, right of the reception */}
      <group position={[9.35, 0, 5.2]} rotation={[0, -Math.PI / 2, 0]}>
        <GroundShadow radius={0.6} opacity={0.15} />
        <RBox size={[1.2, 0.08, 0.4]} radius={0.02} material={m.woodLight} position={[0, 0.44, 0]} />
        {[-0.5, 0.5].map((x) => (
          <RBox key={x} size={[0.06, 0.4, 0.36]} radius={0.01} material={m.woodLightDark} grounded position={[x, 0, 0]} />
        ))}
        <RBox size={[0.4, 0.1, 0.32]} radius={0.04} material={matte(theme.sage, 1)} position={[-0.25, 0.53, 0]} />
        {/* a woven basket under the bench */}
        <Cylinder radius={0.16} height={0.26} material={matte(theme.accent.mustard, 0.95)} position={[0.25, 0.13, 0]} />
      </group>
      {/* coat rack */}
      <group position={[9.5, 0, 3.4]}>
        <GroundShadow radius={0.3} opacity={0.2} />
        <Cylinder radius={0.2} height={0.03} material={m.woodDark} position={[0, 0.015, 0]} />
        <Cylinder radius={0.022} height={1.75} material={m.woodDark} position={[0, 0.88, 0]} />
        {[0, 1, 2, 3].map((i) => {
          const a = (i / 4) * Math.PI * 2;
          return <Cylinder key={i} radius={0.012} height={0.2} material={m.woodDark} position={[Math.sin(a) * 0.08, 1.68, Math.cos(a) * 0.08]} rotation={[Math.cos(a) * 0.9, 0, -Math.sin(a) * 0.9]} />;
        })}
        <RBox size={[0.36, 0.7, 0.14]} radius={0.06} material={matte(theme.accent.terracotta, 1)} position={[0.12, 1.32, 0.05]} rotation={[0, 0.3, 0.12]} />
        <RBox size={[0.3, 0.55, 0.12]} radius={0.05} material={matte(theme.lavender, 1)} position={[-0.1, 1.4, -0.06]} rotation={[0, -0.5, -0.1]} />
      </group>
    </group>
  );
}

/** A round pouf. */
export function Pouf({ at, color }: { at: Vec2; color: string }) {
  return (
    <group position={[at[0], 0, at[1]]}>
      <GroundShadow radius={0.32} opacity={0.2} />
      <mesh position={[0, 0.2, 0]} material={matte(color, 1)} castShadow receiveShadow>
        <cylinderGeometry args={[0.28, 0.3, 0.4, 28]} />
      </mesh>
      <mesh position={[0, 0.4, 0]} scale={[0.28, 0.05, 0.28]} geometry={GEO.sphere} material={matte(color, 1)} />
    </group>
  );
}
