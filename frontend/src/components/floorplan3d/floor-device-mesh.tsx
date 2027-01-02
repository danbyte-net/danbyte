import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { useFrame, useThree } from "@react-three/fiber"
import type { ThreeEvent } from "@react-three/fiber"
import * as THREE from "three"

import type { FloorTileCheck } from "@/lib/api"
import type { DeviceLeds } from "@/lib/led-state"
import { pluggedNames, portTransceivers } from "@/lib/port-plugs"
import { useDrawnPluggables, usePortsOutlined } from "@/lib/ports-outlined"
import { budgetLevel, plannedParts, wantsFarModel } from "@/lib/model-assembly"
import { useDeviceLeds } from "@/lib/use-device-leds"
import { markersVisible } from "@/lib/model-ports"

import { isCameraMoving, seenDistance } from "./camera-motion"
import {
  DEVICE_EDGE,
  DEVICE_FALLBACK,
  DEVICE_SELECTED,
  sharedBox,
  sharedEdges,
  sharedFaceMaterial,
  useFaceTexture,
} from "./device-mesh"
import {
  MODEL_TRIANGLE_LIMIT,
  PlacedModel,
  sceneTriangleBudget,
  fittedModel,
  readyParts,
  useDeviceModel,
} from "./device-model"
import type { ModelEntry, ReadyPart } from "./device-model"
import type { OnDeviceMenu } from "@/components/model-viewer-menus"

import { ModelPortMarkers } from "./device-model-port-markers"
import { PlugOverlayScope } from "./plug-overlay"
import { BayHits } from "./bay-hits"
import { useModelBudget } from "./rack-model-draw"
import type { ModelBudget } from "./rack-models"
import type { MappedPortPick } from "./device-model-port-markers"
import { CHECK_COLOR } from "./rack-mesh"
import type { Sel } from "./rack-mesh"
import { TextSprite } from "./text-sprite"
import { TileGhostMesh } from "./tile-ghost-mesh"
import { isMounted } from "../floorplan/mounting"
import {
  deviceMountMatrix,
  hungModelTargetM,
  isPlainCamera,
  mountBody,
  mountLabelAt,
  mountSpot,
  mountViewpoint,
} from "./mount-pose"
import type { MountSpot } from "./mount-pose"
import { cameraDome } from "./mount-dome"
import {
  TRANSPARENT_ORDER,
  tileWorldPose,
  deviceViewpoint,
  floorBoxAsRackBox,
  floorDeviceBoxM,
  floorTopM,
  modelTargetM,
  tierFor,
} from "./world"
import type { ScenePayload, SceneFloorDevice, SceneTile, Tier } from "./world"

/**
 * Devices placed straight on the floor plan.
 *
 * A device with rack units stands on the floor as the same box a rack gives
 * it - 19" wide, its units tall, its type's depth - wearing its type's front
 * and rear photos, front on the tile's front edge. A device with an uploaded
 * 3D model (its own, else its type's) draws the model instead, fitted to the
 * hardware's size; the box (or the flat tile for 0U gear) stands in while it
 * loads or when it fails. A device whose width, height and depth are
 * measured (its own, else its type's) stands as a box of exactly that size
 * in its role colour; other 0U gear with no model keeps its flat tile.
 *
 * A device that hangs - on a wall, under the ceiling, under or beside a
 * tray - draws the same body turned and lifted to its mounting
 * (mount-pose.ts); one with no size and no model a small flat one.
 *
 * Far off, every box is ONE instanced draw call with no photos; near, each
 * is its own mesh. Models draw per device (geometry shared), within a
 * triangle budget: a model past it draws as its bounding box, and the room
 * says so.
 *
 * A modular model (docs/dcim/model-packs.md) draws its chassis with each
 * installed module's model posed at its bay, every part counted against the
 * budget: past it the chassis draws alone, then the box. From afar a model
 * with a far copy (`far_url`, and each part's) draws that instead.
 */

/** A tile this layer draws, with everything placement needs. */
interface Placed {
  tile: SceneTile
  dev: SceneFloorDevice
  /** How it hangs (mount-pose.ts); null when it stands on the floor. */
  spot: MountSpot | null
  /** Rack-unit box (m), null for 0U. A hanging device always has one. */
  box: { w: number; h: number; d: number } | null
  floorY: number
  centre: [number, number]
  rotY: number
  /** The tile's footprint in its own (unrotated) frame, m. */
  footprint: { w: number; d: number }
}

/** Whether a tile is a placed device this layer draws (rather than the
 * flat ghost): it has a box (rack units, or a measured size), or a model
 * to load. */
export function isPlacedDevice(t: SceneTile): boolean {
  const d = t.device
  return !!d && (floorDeviceBoxM(d) !== null || !!d.model || isMounted(t))
}

export function placedOf(scene: ScenePayload, tile: SceneTile): Placed | null {
  const dev = tile.device
  if (!dev) return null
  // Its size facing 0°, turned by its whole facing about its centre - the
  // place and turn the 2D canvas draws it at (tile-pose.ts). A 118° tile is
  // stored at its 90° footprint, so its own width is the stored height.
  const pose = tileWorldPose(scene.plan, tile)
  const spot = mountSpot(scene, tile)
  if (spot)
    return {
      tile,
      dev,
      spot,
      footprint: pose.local,
      box: mountBody(tile),
      floorY: spot.at.y,
      centre: [spot.at.x, spot.at.z],
      rotY: pose.rotY,
    }
  return {
    tile,
    dev,
    spot: null,
    footprint: pose.local,
    box: floorDeviceBoxM(dev),
    floorY: floorTopM(scene, tile),
    centre: pose.centre,
    rotY: pose.rotY,
  }
}

const UNIT_BOX = new THREE.BoxGeometry(1, 1, 1)
const NO_PARTS: readonly ReadyPart[] = []
const _m = new THREE.Matrix4()
const _q = new THREE.Quaternion()
const _p = new THREE.Vector3()
const _s = new THREE.Vector3()
const _c = new THREE.Color()
const Y_AXIS = new THREE.Vector3(0, 1, 0)

/** A placed device's upright frame (standing on y = 0, front on -Z) in the
 * room, drawn at `size`. */
function placedMatrix(
  p: Pick<Placed, "spot" | "dev" | "centre" | "floorY" | "rotY">,
  size: { w: number; h: number; d: number }
): THREE.Matrix4 {
  if (p.spot) return deviceMountMatrix(p.spot, p.dev, size)
  return new THREE.Matrix4()
    .makeRotationY(p.rotY)
    .setPosition(p.centre[0], p.floorY, p.centre[1])
}

/** Far-off rack-unit boxes in one draw call, still clickable. */
function FarBoxes({
  items,
  onPick,
}: {
  items: Placed[]
  onPick: (p: Placed) => void
}) {
  const ref = useRef<THREE.InstancedMesh>(null)
  const invalidate = useThree((s) => s.invalidate)
  useLayoutEffect(() => {
    const im = ref.current
    if (!im) return
    items.forEach((p, i) => {
      const b = p.box!
      _p.set(0, b.h / 2, 0)
      _s.set(b.w, b.h, b.d)
      im.setMatrixAt(
        i,
        _m.compose(_p, _q.identity(), _s).premultiply(placedMatrix(p, b))
      )
      im.setColorAt(i, _c.set(p.dev.role_color || DEVICE_FALLBACK))
    })
    im.instanceMatrix.needsUpdate = true
    if (im.instanceColor) im.instanceColor.needsUpdate = true
    im.computeBoundingSphere()
    invalidate()
  }, [items, invalidate])
  if (items.length === 0) return null
  return (
    <instancedMesh
      ref={ref}
      args={[UNIT_BOX, undefined, items.length]}
      castShadow
      receiveShadow
      onClick={(e: ThreeEvent<MouseEvent>) => {
        if (e.instanceId == null) return
        e.stopPropagation()
        onPick(items[e.instanceId])
      }}
      onPointerOver={(e) => {
        e.stopPropagation()
        document.body.style.cursor = "pointer"
      }}
      onPointerOut={() => {
        document.body.style.cursor = ""
      }}
    >
      <meshStandardMaterial color="#ffffff" roughness={0.6} metalness={0.15} />
    </instancedMesh>
  )
}

/** A face photo on one side of the box: front on −Z (turned π, as a rack
 * draws its front), rear on +Z. */
function FacePhoto({
  url,
  w,
  h,
  z,
}: {
  url: string | null
  w: number
  h: number
  z: number
}) {
  const tex = useFaceTexture(url)
  const plane = useMemo(() => new THREE.PlaneGeometry(w, h), [w, h])
  useEffect(() => () => plane.dispose(), [plane])
  if (!tex) return null
  return (
    <mesh
      position={[0, 0, z]}
      rotation={[0, z < 0 ? Math.PI : 0, 0]}
      geometry={plane}
      material={sharedFaceMaterial(tex)}
      raycast={() => null}
    />
  )
}

/** A device-local point and direction in the room: the tile's centre and
 * turn applied, as the device's group places it. */
export function placedToWorld(
  p: Pick<Placed, "centre" | "floorY" | "rotY">,
  at: [number, number, number],
  normal: [number, number, number],
  /** A hanging device's own matrix, in place of the turn on the floor. */
  matrix?: THREE.Matrix4 | null
): { point: THREE.Vector3; normal: THREE.Vector3 } {
  if (matrix)
    return {
      point: new THREE.Vector3(...at).applyMatrix4(matrix),
      normal: new THREE.Vector3(...normal).transformDirection(matrix),
    }
  const point = new THREE.Vector3(...at)
    .applyAxisAngle(Y_AXIS, p.rotY)
    .add(new THREE.Vector3(p.centre[0], p.floorY, p.centre[1]))
  const n = new THREE.Vector3(...normal)
    .normalize()
    .applyAxisAngle(Y_AXIS, p.rotY)
  return { point, normal: n }
}

/** Where the camera goes to look at a mapped port: out along its normal,
 * a little above, the port in the middle of the view. */
export function portViewpoint(
  p: Pick<Placed, "centre" | "floorY" | "rotY">,
  pick: Pick<MappedPortPick, "at" | "normal">,
  matrix?: THREE.Matrix4 | null
): { target: THREE.Vector3; position: THREE.Vector3 } {
  const { point, normal } = placedToWorld(p, pick.at, pick.normal, matrix)
  return {
    target: point,
    position: point
      .clone()
      .addScaledVector(normal, 0.45)
      .add(new THREE.Vector3(0, 0.08, 0)),
  }
}

/** One placed device up close (or selected, or wearing a model). */
function PlacedDevice({
  p,
  entry,
  parts,
  overBudget,
  check,
  selected,
  ghosted,
  showName,
  showPorts,
  full,
  selectedPort,
  leds,
  onSelect,
  onZoom,
  onFlyTo,
  onDeviceMenu,
}: {
  p: Placed
  /** A port or bay on its model right-clicked: the device menus. */
  onDeviceMenu?: OnDeviceMenu
  /** Its status LEDs (null: none lit). */
  leds: DeviceLeds | null
  entry: ModelEntry | null
  /** Its installed modules' models, ready to pose (none past the budget). */
  parts: readonly ReadyPart[]
  overBudget: boolean
  check: FloorTileCheck | null
  selected: boolean
  ghosted: boolean
  showName: boolean
  /** Close enough to draw the ports mapped onto its model. */
  showPorts: boolean
  /** It draws its full model (not the far copy): plugs show. */
  full: boolean
  /** The mapped port selected in the room, if it is on this device. */
  selectedPort: string | null
  onSelect: (sel: Sel) => void
  /** Double-click: frame this device's front at its drawn size. */
  onZoom: (size: { w: number; h: number; d: number }) => void
  onFlyTo: (target: THREE.Vector3, position: THREE.Vector3) => void
}) {
  const [hovered, setHovered] = useState(false)
  // The parts in the ports, as this viewer chose (View menu).
  const pluggables = useDrawnPluggables()
  const portsOutlined = usePortsOutlined()
  const { dev, tile } = p
  const model = dev.model
  const fit = useMemo(
    () =>
      model && entry?.status === "ready" && entry.box
        ? fittedModel(
            entry.box,
            model,
            p.spot
              ? hungModelTargetM(dev, fittedModel(entry.box, model, null).size)
              : modelTargetM(dev, p.footprint)
          )
        : null,
    [model, entry, dev, p.footprint, p.spot]
  )
  // What stands here: the model when it has loaded (or its bounding box
  // when it is over the budget), else the rack-unit box.
  const size: [number, number, number] | null = fit
    ? fit.size
    : p.box
      ? [p.box.w, p.box.h, p.box.d]
      : null
  const [sw, sh, sd] = size ?? [null, 0, 0]
  const matrix = useMemo(
    () => (sw != null ? placedMatrix(p, { w: sw, h: sh, d: sd }) : null),
    [p, sw, sh, sd]
  )
  if (!size || !matrix) return null
  const [w, h, d] = size
  const dome = p.spot && !fit && isPlainCamera(tile) ? cameraDome() : null
  const edgeColor = selected
    ? DEVICE_SELECTED
    : check
      ? (CHECK_COLOR[check] ?? DEVICE_EDGE)
      : DEVICE_EDGE
  const body =
    hovered && !ghosted ? "#71717a" : dev.role_color || DEVICE_FALLBACK
  const name = tile.label || dev.name
  const at = new THREE.Vector3()
  const turn = new THREE.Quaternion()
  matrix.decompose(at, turn, new THREE.Vector3())
  return (
    <group
      position={at}
      quaternion={turn}
      onClick={(e) => {
        e.stopPropagation()
        onSelect({ kind: "device", tileId: tile.id, deviceId: dev.id })
      }}
      onDoubleClick={(e) => {
        e.stopPropagation()
        onZoom({ w, h, d })
      }}
      onPointerOver={(e) => {
        e.stopPropagation()
        setHovered(true)
        document.body.style.cursor = "pointer"
      }}
      onPointerOut={() => {
        setHovered(false)
        document.body.style.cursor = ""
      }}
    >
      {fit && !overBudget ? (
        <PlugOverlayScope>
          <PlacedModel
            entry={entry!}
            fit={fit}
            ghosted={ghosted}
            parts={parts}
            bays={model?.bays?.length ? model.bays : null}
            emptyMode={model?.empty_mode}
            leds={leds}
            showPlugs={full}
            pluggables={pluggables}
            deviceId={dev.id}
            aim={tile}
            overlay={
              // Up close, as its ports: a bay's module menu on right-click.
              showPorts && !ghosted && onDeviceMenu && model?.bays?.length
                ? (root, drawn) => (
                    <BayHits
                      root={root}
                      drawn={drawn}
                      selected={null}
                      onMenu={(bay, at) =>
                        onDeviceMenu(
                          { deviceId: dev.id, deviceName: dev.name },
                          { bay },
                          at
                        )
                      }
                    />
                  )
                : undefined
            }
          />
          {/* The pointer's target: one invisible box, not every triangle. */}
          <mesh position={[0, h / 2, 0]} geometry={sharedBox(w, h, d)}>
            <meshBasicMaterial colorWrite={false} depthWrite={false} />
          </mesh>
          {showPorts && !ghosted && dev.model_ports && (
            <ModelPortMarkers
              outlineAll={portsOutlined}
              deviceId={dev.id}
              size={fit.size}
              plugged={
                full && pluggables !== "hide" ? pluggedNames(leds) : undefined
              }
              transceivers={full ? portTransceivers(leds) : undefined}
              selectedPort={selectedPort}
              onSelect={(pk) =>
                onSelect({
                  kind: "port",
                  tileId: tile.id,
                  deviceId: dev.id,
                  portName: pk.port.marker,
                  portKind:
                    dev.model_ports?.ports.find(
                      (m) => m.name === pk.port.marker
                    )?.kind ?? "interface",
                  portSide: "model",
                })
              }
              onFly={(pk) => {
                const vp = portViewpoint(p, pk, p.spot ? matrix : null)
                onFlyTo(vp.target, vp.position)
              }}
              onMenu={
                onDeviceMenu
                  ? (pk, at) =>
                      onDeviceMenu(
                        { deviceId: dev.id, deviceName: dev.name },
                        { port: pk.port },
                        at
                      )
                  : undefined
              }
            />
          )}
        </PlugOverlayScope>
      ) : (
        <mesh
          position={[0, h / 2, 0]}
          geometry={dome ? dome.solid : sharedBox(w, h, d)}
          castShadow={!ghosted && !overBudget}
          receiveShadow={!ghosted && !overBudget}
          renderOrder={ghosted || overBudget ? TRANSPARENT_ORDER.ghost : 0}
        >
          <meshStandardMaterial
            key={ghosted || overBudget ? "ghost" : "solid"}
            color={body}
            roughness={0.55}
            metalness={0.2}
            transparent={ghosted || overBudget}
            opacity={ghosted ? 0.12 : overBudget ? 0.3 : 1}
            depthWrite={!(ghosted || overBudget)}
          />
        </mesh>
      )}
      {!fit && !ghosted && p.box && (
        <group position={[0, h / 2, 0]}>
          <FacePhoto
            url={dev.front_image ?? null}
            w={w}
            h={h}
            z={-(d / 2 + 0.002)}
          />
          <FacePhoto
            url={dev.rear_image ?? null}
            w={w}
            h={h}
            z={d / 2 + 0.002}
          />
        </group>
      )}
      {!ghosted && (selected || check || !fit || overBudget) && (
        // The outline: the selection blue, else the monitoring state's
        // colour, else the plain edge line of a box. A model has its own
        // edges.
        <lineSegments
          position={[0, h / 2, 0]}
          geometry={dome ? dome.edges : sharedEdges(w, h, d)}
          raycast={() => null}
        >
          <lineBasicMaterial
            color={edgeColor}
            transparent={!selected && !check}
            opacity={selected || check ? 1 : 0.5}
          />
        </lineSegments>
      )}
      {showName && !ghosted && name && (
        <TextSprite
          text={name}
          heightM={0.12}
          position={
            p.spot
              ? mountLabelAt(p.spot, { w, h, d })
                  .applyMatrix4(matrix.clone().invert())
                  .toArray()
              : [0, h + 0.18, 0]
          }
        />
      )}
    </group>
  )
}

/** Loads a placed device's model and reports it to the layer. */
function ModelProbe({
  url,
  onEntry,
}: {
  url: string
  onEntry: (url: string, e: ModelEntry | null) => void
}) {
  const entry = useDeviceModel(url)
  useEffect(() => {
    onEntry(url, entry)
  }, [url, entry, entry?.status, onEntry])
  useEffect(() => () => onEntry(url, null), [url, onEntry])
  return null
}

/**
 * The room's placed devices. `onTooDetailed` hears the names of devices
 * whose model draws as a box because it is over the triangle budget.
 */
export function FloorDevicesLayer({
  scene,
  tiles,
  checks,
  selection,
  focusTileId,
  recedeTileIds,
  showNames,
  onSelect,
  onFlyTo,
  onTooDetailed,
  leds: roomLeds,
  budget: roomBudget,
  onDeviceMenu,
}: {
  /** The room's triangle budget, shared with its racks (rack-model-draw). */
  budget?: ModelBudget
  /** The room's status LEDs by device (one request for the room). Left
   * out, the layer asks for its own devices'. */
  leds?: Readonly<Record<string, DeviceLeds>>
  /** The plan's filter leaves these out: ghosted. */
  recedeTileIds?: ReadonlySet<string> | null
  scene: ScenePayload
  /** The device tiles to draw (hidden and isolated-out ones left out). */
  tiles: SceneTile[]
  checks: (tileId: string) => FloorTileCheck | null
  selection: Sel | null
  /** Focus is on: everything but this tile ghosts. */
  focusTileId: string | null
  showNames: boolean
  onSelect: (sel: Sel) => void
  onFlyTo: (target: THREE.Vector3, position: THREE.Vector3) => void
  onTooDetailed?: (names: string[]) => void
  /** A port or bay on a model right-clicked: the device menus. */
  onDeviceMenu?: OnDeviceMenu
}) {
  const placed = useMemo(
    () =>
      tiles
        .map((t) => placedOf(scene, t))
        .filter((p): p is Placed => p !== null),
    [scene, tiles]
  )

  // Status LEDs of every device wearing a model: one request for the room,
  // polled; a state change swaps materials, the models stay loaded.
  const ownLeds = useDeviceLeds(
    useMemo(
      () => placed.filter((p) => p.dev.model).map((p) => p.dev.id),
      [placed]
    ),
    roomLeds === undefined
  )
  const leds = roomLeds ?? ownLeds

  // Loaded models by URL (one probe per distinct URL).
  const [entries, setEntries] = useState<Map<string, ModelEntry>>(new Map())
  const onEntry = useMemo(
    () => (url: string, e: ModelEntry | null) =>
      setEntries((prev) => {
        const cur = prev.get(url)
        if (e === cur || (e && cur && e.status === cur.status)) return prev
        const next = new Map(prev)
        if (e) next.set(url, e)
        else next.delete(url)
        return next
      }),
    []
  )
  // Devices far enough off to draw their far models (those that have one).
  const farShown = useRef(new Set<string>())
  const [farModels, setFarModels] = useState<ReadonlySet<string>>(new Set())

  // The chassis URL each device wants (its far copy from afar) and the one
  // it draws now: the wanted one once loaded; until then, or when it fails,
  // the other one when that has loaded.
  const { wantedUrl, chassisUrl } = useMemo(() => {
    const wanted = new Map<string, string>()
    const drawn = new Map<string, string>()
    for (const p of placed) {
      const m = p.dev.model
      if (!m) continue
      const want = farModels.has(p.tile.id) && m.far_url ? m.far_url : m.url
      const other = want === m.url ? m.far_url : m.url
      wanted.set(p.tile.id, want)
      const status = entries.get(want)?.status
      drawn.set(
        p.tile.id,
        status !== "ready" && other && entries.get(other)?.status === "ready"
          ? other
          : status === "error" && other
            ? other
            : want
      )
    }
    return { wantedUrl: wanted, chassisUrl: drawn }
  }, [placed, farModels, entries])
  // Each device's installed parts, once its chassis has loaded and named
  // its bays.
  const planned = useMemo(() => {
    const out = new Map<string, ReturnType<typeof plannedParts>>()
    for (const p of placed) {
      const m = p.dev.model
      const e = entries.get(chassisUrl.get(p.tile.id) ?? "")
      if (!m?.bays?.length || e?.status !== "ready") continue
      out.set(
        p.tile.id,
        plannedParts(
          m.bays,
          new Set(e.anchors.bays),
          chassisUrl.get(p.tile.id) === m.far_url
        )
      )
    }
    return out
  }, [placed, entries, chassisUrl])
  const urls = useMemo(() => {
    const all = new Set<string>([...wantedUrl.values(), ...chassisUrl.values()])
    for (const parts of planned.values())
      for (const part of parts) all.add(part.url)
    return [...all]
  }, [wantedUrl, chassisUrl, planned])

  // The triangle budget, spent in tile order. A device with parts draws
  // assembled while all of it fits, else its chassis alone; a model past
  // its own limit, or past what the room has left, draws as its bounding
  // box.
  const { overBudget, partsOf, floorSpent } = useMemo(() => {
    const over = new Set<string>()
    const byTile = new Map<string, ReadyPart[]>()
    let spent = 0
    for (const p of placed) {
      const e = entries.get(chassisUrl.get(p.tile.id) ?? "")
      if (e?.status !== "ready") continue
      const parts = readyParts(planned.get(p.tile.id) ?? [], entries)
      const level = budgetLevel(
        e.triangles,
        parts.map((r) => r.entry.triangles),
        sceneTriangleBudget() - spent,
        MODEL_TRIANGLE_LIMIT
      )
      if (level === "box") {
        over.add(p.tile.id)
        continue
      }
      spent += e.triangles
      if (level === "assembled") {
        byTile.set(p.tile.id, parts)
        spent += parts.reduce((n, r) => n + r.entry.triangles, 0)
      }
    }
    return { overBudget: over, partsOf: byTile, floorSpent: spent }
  }, [placed, entries, chassisUrl, planned])
  // Racked models share what the floor devices leave (rack-model-draw).
  const budget = useModelBudget(roomBudget)
  useEffect(() => {
    budget.setFloor(floorSpent)
  }, [budget, floorSpent])
  useEffect(() => () => budget.setFloor(0), [budget])
  const tooDetailedKey = placed
    .filter((p) => overBudget.has(p.tile.id))
    .map((p) => p.tile.label || p.dev.name)
    .join("\u0000")
  useEffect(() => {
    onTooDetailed?.(tooDetailedKey ? tooDetailedKey.split("\u0000") : [])
  }, [tooDetailedKey, onTooDetailed])

  // Near or far, per device - with the racks' hysteresis, re-tiered only
  // once the camera settles.
  const tiers = useRef(new Map<string, Tier>())
  const [near, setNear] = useState<ReadonlySet<string>>(new Set())
  // Devices close enough to draw their mapped ports - a tighter ring than
  // the detail tier, with its own hysteresis (markersVisible).
  const portsShown = useRef(new Set<string>())
  const [portsNear, setPortsNear] = useState<ReadonlySet<string>>(new Set())
  useFrame(({ camera }) => {
    if (isCameraMoving()) return
    let changed = false
    let portsChanged = false
    let farChanged = false
    const next = new Set<string>()
    for (const p of placed) {
      if (p.dev.model?.far_url) {
        const dist = seenDistance(
          camera,
          Math.hypot(
            camera.position.x - p.centre[0],
            camera.position.y - p.floorY,
            camera.position.z - p.centre[1]
          )
        )
        const was = farShown.current.has(p.tile.id)
        const now = wantsFarModel(dist, was)
        if (now !== was) {
          if (now) farShown.current.add(p.tile.id)
          else farShown.current.delete(p.tile.id)
          farChanged = true
        }
      }
      if (p.dev.model_ports?.ports.length) {
        const dist = seenDistance(
          camera,
          Math.hypot(
            camera.position.x - p.centre[0],
            camera.position.y - p.floorY,
            camera.position.z - p.centre[1]
          )
        )
        const was = portsShown.current.has(p.tile.id)
        const now = markersVisible(dist, was)
        if (now !== was) {
          if (now) portsShown.current.add(p.tile.id)
          else portsShown.current.delete(p.tile.id)
          portsChanged = true
        }
      }
      const half = p.box ? Math.hypot(p.box.w, p.box.h, p.box.d) / 2 : 0.5
      const dist =
        Math.hypot(
          camera.position.x - p.centre[0],
          camera.position.y - p.floorY,
          camera.position.z - p.centre[1]
        ) - half
      const cur = tiers.current.get(p.tile.id) ?? "far"
      const t = tierFor(dist, cur)
      if (t !== cur) {
        tiers.current.set(p.tile.id, t)
        changed = true
      }
      if (t === "detail") next.add(p.tile.id)
    }
    if (changed) setNear(next)
    if (portsChanged) setPortsNear(new Set(portsShown.current))
    if (farChanged) setFarModels(new Set(farShown.current))
  })

  const flyTo = (p: Placed, size: { w: number; h: number; d: number }) => {
    if (p.spot) {
      const to = mountViewpoint(p.spot, size)
      onFlyTo(to.target, to.position)
      return
    }
    const vp = deviceViewpoint(
      scene.plan,
      p.tile,
      floorBoxAsRackBox(size, p.floorY)
    )
    onFlyTo(new THREE.Vector3(...vp.target), new THREE.Vector3(...vp.position))
  }

  const far: Placed[] = []
  const close: Placed[] = []
  const ghosts: Placed[] = []
  for (const p of placed) {
    const e = entries.get(chassisUrl.get(p.tile.id) ?? "")
    const modelReady = e?.status === "ready"
    const isSel = selection?.tileId === p.tile.id
    // A device whose checks are failing keeps its coloured outline at any
    // distance - the instanced far tier draws none.
    const check = checks(p.tile.id)
    const alarmed = check != null && check !== "up"
    if (!p.box && !modelReady) {
      ghosts.push(p) // 0U: the flat tile while its model loads (or fails)
    } else if (
      modelReady ||
      isSel ||
      alarmed ||
      near.has(p.tile.id) ||
      focusTileId
    ) {
      close.push(p)
    } else {
      far.push(p)
    }
  }

  return (
    <>
      {urls.map((u) => (
        <ModelProbe key={u} url={u} onEntry={onEntry} />
      ))}
      <FarBoxes
        items={far}
        onPick={(p) =>
          onSelect({ kind: "device", tileId: p.tile.id, deviceId: p.dev.id })
        }
      />
      {ghosts.map((p) => (
        <TileGhostMesh
          key={`ghost-${p.tile.id}`}
          plan={scene.plan}
          tile={p.tile}
          showName={showNames}
        />
      ))}
      {close.map((p) => {
        const e = entries.get(chassisUrl.get(p.tile.id) ?? "") ?? null
        return (
          <PlacedDevice
            key={p.tile.id}
            p={p}
            leds={leds[p.dev.id] ?? null}
            entry={e}
            parts={partsOf.get(p.tile.id) ?? NO_PARTS}
            overBudget={overBudget.has(p.tile.id)}
            check={checks(p.tile.id)}
            selected={selection?.tileId === p.tile.id}
            ghosted={
              (!!focusTileId && focusTileId !== p.tile.id) ||
              !!recedeTileIds?.has(p.tile.id)
            }
            showName={showNames}
            showPorts={portsNear.has(p.tile.id)}
            full={
              !!p.dev.model && chassisUrl.get(p.tile.id) === p.dev.model.url
            }
            selectedPort={
              selection?.kind === "port" &&
              selection.portSide === "model" &&
              selection.deviceId === p.dev.id
                ? (selection.portName ?? null)
                : null
            }
            onSelect={onSelect}
            onZoom={(size) => flyTo(p, size)}
            onFlyTo={onFlyTo}
            onDeviceMenu={onDeviceMenu}
          />
        )
      })}
    </>
  )
}
