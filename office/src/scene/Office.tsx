import { OrbitControls } from "@react-three/drei";
import { Canvas } from "@react-three/fiber";
import { CHARACTERS, DESKS, PEOPLE, PLANTS } from "../layout";
import { isRackActive, useOffice } from "../store/agents";
import { Desk } from "./Desk";
import { ChartWall, DeliveredShelf, FlowRoad, GlassOffice, Plant, ServerRack } from "./Props";
import { Room } from "./Room";
import { YourDesk } from "./YourDesk";

// Isometric-ish view: ~45° around Y, ~35° above the floor (docs/OFFICE_3D.md).
const AZIMUTH = Math.PI / 4;
const ELEVATION = (35 * Math.PI) / 180;
const DIST = 60;
const CAMERA_POS: [number, number, number] = [
  DIST * Math.cos(ELEVATION) * Math.sin(AZIMUTH),
  DIST * Math.sin(ELEVATION),
  DIST * Math.cos(ELEVATION) * Math.cos(AZIMUTH),
];
const POLAR = Math.PI / 2 - ELEVATION;

export function Office({ onOpenApprovals }: { onOpenApprovals?: () => void }) {
  return (
    <Canvas
      shadows
      orthographic
      dpr={[1, 2]}
      camera={{ position: CAMERA_POS, zoom: 38, near: 0.1, far: 200 }}
      className="office-canvas"
    >
      <color attach="background" args={["#f6f1e7"]} />
      <hemisphereLight args={["#fff8ec", "#d9c9ad", 1.1]} />
      <directionalLight
        position={[10, 18, 8]}
        intensity={1.6}
        color="#fff3e0"
        castShadow
        shadow-mapSize={[2048, 2048]}
        shadow-camera-left={-18}
        shadow-camera-right={18}
        shadow-camera-top={16}
        shadow-camera-bottom={-16}
        shadow-camera-near={1}
        shadow-camera-far={60}
        shadow-bias={-0.0004}
        shadow-radius={6}
      />
      <OrbitControls
        target={[0, 0, 0]}
        enablePan
        screenSpacePanning
        minZoom={20}
        maxZoom={110}
        minPolarAngle={POLAR - 0.2}
        maxPolarAngle={POLAR + 0.15}
        minAzimuthAngle={AZIMUTH - 0.45}
        maxAzimuthAngle={AZIMUTH + 0.45}
        enableDamping
      />
      <OfficeContents onOpenApprovals={onOpenApprovals} />
    </Canvas>
  );
}

function OfficeContents({ onOpenApprovals }: { onOpenApprovals?: () => void }) {
  const characters = useOffice((s) => s.characters);
  const delivered = useOffice((s) => s.delivered);
  const pending = useOffice((s) => s.pendingApprovals.length);
  const rackActive = useOffice(isRackActive);

  return (
    <group>
      <Room />
      <FlowRoad />
      <GlassOffice />
      {CHARACTERS.map((id) => (
        <Desk
          key={id}
          spot={DESKS[id]}
          plateColor={PEOPLE[id].shirt}
          label={PEOPLE[id].name}
          monitorOn={characters[id].status === "working"}
        />
      ))}
      <YourDesk pending={pending} onOpen={onOpenApprovals} />
      <ServerRack active={rackActive} />
      <DeliveredShelf delivered={delivered} />
      <ChartWall />
      {PLANTS.map((p) => (
        <Plant key={`${p[0]},${p[1]}`} at={p} />
      ))}
    </group>
  );
}
