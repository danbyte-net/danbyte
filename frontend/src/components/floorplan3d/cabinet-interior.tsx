import { useEffect, useMemo, useState } from "react"
import { useThree } from "@react-three/fiber"
import type { ThreeEvent } from "@react-three/fiber"
import { useQueries, useQuery } from "@tanstack/react-query"
import * as THREE from "three"

import { api } from "@/lib/api"
import type {
  Cabinet,
  Device,
  DeviceType,
  DinRail,
  ImagePortMarker,
  PortLabelSource,
} from "@/lib/api"
import { useCableWaysMode } from "@/lib/cable-ways-pref"
import { RackCablesOffContext, useCablesOff } from "@/lib/cables-off"
import { useLidsShown } from "@/lib/lids-pref"
import { effectivePortLabelSource } from "@/lib/port-label"
import type { DeviceLeds } from "@/lib/led-state"
import { useDrawnPluggables, usePortsOutlined } from "@/lib/ports-outlined"
import { pluggedNames, portTransceivers } from "@/lib/port-plugs"
import { useDeviceLeds } from "@/lib/use-device-leds"
import type { PlateBox } from "@/lib/photo-calibration"
import { frontPhoto, useCabinetDevices } from "@/components/cabinet-devices"
import type { LegendReporter } from "@/components/speed-scale"

import { BayHits } from "./bay-hits"
import {
  dinModelPose,
  dinModelTargetM,
  offsetOnBodyM,
  photoFace,
  placeDevices,
  plateBoxM,
  plateFrameM,
  railBoxM,
} from "./cabinet-geometry"
import type { CabinetBoxM, PlacedDevice, PlateFrameM } from "./cabinet-geometry"
import { CabinetCables } from "./cabinet-cables-3d"
import { CabinetDucts } from "./cabinet-ducts-3d"
import type { CabinetEntry } from "./cabinet-lay"
import { NO_MARKERS, frontMarkers } from "./cabinet-markers"
import type { TypeFacts } from "./cabinet-markers"
import {
  DEVICE_EDGE,
  DEVICE_FALLBACK,
  DEVICE_SELECTED,
  PortQuads,
  sharedBox,
  sharedEdges,
  sharedFaceMaterial,
  useFacePortState,
  useFaceTexture,
} from "./device-mesh"
import { ModelPortMarkers } from "./device-model-port-markers"
import type { MappedPortPick } from "./device-model-port-markers"
import { PlugOverlayScope } from "./plug-overlay"
import {
  InstancedModelOverlays,
  RackModelInstances,
  useDrawnModelDevices,
  useModelBudget,
  useSlotModels,
} from "./rack-model-draw"
import type { ModelSlot, RackModelDraw } from "./rack-model-draw"
import { rackToWorld } from "./rack-models"
import type { ModelBudget } from "./rack-models"
import { StationOutlines3D } from "./station-outlines-3d"
import { mm } from "./world"
import type { SceneModel } from "./world"
import type { PointerMenuAt } from "@/components/pointer-menu"
import type { OnDeviceMenu } from "@/components/model-viewer-menus"

/** Galvanised steel: the mounting plate, and the brighter zinc of the
 * rails. */
const PLATE_COLOR = "#a9aeb2"
const RAIL_COLOR = "#d4d7da"
/** A device under the pointer, as a racked device is drawn. */
const DEVICE_HOVER = "#71717a"

const NO_ASPECTS: ReadonlyMap<string, number> = new Map()
const NO_DEVICES: Device[] = []
const NO_MODELS: Readonly<Record<string, SceneModel>> = {}
const AT_ORIGIN: readonly [number, number] = [0, 0]

/** What `/api/cabinets/<id>/models/` answers: the 3D model the room draws
 * for each device on the rails the reader may view (api.model_3d
 * `effective`), by device id - none for a device without one. */
export interface CabinetModels {
  devices: Record<string, SceneModel>
}

/** The devices of `placed` that draw their 3D model, as the shared model
 * hook takes them (rack-model-draw `useSlotModels`): fitted to the body on
 * the plate (`dinModelTargetM`) and stood where the photo box stands
 * (`dinModelPose`). Their size on screen is measured across the plate -
 * as a rack measures every device across its frame - so a cabinet's small
 * gear comes to its model at the distance the plate reads, not when each
 * module fills the screen. `centre` and `rotY` place the cabinet in the
 * room. */
export function cabinetModelSlots(
  placed: readonly PlacedDevice[],
  models: Readonly<Record<string, SceneModel | null | undefined>>,
  depthOf: (typeId: string) => number | null | undefined,
  plateWidthM: number,
  centre: readonly [number, number],
  rotY: number
): ModelSlot[] {
  const out: ModelSlot[] = []
  for (const p of placed) {
    const model = models[p.device.id]
    if (!model) continue
    const typeId = p.device.device_type?.id
    const [x, y, z] = rackToWorld(centre, rotY, p.box.center)
    out.push({
      id: p.device.id,
      model,
      sphere: new THREE.Sphere(
        new THREE.Vector3(x, y, z),
        Math.hypot(...p.box.size) / 2
      ),
      face: plateWidthM,
      target: dinModelTargetM(p.body, typeId ? depthOf(typeId) : null),
      pose: (size) => dinModelPose(p.box, size),
    })
  }
  return out
}

/** The markers of `markers` that land on the device's face: the photo is
 * clipped to the body, as the 2D plate clips it, and a marker whose middle
 * falls outside it goes with the photo. */
export function markersOnBody(
  markers: ImagePortMarker[],
  photo: PlateBox,
  body: PlateBox
): ImagePortMarker[] {
  const on = markers.filter((m) => {
    const x = photo.x + m.x * photo.width
    const y = photo.y + m.y * photo.height
    return (
      x >= body.x &&
      x <= body.x + body.width &&
      y >= body.y &&
      y <= body.y + body.height
    )
  })
  return on.length === markers.length ? markers : on
}

/**
 * A DIN-rail cabinet's insides, in its own frame (see `cabinet-geometry`):
 * the galvanised mounting plate, each rail as a bar of its profile, the
 * wiring ducts, the cables (cabinet-cables-3d), and each device on its rail as a box of its type's true size - its front
 * photo on its face at true scale where the photo is calibrated, stretched
 * over the face where it is not, the plain role colour where there is none.
 * The ports marked on a photo are drawn on it as the room draws a racked
 * device's (`PortQuads`), each at its marker, coloured by its state. Hover
 * and click report the device or the port; the scene shows its card.
 *
 * A device whose type (or itself) has a 3D model draws the model instead,
 * through the racks' own code (rack-model-draw): the room's triangle
 * budget grants it full or far by its size on screen, identical devices
 * draw instanced, its status LEDs light, and up close the ports mapped
 * onto it are picked as a racked model's are. Past the budget, while it
 * loads, or with no model, it is the photo box.
 *
 * Mounted only while the door is open, so a room fetches a cabinet's
 * contents when its door first opens and never for a shut one. The cabinet
 * and its devices come from the cabinet page's own queries (same keys), so
 * on that page they are already there; a device type's depth and marked
 * ports - not on the device rows - from its type, one request per type; the
 * markers resolved to ports in one bulk request for every device with a
 * photo, the room's own; SNMP state for the faces that draw interfaces;
 * the devices' models in one request for the cabinet.
 */
export function CabinetInterior({
  cabinetId,
  box,
  owner,
  only,
  entries,
  xray = false,
  ...rest
}: {
  cabinetId: string
  box: CabinetBoxM
  /** Where the room's cables come in, by cable. */
  entries?: ReadonlyMap<string, CabinetEntry>
  xray?: boolean
  /** Draw only these devices - a PLC station's modules (#570). */
  only?: ReadonlySet<string>
  /** Its share of the room's model budget: its tile id (default: the
   * cabinet's id). */
  owner?: string
} & RailDevicesProps) {
  const cabinet = useQuery({
    queryKey: ["cabinet", cabinetId],
    queryFn: () => api<Cabinet>(`/api/cabinets/${cabinetId}/`),
  })
  const devices = useCabinetDevices(cabinetId)
  const all = devices.data?.results
  const rows = useMemo(
    () => (only && all ? all.filter((d) => only.has(d.id)) : all) ?? NO_DEVICES,
    [all, only]
  )
  const { factsOf } = useTypeFacts(rows)

  const c = cabinet.data
  const frame = useMemo(
    () =>
      c
        ? plateFrameM(box, {
            width_mm: c.inner_width_mm,
            height_mm: c.inner_height_mm,
          })
        : null,
    [c, box]
  )

  // Their 3D models: one request for the cabinet, shared by the room's
  // budget, LOD and instancing with the racks (rack-model-draw).
  const models = useQuery({
    queryKey: ["cabinet-models", cabinetId],
    queryFn: () => api<CabinetModels>(`/api/cabinets/${cabinetId}/models/`),
    staleTime: 60_000,
    retry: false,
  })

  const ways = useCableWaysMode()
  const off = useCablesOff()
  const lids = useLidsShown(off ? "hide" : ways)

  if (!frame || !c) return null
  const plate = plateBoxM(frame)
  return (
    <RackCablesOffContext.Provider value={ways === "hide"}>
      <mesh position={plate.center} castShadow receiveShadow>
        <boxGeometry args={plate.size} />
        <meshStandardMaterial
          color={PLATE_COLOR}
          roughness={0.5}
          metalness={0.45}
        />
      </mesh>
      <RailDevices
        {...rest}
        owner={owner ?? cabinetId}
        frame={frame}
        rails={c.rails}
        devices={rows}
        factsOf={factsOf}
        models={models.data?.devices ?? NO_MODELS}
        stationOutlines
      />
      <CabinetDucts frame={frame} ducts={c.ducts} lids={lids} />
      {!only && (
        <CabinetCables
          cabinet={c}
          box={box}
          frame={frame}
          devices={rows}
          factsOf={factsOf}
          models={models.data?.devices ?? NO_MODELS}
          centre={rest.centre ?? AT_ORIGIN}
          rotY={rest.rotY ?? 0}
          entries={entries}
          xray={xray}
        />
      )}
    </RackCablesOffContext.Provider>
  )
}

/** What the types of `devices` say beyond the device rows, one request per
 * type; `loading` until each has answered, or failed. */
export function useTypeFacts(devices: readonly Device[]): {
  factsOf: (typeId: string | undefined) => TypeFacts | null
  loading: boolean
} {
  const typeIds = useMemo(
    () =>
      [
        ...new Set(
          devices.flatMap((d) => (d.device_type?.id ? [d.device_type.id] : []))
        ),
      ].sort(),
    [devices]
  )
  const { facts, loading } = useQueries({
    queries: typeIds.map((id) => ({
      queryKey: ["device-type", id],
      queryFn: () => api<DeviceType>(`/api/device-types/${id}/`),
      staleTime: 5 * 60_000,
      // No depth is no reason to wait: the fallback depth stands in.
      retry: false,
    })),
    combine: typeFactsOf,
  })
  const factsOf = useMemo(() => {
    const byType = new Map(typeIds.map((id, i) => [id, facts[i] ?? null]))
    return (id: string | undefined) => (id ? byType.get(id) : null) ?? null
  }, [typeIds, facts])
  return { factsOf, loading }
}

/** How the devices on the rails are drawn and what they report. */
export interface RailDevicesProps {
  /** Where the cabinet stands in the room and its turn about Y - its
   * devices' size on screen is measured from them. */
  centre?: readonly [number, number]
  rotY?: number
  /** The room's status LEDs, by device; else the interior asks for its
   * own drawn models'. */
  leds?: Readonly<Record<string, DeviceLeds>>
  /** The room's model budget (else context, else the cabinet's own). */
  budget?: ModelBudget | null
  selectedDeviceId?: string | null
  /** The port picked on a device's photo: the device and the marker. */
  selectedPort?: { deviceId: string; marker: string } | null
  /** Draw ports held for a cable amber. */
  markReserved?: boolean
  /** The deployment's port-label choice and colour. */
  portLabelSource?: PortLabelSource
  portLabelColor?: string
  onSelectDevice?: (deviceId: string) => void
  /** Pointer over (true) or off (false) a device. */
  onHoverDevice?: (deviceId: string, on: boolean) => void
  onSelectPort?: (deviceId: string, marker: ImagePortMarker) => void
  /** A port mapped onto a device's 3D model was clicked. */
  onSelectModelPort?: (deviceId: string, pick: MappedPortPick) => void
  /** Pointer over (true) or off (false) a port. */
  onHoverPort?: (deviceId: string, marker: ImagePortMarker, on: boolean) => void
  /** A hardware marker right-clicked, at the pointer. */
  onPortMenu?: (
    deviceId: string,
    marker: ImagePortMarker,
    at: PointerMenuAt
  ) => void
  /** The colours the ports put on screen, by device. */
  onLegend?: LegendReporter
  /** A port or module bay on a photo or a model right-clicked: the device
   * menus. */
  onDeviceMenu?: OnDeviceMenu
}

/**
 * Rails and the devices on them, placed in `frame` - a cabinet's insides
 * less its plate, or a PLC station by itself (station-scene). The rows,
 * their types' facts and their models come from the caller.
 */
export function RailDevices({
  owner,
  frame,
  rails,
  devices,
  factsOf,
  models,
  stationOutlines = false,
  centre = AT_ORIGIN,
  rotY = 0,
  leds: roomLeds,
  budget: roomBudget,
  selectedDeviceId = null,
  selectedPort = null,
  markReserved = false,
  portLabelSource = "",
  portLabelColor = "#ffffff",
  onSelectDevice,
  onHoverDevice,
  onSelectPort,
  onSelectModelPort,
  onHoverPort,
  onPortMenu,
  onDeviceMenu,
  onLegend,
}: {
  /** Its share of the model budget. */
  owner: string
  frame: PlateFrameM
  rails: DinRail[]
  devices: Device[]
  /** `useTypeFacts` of the devices. */
  factsOf: (typeId: string | undefined) => TypeFacts | null
  /** The 3D model of each device that has one, by device id. */
  models: Readonly<Record<string, SceneModel>>
  /** Outline each PLC station's modules, with its name. */
  stationOutlines?: boolean
} & RailDevicesProps) {
  const depthOf = useMemo(
    () => (id: string) => factsOf(id)?.depth ?? null,
    [factsOf]
  )
  const placed = useMemo(
    () => placeDevices(frame, rails, devices, depthOf),
    [frame, rails, devices, depthOf]
  )
  const centreX = centre[0]
  const centreZ = centre[1]
  const slots = useMemo(
    () =>
      cabinetModelSlots(
        placed,
        models,
        depthOf,
        frame.width,
        [centreX, centreZ],
        rotY
      ),
    [placed, models, depthOf, frame, centreX, centreZ, rotY]
  )
  const budget = useModelBudget(roomBudget)
  const draws = useSlotModels({ owner, slots, budget })
  // Their LEDs: the room's, else the cabinet's own request.
  const drawn = useDrawnModelDevices(budget)
  const ownLeds = useDeviceLeds(
    roomLeds === undefined ? drawn : [],
    roomLeds === undefined
  )
  const leds = roomLeds ?? ownLeds

  // A device or rail that goes away is a removal, which draws nothing on
  // its own (see the stage) - kick a frame whenever what is drawn changes.
  const invalidate = useThree((s) => s.invalidate)
  useEffect(() => {
    invalidate()
  }, [frame, placed, invalidate])

  return (
    <group>
      {rails.map((r) => {
        const bar = railBoxM(frame, r)
        return (
          <mesh key={r.id} position={bar.center} castShadow receiveShadow>
            <boxGeometry args={bar.size} />
            <meshStandardMaterial
              color={RAIL_COLOR}
              roughness={0.35}
              metalness={0.6}
            />
          </mesh>
        )
      })}
      {placed.map((p) => (
        <InteriorDevice
          key={p.device.id}
          placed={p}
          markers={frontMarkers(
            p.device,
            factsOf(p.device.device_type?.id)?.ports
          )}
          selected={p.device.id === selectedDeviceId}
          selectedPort={
            selectedPort?.deviceId === p.device.id ? selectedPort.marker : null
          }
          model={draws.get(p.device.id) ?? null}
          leds={leds[p.device.id] ?? null}
          markReserved={markReserved}
          portLabelSource={portLabelSource}
          portLabelColor={portLabelColor}
          onSelect={onSelectDevice}
          onHover={onHoverDevice}
          onSelectPort={onSelectPort}
          onSelectModelPort={onSelectModelPort}
          onHoverPort={onHoverPort}
          onPortMenu={onPortMenu}
          onDeviceMenu={onDeviceMenu}
          onLegend={onLegend}
        />
      ))}
      <RackModelInstances draws={draws} leds={leds} />
      {stationOutlines && <StationOutlines3D placed={placed} />}
    </group>
  )
}

/** One device on its rail: a box of its type's size in its role's colour,
 * its front photo on the face and the ports marked on the photo over it -
 * or, granted, its 3D model in the same place (`model`). */
function InteriorDevice({
  placed,
  markers,
  model,
  leds,
  selected,
  selectedPort,
  markReserved,
  portLabelSource,
  portLabelColor,
  onSelect,
  onHover,
  onSelectPort,
  onSelectModelPort,
  onHoverPort,
  onPortMenu,
  onDeviceMenu,
  onLegend,
}: {
  placed: PlacedDevice
  /** The front markers of its photo (`frontMarkers`). */
  markers: ImagePortMarker[]
  /** Its 3D model as the budget granted it (rack-model-draw): "full" is
   * drawn with its plugs and mapped ports, "far" only instanced; null is
   * the photo box. */
  model: RackModelDraw | null
  /** Its status LEDs (null: none lit). */
  leds: DeviceLeds | null
  selected: boolean
  selectedPort: string | null
  markReserved: boolean
  portLabelSource: PortLabelSource
  portLabelColor: string
  onSelect?: (deviceId: string) => void
  onHover?: (deviceId: string, on: boolean) => void
  onSelectPort?: (deviceId: string, marker: ImagePortMarker) => void
  onSelectModelPort?: (deviceId: string, pick: MappedPortPick) => void
  onHoverPort?: (deviceId: string, marker: ImagePortMarker, on: boolean) => void
  onPortMenu?: (
    deviceId: string,
    marker: ImagePortMarker,
    at: PointerMenuAt
  ) => void
  onLegend?: LegendReporter
  onDeviceMenu?: OnDeviceMenu
}) {
  const { device: d, rail, body, box } = placed
  const [hovered, setHovered] = useState(false)
  const href = d.device_type?.front_image ?? null
  const texture = useFaceTexture(href)
  // A calibrated photo's true height needs its aspect, which the loaded
  // texture knows - the 2D plate waits for the image the same way.
  const aspect = textureAspect(texture)
  const photo = useMemo(
    () =>
      href
        ? frontPhoto(
            d,
            rail,
            body,
            aspect ? new Map([[href, aspect]]) : NO_ASPECTS
          )
        : null,
    [d, rail, body, href, aspect]
  )
  const face = useMemo(
    () => (texture && photo?.box ? photoFace(body, photo.box) : null),
    [texture, photo, body]
  )
  const facePlane = useFacePlane(face)
  const [fx, fy] = face ? offsetOnBodyM(body, face.rect) : [0, 0]

  // The ports on the photo: drawn with it, at its scale, as far as it shows.
  // None while the model stands in for the box.
  const shown = useMemo(
    () =>
      face && photo?.box && !model
        ? markersOnBody(markers, photo.box, body)
        : NO_MARKERS,
    [face, photo, markers, body, model]
  )
  // Every device with a photo resolves its markers in the bulk request the
  // interior's first render sends - before its type says which ports it
  // marks, so they all ride one request. SNMP only for a face that draws
  // interfaces: a request per device.
  const { resolved, observed } = useFacePortState({
    deviceId: d.id,
    markers: shown,
    side: "front",
    enabled: !!href,
    observe: shown.some((m) => (m.kind || "interface") === "interface"),
    onLegend,
  })
  const labelSource = effectivePortLabelSource(portLabelSource, d.port_labels)
  const [px, py] = photo?.box ? offsetOnBodyM(body, photo.box) : [0, 0]

  const id = d.id
  // A device unmounted under the pointer never gets its pointer-out.
  useEffect(() => () => onHover?.(id, false), [onHover, id])
  // The parts in the ports, as this viewer chose (View menu).
  const pluggables = useDrawnPluggables()
  const portsOutlined = usePortsOutlined()
  const menuDev = { deviceId: id, deviceName: d.name }
  const handlers = {
    onClick: (e: ThreeEvent<MouseEvent>) => {
      e.stopPropagation()
      onSelect?.(id)
    },
    onPointerOver: (e: ThreeEvent<PointerEvent>) => {
      e.stopPropagation()
      setHovered(true)
      onHover?.(id, true)
      document.body.style.cursor = "pointer"
    },
    onPointerOut: () => {
      setHovered(false)
      onHover?.(id, false)
      document.body.style.cursor = ""
    },
  }

  if (model) {
    // The model where the box stood, drawn by the interior's instanced
    // groups; here only what is this device's own, as a racked device's
    // (device-mesh): its plugs and bay boxes on a full model, the ports
    // mapped onto it, and the pointer's target - one invisible box the
    // model's size - with the outline for hover and selection.
    const [mw, mh, md] = model.fit.size
    return (
      <group
        position={model.pose.position}
        rotation={[0, model.pose.rotY, 0]}
        {...handlers}
      >
        <PlugOverlayScope>
          {model.level === "full" && (
            <InstancedModelOverlays
              draw={model}
              leds={leds}
              pluggables={pluggables}
              deviceId={id}
              overlay={
                onDeviceMenu && model.bays?.length
                  ? (root, drawn) => (
                      <BayHits
                        root={root}
                        drawn={drawn}
                        selected={null}
                        onMenu={(bay, at) => onDeviceMenu(menuDev, { bay }, at)}
                      />
                    )
                  : undefined
              }
            />
          )}
          <mesh position={[0, mh / 2, 0]} geometry={sharedBox(mw, mh, md)}>
            <meshBasicMaterial colorWrite={false} depthWrite={false} />
          </mesh>
          {(selected || hovered) && (
            <lineSegments
              position={[0, mh / 2, 0]}
              geometry={sharedEdges(mw, mh, md)}
              raycast={() => null}
            >
              <lineBasicMaterial
                color={selected ? DEVICE_SELECTED : DEVICE_EDGE}
                transparent={!selected}
                opacity={selected ? 1 : 0.5}
              />
            </lineSegments>
          )}
          {model.level === "full" && onSelectModelPort && (
            <ModelPortMarkers
              outlineAll={portsOutlined}
              deviceId={id}
              size={model.fit.size}
              plugged={pluggables === "hide" ? undefined : pluggedNames(leds)}
              transceivers={portTransceivers(leds)}
              selectedPort={selectedPort}
              onSelect={(pk) => onSelectModelPort(id, pk)}
              onMenu={
                onDeviceMenu
                  ? (pk, at) => onDeviceMenu(menuDev, { port: pk.port }, at)
                  : undefined
              }
            />
          )}
        </PlugOverlayScope>
      </group>
    )
  }

  const [w, h, depth] = box.size
  const bodyColor = selected
    ? DEVICE_SELECTED
    : hovered
      ? DEVICE_HOVER
      : d.role?.color || DEVICE_FALLBACK
  return (
    <group position={box.center} {...handlers}>
      <mesh geometry={sharedBox(w, h, depth)} castShadow receiveShadow>
        <meshStandardMaterial
          color={bodyColor}
          roughness={0.55}
          metalness={0.2}
        />
      </mesh>
      {texture && facePlane && (
        // On the face, a hair proud of it, turned to look out of the front
        // (−Z) - which also puts the photo's left on your left.
        <mesh
          geometry={facePlane}
          material={sharedFaceMaterial(texture)}
          position={[fx, fy, -depth / 2 - 0.0005]}
          rotation={[0, Math.PI, 0]}
        />
      )}
      {photo?.box && shown.length > 0 && (
        // The whole photo's frame - the markers are fractions of it - in
        // the plane of the photo, turned the same way.
        <group
          position={[px, py, -depth / 2 - 0.0005]}
          rotation={[0, Math.PI, 0]}
        >
          <PortQuads
            markers={shown}
            resolved={resolved}
            observed={observed}
            width={mm(photo.box.width)}
            height={mm(photo.box.height)}
            selectedPort={selectedPort}
            markReserved={markReserved}
            labelSource={labelSource}
            labelColor={portLabelColor}
            onSelect={(m) => onSelectPort?.(id, m)}
            onHover={
              onHoverPort ? (m, on) => onHoverPort(id, m, on) : undefined
            }
            onMenu={onPortMenu ? (m, at) => onPortMenu(id, m, at) : undefined}
            onObjectMenu={
              onDeviceMenu
                ? (target, at) =>
                    onDeviceMenu(
                      { deviceId: id, deviceName: d.name },
                      target,
                      at
                    )
                : undefined
            }
          />
        </group>
      )}
      <lineSegments geometry={sharedEdges(w, h, depth)} raycast={() => null}>
        <lineBasicMaterial
          color={selected ? DEVICE_SELECTED : DEVICE_EDGE}
          transparent={!selected}
          opacity={selected ? 1 : 0.5}
        />
      </lineSegments>
    </group>
  )
}

/** Each device type's facts, in query order - null until it has loaded. */
function typeFactsOf(
  results: {
    isPending: boolean
    data?: Pick<DeviceType, "depth_mm" | "image_ports">
  }[]
): { facts: (TypeFacts | null)[]; loading: boolean } {
  return {
    facts: results.map((r) =>
      r.data
        ? { depth: r.data.depth_mm ?? null, ports: r.data.image_ports ?? null }
        : null
    ),
    loading: results.some((r) => r.isPending),
  }
}

/** A loaded texture's height over its width; null until it has loaded. */
function textureAspect(texture: THREE.Texture | null): number | null {
  const img = texture?.image as { width?: number; height?: number } | undefined
  return img?.width && img.height ? img.height / img.width : null
}

/** The plane a photo is drawn on: the part of the face it covers, mapped
 * to that part of the photo. */
function useFacePlane(
  face: { rect: PlateBox; uv: [number, number, number, number] } | null
): THREE.PlaneGeometry | null {
  const w = face?.rect.width ?? 0
  const h = face?.rect.height ?? 0
  const [u0, v0, u1, v1] = face?.uv ?? [0, 0, 1, 1]
  const geometry = useMemo(() => {
    if (w <= 0 || h <= 0) return null
    const g = new THREE.PlaneGeometry(mm(w), mm(h))
    // Corners top-left, top-right, bottom-left, bottom-right.
    g.setAttribute(
      "uv",
      new THREE.Float32BufferAttribute([u0, v1, u1, v1, u0, v0, u1, v0], 2)
    )
    return g
  }, [w, h, u0, v0, u1, v1])
  useEffect(() => () => geometry?.dispose(), [geometry])
  return geometry
}
