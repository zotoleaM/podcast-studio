import { Html } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import type * as THREE from "three";
import { YOUR_DESK } from "../layout";
import { theme } from "../theme";
import { RBox } from "./Box";
import { Rug } from "./Decor";
import { Desk, DeskLamp, TOP_Y } from "./Desk";
import { MAT, matte } from "./materials";

/** „Biroul tău”: an empty desk on a warm rug; a pulsing folder per pending decision. */
export function YourDesk({ pending, onOpen }: { pending: number; onOpen?: () => void }) {
  const [x, z] = YOUR_DESK.pos;
  const m = MAT();
  return (
    <group>
      <Rug at={[x, z + 0.1]} size={[3.0, 2.2]} pattern="kilim" />
      <Desk spot={YOUR_DESK} empty plant>
        {/* the in-tray, a notebook and a lamp */}
        <RBox size={[0.42, 0.05, 0.32]} radius={0.01} material={m.wood} position={[0.42, TOP_Y + 0.025, 0.05]} />
        <RBox size={[0.3, 0.02, 0.22]} radius={0.006} material={matte(theme.accent.blue, 0.8)} position={[-0.15, TOP_Y + 0.01, -0.08]} rotation={[0, 0.2, 0]} />
        <DeskLamp position={[-0.62, TOP_Y, 0.2]} />
        {Array.from({ length: Math.min(pending, 3) }, (_, i) => (
          <Folder key={i} position={[0.42, TOP_Y + 0.07 + i * 0.03, 0.05]} onClick={onOpen} />
        ))}
      </Desk>
      <Html position={[x, 1.55, z]} center className="your-desk-tag" zIndexRange={[10, 0]}>
        Biroul tău{pending > 0 ? ` · ${pending}` : ""}
      </Html>
    </group>
  );
}

function Folder({ position, onClick }: { position: [number, number, number]; onClick?: () => void }) {
  const ref = useRef<THREE.Mesh>(null);
  useFrame(({ clock }) => {
    const s = 1 + 0.08 * Math.sin(clock.elapsedTime * 5);
    ref.current?.scale.set(0.34 * s, 0.025, 0.25 * s);
  });
  return (
    <mesh
      ref={ref}
      position={position}
      castShadow
      onClick={(e) => {
        e.stopPropagation();
        onClick?.();
      }}
      onPointerOver={() => (document.body.style.cursor = onClick ? "pointer" : "")}
      onPointerOut={() => (document.body.style.cursor = "")}
    >
      <boxGeometry />
      <meshStandardMaterial color={theme.accent.mustard} emissive={theme.accent.mustard} emissiveIntensity={0.35} roughness={0.6} />
    </mesh>
  );
}
