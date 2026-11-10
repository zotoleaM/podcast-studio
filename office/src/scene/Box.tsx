import type { ThreeElements } from "@react-three/fiber";
import type * as THREE from "three";
import { GEO, roundedBox } from "./materials";

type MeshProps = Omit<ThreeElements["mesh"], "geometry" | "material" | "position">;
type V3 = [number, number, number];

interface BoxProps extends MeshProps {
  size: V3;
  material: THREE.Material | THREE.Material[];
  /** Sits on its own bottom face at `position.y`. */
  grounded?: boolean;
  position?: V3;
  /** Corner radius; 0 = sharp box. Default: slightly rounded furniture. */
  radius?: number;
}

/** Furniture block: a box with slightly rounded corners (shared geometry per size). */
export function RBox({ size, material, grounded = false, position = [0, 0, 0], radius, castShadow = true, receiveShadow = true, ...rest }: BoxProps) {
  const [x, y, z] = position;
  const sharp = radius === 0;
  return (
    <mesh
      geometry={sharp ? GEO.box : roundedBox(size[0], size[1], size[2], radius)}
      scale={sharp ? size : [1, 1, 1]}
      material={material}
      position={[x, grounded ? y + size[1] / 2 : y, z]}
      castShadow={castShadow}
      receiveShadow={receiveShadow}
      {...rest}
    />
  );
}

/** A sharp box (walls, slabs, thin panels). */
export function Box(props: BoxProps) {
  return <RBox radius={0} {...props} />;
}

export function Cylinder({
  radius,
  height,
  material,
  position = [0, 0, 0],
  castShadow = true,
  receiveShadow = true,
  ...rest
}: MeshProps & { radius: number; height: number; material: THREE.Material; position?: V3 }) {
  return (
    <mesh
      geometry={GEO.cylinder}
      material={material}
      scale={[radius * 2, height, radius * 2]}
      position={position}
      castShadow={castShadow}
      receiveShadow={receiveShadow}
      {...rest}
    />
  );
}
