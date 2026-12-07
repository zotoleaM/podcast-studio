import { Environment, Lightformer, OrbitControls, SoftShadows } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Bloom, EffectComposer, N8AO, SMAA } from "@react-three/postprocessing";
import { useEffect, useLayoutEffect, useRef } from "react";
import * as THREE from "three";
import { CHARACTERS, DESKS, FLOOR, PEOPLE, PLANTS, WALL_HEIGHT, type CharacterId } from "../layout";
import { isRackActive, useOffice } from "../store/agents";
import { URL_FLAGS, useSettings } from "../store/settings";
import { QUALITY, theme, type QualityPreset } from "../theme";
import { Bookcase, CoffeeCorner, EntranceCorner, FloorLamp, Pouf, Rug, WallDecor, Whiteboard } from "./Decor";
import { Character } from "./Character";
import { CharacterLabel } from "./CharacterLabel";
import { Desk } from "./Desk";
import { Plant } from "./Plants";
import { ChartWall, DeliveredShelf, FlowRoad, GlassOffice, ServerRack } from "./Props";
import { Room } from "./Room";
import { YourDesk } from "./YourDesk";

// Isometric-ish view: ~45° around Y, ~35° above the floor (docs/OFFICE_3D.md).
const AZIMUTH = Math.PI / 4;
const ELEVATION = (35 * Math.PI) / 180;
const DIST = 60;
const OFFSET = new THREE.Vector3(
  DIST * Math.cos(ELEVATION) * Math.sin(AZIMUTH),
  DIST * Math.sin(ELEVATION),
  DIST * Math.cos(ELEVATION) * Math.cos(AZIMUTH),
);
const POLAR = Math.PI / 2 - ELEVATION;
/** Zoom on a desk with ?focus=<character>, for a 1600 px wide viewport. */
const FOCUS_ZOOM = 170;

/** Desks that get a small plant. */
const DESK_PLANTS: readonly CharacterId[] = ["ioana", "elena", "dana", "ana"];

export function Office({ onOpenApprovals }: { onOpenApprovals?: () => void }) {
  const quality = useSettings((s) => s.quality);
  const q = QUALITY[quality];
  return (
    <Canvas
      // re-create the renderer when quality changes (shadow maps, dpr)
      key={quality}
      shadows={q.shadows ? "soft" : false}
      orthographic
      flat
      dpr={q.dpr}
      gl={{ antialias: !q.post, preserveDrawingBuffer: URL_FLAGS.shot }}
      camera={{ position: OFFSET.toArray(), zoom: 40, near: 0.1, far: 300 }}
      className="office-canvas"
    >
      <color attach="background" args={[theme.page]} />
      <Lights q={q} />
      {q.softShadows && <SoftShadows size={18} samples={12} focus={0.6} />}
      {q.environment && (
        <Environment resolution={64} frames={1}>
          {/* a warm, soft studio: no image files, everything stays offline */}
          <Lightformer intensity={1.4} color={theme.sun} position={[-8, 6, -4]} scale={[10, 6, 1]} form="rect" target={[0, 0, 0]} />
          <Lightformer intensity={0.8} color={theme.cream} position={[6, 8, 8]} scale={[12, 8, 1]} form="rect" target={[0, 0, 0]} />
          <Lightformer intensity={0.5} color={theme.lavenderLight} position={[0, 12, 0]} rotation={[Math.PI / 2, 0, 0]} scale={[20, 20, 1]} />
        </Environment>
      )}
      <CameraRig />
      <OfficeContents onOpenApprovals={onOpenApprovals} />
      {q.post && (
        <EffectComposer multisampling={0} enableNormalPass={false}>
          <N8AO aoRadius={1.6} distanceFalloff={1.0} intensity={4.2} quality="medium" color={theme.wallShadow} halfRes={false} renderMode={URL_FLAGS.aoDebug ? 1 : 0} />
          <Bloom luminanceThreshold={0.92} luminanceSmoothing={0.1} intensity={0.35} mipmapBlur />
          <SMAA />
        </EffectComposer>
      )}
      <ReadySignal />
    </Canvas>
  );
}

function Lights({ q }: { q: QualityPreset }) {
  const env = q.environment ? 0.55 : 1;
  return (
    <>
      <hemisphereLight args={[theme.white, theme.floor, 0.95 * env]} />
      <ambientLight intensity={0.15 * env} color={theme.cream} />
      {/* warm daylight from the front-left and above: lights the back wall more than the left one */}
      <directionalLight
        position={[-6, 20, 14]}
        intensity={2.1}
        color="#fff1dc"
        castShadow={q.shadows}
        shadow-mapSize={[2048, 2048]}
        shadow-camera-left={-14}
        shadow-camera-right={14}
        shadow-camera-top={12}
        shadow-camera-bottom={-12}
        shadow-camera-near={1}
        shadow-camera-far={70}
        shadow-bias={-0.0004}
        shadow-normalBias={0.02}
      />
      {/* a soft fill from the right, no shadows: keeps the left wall cream instead of grey */}
      <directionalLight position={[18, 9, 3]} intensity={0.9} color={theme.cream} />
    </>
  );
}

/** The diorama's bounds: floor slab bottom to wall top, walls included. */
const BOUNDS = new THREE.Box3(
  new THREE.Vector3(-FLOOR.w / 2 - 0.4, -0.36, -FLOOR.d / 2 - 0.4),
  new THREE.Vector3(FLOOR.w / 2, WALL_HEIGHT, FLOOR.d / 2),
);

/** Centre and zoom so the whole diorama fits the viewport with a margin, like a model on a table. */
function fitHome(camera: THREE.Camera, width: number, height: number, margin = 0.88) {
  const target = BOUNDS.getCenter(new THREE.Vector3());
  camera.position.copy(target).add(OFFSET);
  camera.lookAt(target);
  camera.updateMatrixWorld();
  const inv = camera.matrixWorldInverse;
  const min = new THREE.Vector2(Infinity, Infinity);
  const max = new THREE.Vector2(-Infinity, -Infinity);
  for (let i = 0; i < 8; i++) {
    const p = new THREE.Vector3(
      i & 1 ? BOUNDS.max.x : BOUNDS.min.x,
      i & 2 ? BOUNDS.max.y : BOUNDS.min.y,
      i & 4 ? BOUNDS.max.z : BOUNDS.min.z,
    ).applyMatrix4(inv);
    min.min(new THREE.Vector2(p.x, p.y));
    max.max(new THREE.Vector2(p.x, p.y));
  }
  // shift the target so the projected box is centred on screen
  const c = new THREE.Vector3((min.x + max.x) / 2, (min.y + max.y) / 2, 0);
  const right = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 0);
  const up = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 1);
  target.addScaledVector(right, c.x).addScaledVector(up, c.y);
  const zoom = Math.min(width / (max.x - min.x), height / (max.y - min.y)) * margin;
  return { target, zoom };
}

/** Frames the whole diorama (fitted to the viewport), or one desk with ?focus=<character>. */
function CameraRig() {
  const camera = useThree((s) => s.camera);
  const size = useThree((s) => s.size);
  const controls = useRef<React.ComponentRef<typeof OrbitControls>>(null);
  const focus = URL_FLAGS.focus as CharacterId | null;
  const focused = focus !== null && focus in DESKS;
  useLayoutEffect(() => {
    let target: THREE.Vector3;
    let zoom: number;
    if (focused) {
      target = new THREE.Vector3(DESKS[focus].pos[0], 0.9, DESKS[focus].pos[1]);
      zoom = FOCUS_ZOOM * (size.width / 1600);
    } else {
      ({ target, zoom } = fitHome(camera, size.width, size.height));
    }
    camera.position.copy(target).add(OFFSET);
    camera.lookAt(target);
    camera.zoom = zoom;
    camera.updateProjectionMatrix();
    controls.current?.target.copy(target);
    controls.current?.update();
    // re-fit only when the viewport changes; the focus comes from the URL and never changes
  }, [camera, size.width, size.height]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <OrbitControls
      ref={controls}
      enablePan
      screenSpacePanning
      minZoom={14}
      maxZoom={260}
      minPolarAngle={POLAR - 0.2}
      maxPolarAngle={POLAR + 0.15}
      minAzimuthAngle={AZIMUTH - 0.45}
      maxAzimuthAngle={AZIMUTH + 0.45}
      enableDamping={!URL_FLAGS.shot}
    />
  );
}

/**
 * Tells `npm run shot` the scene has rendered for a few frames (textures, shadows, AO ready).
 * In shot mode it then stops the render loop, so the (software-rendered) page is idle while the
 * screenshot is taken; the drawing buffer is preserved, so the last frame stays on the canvas.
 */
function ReadySignal() {
  const frames = useRef(0);
  const setFrameloop = useThree((s) => s.setFrameloop);
  useEffect(() => {
    (window as unknown as { __officeReady?: boolean }).__officeReady = false;
  }, []);
  useFrame(() => {
    frames.current++;
    if (frames.current === 40) {
      if (URL_FLAGS.shot) setFrameloop("never");
      (window as unknown as { __officeReady?: boolean }).__officeReady = true;
    }
  });
  return null;
}

/**
 * Character prototype on one desk (Ioana), in two variants to choose from:
 * - "back": the desk as everywhere else; she sits with her back to the camera, the screen faces us.
 * - "profile": the desk turned 135°, so she is seen from the side; the monitor is turned ~30°
 *   towards the camera and her head follows it, so both her face (three-quarter) and the screen show.
 */
const PROTOTYPE: CharacterId = "ioana";
const PROFILE = { rot: (3 * Math.PI) / 4, monitorYaw: 0.55, headYaw: -0.5 } as const;

function PrototypeDesk() {
  const base = DESKS[PROTOTYPE];
  const profile = URL_FLAGS.view === "profile";
  const spot = profile ? { ...base, rot: PROFILE.rot } : base;
  const working = useOffice((s) => s.characters[PROTOTYPE].status === "working");
  return (
    <Desk spot={spot} owner={PROTOTYPE} plant monitorYaw={profile ? PROFILE.monitorYaw : 0}>
      <group position={[0, 0, -0.88]}>
        <Character id={PROTOTYPE} pose="sit" headYaw={profile ? PROFILE.headYaw : 0} typing={working} animate={!URL_FLAGS.shot} />
        <CharacterLabel id={PROTOTYPE} height={1.75} />
      </group>
    </Desk>
  );
}

function OfficeContents({ onOpenApprovals }: { onOpenApprovals?: () => void }) {
  const delivered = useOffice((s) => s.delivered);
  const pending = useOffice((s) => s.pendingApprovals.length);
  const rackActive = useOffice(isRackActive);

  return (
    <group>
      <Room />
      <WallDecor />
      <FlowRoad />
      <GlassOffice />
      <CoffeeCorner />
      <Whiteboard />
      <Rug at={[-8.0, 5.3]} size={[2.6, 2.2]} pattern="round" />
      {CHARACTERS.filter((id) => id !== PROTOTYPE).map((id) => (
        <Desk key={id} spot={DESKS[id]} owner={id} label={PEOPLE[id].name} plant={DESK_PLANTS.includes(id)} />
      ))}
      <PrototypeDesk />
      <YourDesk pending={pending} onOpen={onOpenApprovals} />
      <ServerRack active={rackActive} />
      <DeliveredShelf delivered={delivered} />
      <ChartWall />
      <Bookcase />
      <EntranceCorner />
      <Pouf at={[-3.9, -4.9]} color={theme.sage} />
      <Pouf at={[-7.3, -5.1]} color={theme.accent.mustard} />
      <Pouf at={[3.6, 1.0]} color={theme.lavenderLight} />
      <FloorLamp at={[-3.6, -6.95]} />
      <FloorLamp at={[-9.4, 3.0]} />
      {PLANTS.map((p) => (
        <Plant key={`${p.at[0]},${p.at[1]}`} at={p.at} kind={p.kind} scale={p.scale} />
      ))}
    </group>
  );
}
