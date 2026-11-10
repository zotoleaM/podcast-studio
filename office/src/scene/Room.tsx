import { Grid, Html } from "@react-three/drei";
import { ENTRANCE, FLOOR, WALL_HEIGHT } from "../layout";
import { Box } from "./Box";
import { MAT } from "./materials";

const T = 0.2; // wall thickness

/** Floor, the two back walls with windows, skirting, the entrance mat. */
export function Room() {
  const halfW = FLOOR.w / 2;
  const halfD = FLOOR.d / 2;
  const windowsBack = [-5.0, 0.8];
  const windowsLeft = [-5.5, 0.6];
  return (
    <group>
      {/* floor slab, slightly thicker than a plane so its edge reads as a model base */}
      <Box size={[FLOOR.w, 0.3, FLOOR.d]} material={MAT.floor} position={[0, -0.15, 0]} castShadow={false} />
      <Grid
        position={[0, 0.002, 0]}
        args={[FLOOR.w, FLOOR.d]}
        cellSize={1}
        cellThickness={0.6}
        cellColor="#e2d5bd"
        sectionSize={5}
        sectionThickness={0.9}
        sectionColor="#d8c8aa"
        fadeDistance={60}
        fadeStrength={0}
        infiniteGrid={false}
      />

      {/* back wall (z = -halfD) */}
      <Box size={[FLOOR.w + T, WALL_HEIGHT, T]} material={MAT.wall} grounded position={[0, 0, -halfD - T / 2]} />
      <Box size={[FLOOR.w, 0.12, 0.04]} material={MAT.wallTrim} grounded position={[0, 0, -halfD + 0.02]} />
      {windowsBack.map((x) => (
        <Box key={x} size={[3.2, 1.5, 0.04]} material={MAT.window} position={[x, 1.75, -halfD + 0.01]} />
      ))}

      {/* left wall (x = -halfW) */}
      <Box size={[T, WALL_HEIGHT, FLOOR.d]} material={MAT.wall} grounded position={[-halfW - T / 2, 0, 0]} />
      <Box size={[0.04, 0.12, FLOOR.d]} material={MAT.wallTrim} grounded position={[-halfW + 0.02, 0, 0]} />
      {windowsLeft.map((z) => (
        <Box key={z} size={[0.04, 1.5, 2.6]} material={MAT.window} position={[-halfW + 0.01, 1.75, z]} />
      ))}

      {/* entrance */}
      <Box size={[1.6, 0.02, 1.1]} material={MAT.woodDark} position={[ENTRANCE[0], 0.01, ENTRANCE[1]]} castShadow={false} />
      <Html position={[ENTRANCE[0], 0.05, ENTRANCE[1] + 0.9]} center className="floor-tag" zIndexRange={[10, 0]}>
        Intrare
      </Html>
    </group>
  );
}
