import { Html } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { useRef } from "react";
import type * as THREE from "three";
import { YOUR_DESK } from "../layout";
import { Box } from "./Box";
import { Desk } from "./Desk";
import { MAT } from "./materials";

/** „Biroul tău”: an empty desk on a warm rug; a pulsing folder per pending decision. */
export function YourDesk({ pending, onOpen }: { pending: number; onOpen?: () => void }) {
  const [x, z] = YOUR_DESK.pos;
  return (
    <group>
      <Box size={[3.4, 0.012, 2.6]} material={MAT.rug} position={[x, 0.006, z + 0.2]} castShadow={false} />
      <Desk spot={YOUR_DESK} empty topMaterial={MAT.yourDesk}>
        {/* the in-tray */}
        <Box size={[0.42, 0.04, 0.32]} material={MAT.woodDark} position={[0.45, 0.76, 0.05]} />
        {Array.from({ length: Math.min(pending, 3) }, (_, i) => (
          <Folder key={i} position={[0.45, 0.8 + i * 0.03, 0.05]} onClick={onOpen} />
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
      <meshStandardMaterial color="#f0c341" emissive="#f0c341" emissiveIntensity={0.25} roughness={0.6} />
    </mesh>
  );
}
