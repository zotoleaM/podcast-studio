import type { ThreeElements } from "@react-three/fiber";
import type * as THREE from "three";
import { GEO } from "./materials";

type MeshProps = Omit<ThreeElements["mesh"], "geometry" | "material">;

/** A unit box scaled to `size`, sitting on its own bottom face when `grounded`. */
export function Box({
  size,
  material,
  grounded = false,
  position = [0, 0, 0],
  castShadow = true,
  receiveShadow = true,
  ...rest
}: MeshProps & {
  size: [number, number, number];
  material: THREE.Material;
  grounded?: boolean;
  position?: [number, number, number];
}) {
  const [x, y, z] = position;
  return (
    <mesh
      geometry={GEO.box}
      material={material}
      scale={size}
      position={[x, grounded ? y + size[1] / 2 : y, z]}
      castShadow={castShadow}
      receiveShadow={receiveShadow}
      {...rest}
    />
  );
}

export function Cylinder({
  radius,
  height,
  material,
  position = [0, 0, 0],
  ...rest
}: MeshProps & {
  radius: number;
  height: number;
  material: THREE.Material;
  position?: [number, number, number];
}) {
  return (
    <mesh
      geometry={GEO.cylinder}
      material={material}
      scale={[radius * 2, height, radius * 2]}
      position={position}
      castShadow
      receiveShadow
      {...rest}
    />
  );
}
