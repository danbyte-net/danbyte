import { useEffect, useMemo, useRef, useState } from "react"
import { useThree } from "@react-three/fiber"
import type { ThreeEvent } from "@react-three/fiber"
import { useQuery } from "@tanstack/react-query"
import * as THREE from "three"

import { type FacePort, type FacePorts, type ImagePortMarker } from "@/lib/api"
import {
  bayHex,
  EMPTY_LEGEND,
  legendContent,
  liveHex,
  portCapabilityHex,
  portHex,
} from "@/lib/faceplate-colors"
import type { LegendContent } from "@/lib/faceplate-colors"
import {
  normalizePortName,
  useObservedPorts,
} from "@/components/device-faceplate"
import type { ObservedPort } from "@/components/device-faceplate"
import type { PointerMenuAt } from "@/components/pointer-menu"
import type {
  DeviceMenuTarget,
  MenuDevice,
  OnDeviceMenu,
} from "@/components/model-viewer-menus"
import { useReportLegend, type LegendReporter } from "@/components/speed-scale"
import { effectivePortLabelSource, portLabelText } from "@/lib/port-label"
import type { DeviceLeds } from "@/lib/led-state"
import { pluggedNames, portTransceivers } from "@/lib/port-plugs"
import { useDrawnPluggables, usePortsOutlined } from "@/lib/ports-outlined"
import type { PortLabelSource } from "@/lib/api"
import { fetchFacePortsBatched } from "@/lib/face-ports-batch"
import { facePortsOnSide } from "@/lib/faceplate-layout"

import { PlugOverlayScope } from "./plug-overlay"
import {
  StackCard,
  useStackLook,
  useStackScene,
  useStackSelect,
} from "./stack-scene"
import { ModelPortMarkers } from "./device-model-port-markers"
import { BayHits } from "./bay-hits"
import type { MappedPortPick } from "./device-model-port-markers"
import { InstancedModelOverlays } from "./rack-model-draw"
import type { RackModelDraw } from "./rack-model-draw"
import { FaceLabel } from "./text-sprite"
import { useMaxAnisotropy } from "./texture-quality"
import {
  TRANSPARENT_ORDER,
  deviceBoxM,
  syntheticPortMarkers,
  type SceneDevice,
  type SceneRack,
} from "./world"

export const DEVICE_FALLBACK = "#52525b"
export const DEVICE_SELECTED = "#0ea5e9"
/** Standing edge line - the box's silhouette, dark enough to read against
 * both a pale faceplate photo and a dark role colour. */
export const DEVICE_EDGE = "#18181b"

/** A device's edge line: the selection's colour when it, or a member of
 * its stack, is selected; else the plain edge. */
export function edgeColor(
  selected: boolean,
  stackLook: "hover" | "select" | null
): string {
  return selected || stackLook === "select" ? DEVICE_SELECTED : DEVICE_EDGE
}

// Photo-port quad tint: the SAME status colours the 2D faceplate uses (speed
// tint via portState / PORT_STATE_HEX, live SNMP via liveHex), so a port lights
// identically in 2D and 3D. A marker with no matching component on THIS device
// is "undefined" (dim grey); a selected/armed port is amber.
const PORT_UNDEFINED = "#3f3f46" // zinc-700 · marker with no real port here
const PORT_SELECTED = "#fbbf24" // amber-400 · picked for cabling
// Observed reality disagrees with the record. Outlined, NOT recoloured: the
// marker keeps showing the source of truth and the drift reads as a separate
// signal - same contract as the 2D faceplate's amber ring.
const PORT_DRIFT = "#f59e0b" // amber-500
/** A port held for a future cable - a planned reservation, no cable yet:
 * amber, as the 2D faceplate outlines it. Drawn where the view asks for it
 * (`markReserved`). */
export const PORT_RESERVED = "#f59e0b" // amber-500

/** Held but not cabled: what the reserved colour marks. A planned cable
 * already on the port draws as cabled, as it does in 2D. */
export function isReserved(
  fp: Pick<FacePort, "connected" | "cable_state"> | null | undefined
): boolean {
  return !!fp && !fp.connected && fp.cable_state === "reserved"
}
/** How far the drift halo sticks out past the marker (metres) - ~2mm each side,
 * visible at rack distance without swallowing a small disk bay. */
const DRIFT_HALO_M = 0.004

// ─── Shared box + edge geometry ──────────────────────────────────────────────
// A hall of full cabinets holds thousands of devices, and nearly all of them
// are one of a handful of sizes (1U and 2U at full width). Allocating a fresh
// BoxGeometry AND EdgesGeometry per device meant ~5000 buffers for ~4 distinct
// shapes - the dominant cost once racks got filled. Keyed to the millimetre
// and shared: three.js keeps transforms per mesh, so one geometry serves any
// number of devices. Never disposed - the set is tiny and lives as long as
// the room does.
const boxCache = new Map<string, THREE.BoxGeometry>()
const edgeCache = new Map<string, THREE.BufferGeometry>()

const sizeKey = (w: number, h: number, d: number) =>
  `${Math.round(w * 1000)}:${Math.round(h * 1000)}:${Math.round(d * 1000)}`

export function sharedBox(w: number, h: number, d: number): THREE.BoxGeometry {
  const key = sizeKey(w, h, d)
  let g = boxCache.get(key)
  if (!g) {
    g = new THREE.BoxGeometry(w, h, d)
    boxCache.set(key, g)
  }
  return g
}

export function sharedEdges(
  w: number,
  h: number,
  d: number
): THREE.BufferGeometry {
  const key = sizeKey(w, h, d)
  let g = edgeCache.get(key)
  if (!g) {
    g = new THREE.EdgesGeometry(sharedBox(w, h, d))
    edgeCache.set(key, g)
  }
  return g
}

/** Shared photo-plane geometry, same reasoning as the box cache. */
const planeCache = new Map<string, THREE.PlaneGeometry>()

function sharedPlane(w: number, h: number): THREE.PlaneGeometry {
  const key = `${Math.round(w * 1000)}:${Math.round(h * 1000)}`
  let g = planeCache.get(key)
  if (!g) {
    g = new THREE.PlaneGeometry(w, h)
    planeCache.set(key, g)
  }
  return g
}

/** ONE material per image, not one per device wearing it. Twenty identical
 * servers used to mint twenty MeshBasicMaterials around the same texture, and
 * the renderer sorts by material - distinct materials mean re-binding the
 * program and uniforms for every box instead of once for the whole batch. */
const faceMaterialCache = new Map<THREE.Texture, THREE.MeshBasicMaterial>()

export function sharedFaceMaterial(t: THREE.Texture): THREE.MeshBasicMaterial {
  let m = faceMaterialCache.get(t)
  if (!m) {
    m = new THREE.MeshBasicMaterial({ map: t, toneMapped: false })
    faceMaterialCache.set(t, m)
  }
  return m
}

// ─── Face-texture cache ──────────────────────────────────────────────────────
// One texture per device-type image URL, shared across every device box that
// wears it (a rack of 20 identical switches loads one image). LRU-capped so a
// huge catalog can't hold the GPU hostage - but generously: a tight cap made
// rooms with many distinct device types thrash (evict → reload → planes
// flickering in and out while moving).
const MAX_TEXTURES = 256
const cache = new Map<string, THREE.Texture>()

function getTexture(
  url: string,
  anisotropy: number,
  onLoad: () => void
): THREE.Texture | null {
  const hit = cache.get(url)
  if (hit) {
    // Refresh LRU position.
    cache.delete(url)
    cache.set(url, hit)
    return hit
  }
  new THREE.TextureLoader().load(url, (t) => {
    t.colorSpace = THREE.SRGBColorSpace
    t.anisotropy = anisotropy
    if (cache.size >= MAX_TEXTURES) {
      const oldest = cache.keys().next().value
      if (oldest) {
        cache.get(oldest)?.dispose()
        cache.delete(oldest)
      }
    }
    cache.set(url, t)
    onLoad()
  })
  return null
}

/** Subscribe to a cached texture; re-renders (and re-draws the demand-frameloop
 * canvas) when it lands. */
export function useFaceTexture(url: string | null): THREE.Texture | null {
  const invalidate = useThree((s) => s.invalidate)
  const anisotropy = useMaxAnisotropy()
  const [, bump] = useState(0)
  const tex = url ? (cache.get(url) ?? null) : null
  useEffect(() => {
    if (!url || cache.has(url)) return
    getTexture(url, anisotropy, () => {
      bump((n) => n + 1)
      invalidate()
    })
  }, [url, anisotropy, invalidate])
  return tex
}

/**
 * A face's photo-port markers resolved to the device's real ports, and their
 * live state - what `PortQuads` colours by. The face-ports payload comes
 * through the room's batched bulk request (drift included, so a marker SNMP
 * disagrees with gets its halo), keyed per device so the port card reads
 * the same entry; SNMP observed state through the 2D faceplate's own query.
 * Reports the colours the quads put on screen to `onLegend`, by device.
 *
 * `enabled` resolves the markers - one more device in the next bulk
 * request. `observe` polls SNMP, a request per device, so a caller keeps it
 * to the faces that draw interface ports. With the demand frameloop, a
 * frame is kicked whenever either lands.
 */
export function useFacePortState({
  deviceId,
  markers,
  side,
  enabled,
  observe = enabled,
  onLegend,
}: {
  deviceId: string
  markers: ImagePortMarker[]
  side: "front" | "rear"
  enabled: boolean
  observe?: boolean
  onLegend?: LegendReporter
}): {
  resolved: Map<string, FacePort>
  observed: Map<string, ObservedPort> | null
} {
  const facePorts = useQuery({
    queryKey: ["device-face-ports", deviceId],
    // One bulk request per rack-load, not one per device: every mesh that
    // asks within the same short window rides the same call.
    queryFn: (): Promise<FacePorts> => fetchFacePortsBatched(deviceId),
    enabled,
    staleTime: 30_000,
  })
  const resolved = useMemo(
    () => facePortsOnSide(facePorts.data, side),
    [facePorts.data, side]
  )
  // Live SNMP facts, same source (and cache) as the 2D faceplate - near
  // devices with markers only, so the room doesn't poll every cabinet.
  const observed = useObservedPorts(observe ? deviceId : undefined)
  // Demand frameloop: nudge a redraw when the resolved/live state (colours) land.
  const invalidate = useThree((s) => s.invalidate)
  useEffect(() => {
    invalidate()
  }, [resolved, observed, invalidate])

  // Which colours this face actually uses - walked exactly like the quads,
  // so the room's legend can't claim a tier nothing on screen wears.
  const legend = useMemo((): LegendContent => {
    if (!enabled || markers.length === 0) return EMPTY_LEGEND
    const ports: Parameters<typeof legendContent>[0]["ports"] = []
    const parts: { status?: { id: string } | null }[] = []
    const bays: { occupied: boolean }[] = []
    const obs = new Map<string, { oper_status: string; admin_status: string }>()
    for (const m of markers) {
      const fp = resolved.get(m.name)
      if (!fp?.id) continue
      // A module bay reads occupancy, not health - and it shares `kind: null`
      // with hardware, so the MARKER's kind is what tells them apart.
      if (m.kind === "module-bay") {
        bays.push({ occupied: !!fp.module })
        continue
      }
      // kind === null is a hardware marker: status colour, not a speed tier.
      if (fp.kind === null) {
        parts.push({ status: fp.status })
        continue
      }
      ports.push({
        enabled: fp.enabled,
        cable: fp.connected,
        speed: fp.speed,
        type: fp.type,
      })
      const key = normalizePortName(fp.name)
      const live = observed?.get(key)
      if (live) obs.set(key, live)
    }
    return legendContent({ ports, observed: obs, parts, bays })
  }, [enabled, markers, resolved, observed])
  useReportLegend(onLegend, deviceId, legend)
  return { resolved, observed }
}

/**
 * A face's photo-port markers as quads: on a racked device's face in the
 * room, and on a cabinet device's photo. The face is `width` × `height`
 * metres, centred on the group, its plane facing +Z; each marker sits at its
 * fractions of it (x right, y down from the top-left), a hair in front of
 * the photo. Coloured as the 2D faceplate colours a port - live SNMP, else
 * speed and cable, a free port its capability faint, a bay its occupancy, a
 * part its status, a hold amber where `markReserved` - with an amber halo
 * where SNMP drifts and the port's label inside. Each quad takes its own
 * pointer, so a port is hovered and clicked on its own.
 */
export function PortQuads({
  markers,
  resolved,
  observed,
  width: dw,
  height: boxH,
  selectedPort,
  markReserved = false,
  labelSource,
  labelColor: portLabelColor,
  onSelect,
  onHover,
  onMenu,
  onObjectMenu,
}: {
  markers: ImagePortMarker[]
  resolved: Map<string, FacePort>
  observed: Map<string, ObservedPort> | null
  width: number
  height: number
  /** Name of the marker currently selected on this face, if any. */
  selectedPort?: string | null
  /** Draw ports held for a cable amber (`PORT_RESERVED`). */
  markReserved?: boolean
  /** What a port's label shows (the device's own say applied). */
  labelSource: PortLabelSource
  labelColor: string
  onSelect: (marker: ImagePortMarker) => void
  /** Pointer over (true) or off (false) a marker. */
  onHover?: (marker: ImagePortMarker, on: boolean) => void
  /** A hardware marker right-clicked - pressed and let go where it was
   * pressed, so a right-drag still pans the camera - at the pointer. */
  onMenu?: (marker: ImagePortMarker, at: PointerMenuAt) => void
  /** A resolved port or module bay right-clicked, the same way: the device
   * menus (`model-viewer-menus`) for it, at the pointer. */
  onObjectMenu?: (target: DeviceMenuTarget, at: PointerMenuAt) => void
}) {
  const [hoveredPort, setHoveredPort] = useState<number | null>(null)
  // Where the right button went down, to tell a click from a pan.
  const rightDown = useRef<{ x: number; y: number } | null>(null)
  // A face unmounted under the pointer (a door shut, a tier dropped) never
  // gets its pointer-out: let go of the hover on the way out.
  const hoveredRef = useRef<ImagePortMarker | null>(null)
  const hoverRef = useRef(onHover)
  useEffect(() => {
    hoverRef.current = onHover
  })
  useEffect(
    () => () => {
      if (hoveredRef.current) hoverRef.current?.(hoveredRef.current, false)
    },
    []
  )
  return (
    <>
      {markers.map((m, i) => {
        // image (mx,my): x right, y DOWN from top-left → plane-local X
        // right, Y up, so flip y. Each quad owns its pointer events and
        // stops propagation, so a port is hoverable/clickable on its own
        // rather than folding into the whole device's click.
        const isSel = selectedPort != null && m.name === selectedPort
        const isHot = hoveredPort === i
        const fp = resolved.get(m.name)
        const defined = !!fp?.id
        // Same colouring as the 2D faceplate: live SNMP wins when present,
        // else the speed/cable/enabled tint (with the type's max speed as
        // fallback). Free ports show their capability tier, faded.
        const obs = defined
          ? observed?.get(normalizePortName(fp!.name))
          : undefined
        const tint = defined
          ? {
              enabled: fp!.enabled,
              cable: fp!.connected,
              speed: fp!.speed,
              type: fp!.type,
            }
          : null
        const capability = tint ? portCapabilityHex(tint) : null
        // Module bays share `kind: null` with hardware, so the MARKER's
        // kind separates them: a bay reads occupied/empty, a part reads
        // health. Both from the shared colour module, so 2D and 3D can't
        // teach different colours.
        const bay = defined && m.kind === "module-bay"
        const bayFull = bay && !!fp.module
        // Hardware markers (disk bays…): the PART's status colour
        // (failed = red), same as the 2D photo faceplate.
        const hardware = defined && !bay && fp!.kind === null
        // Held for a cable, where the view marks holds: amber, over the
        // live state - a reserved port is down by definition.
        const reserved =
          markReserved && defined && !bay && !hardware && isReserved(fp)
        const color = isSel
          ? PORT_SELECTED
          : !defined
            ? PORT_UNDEFINED
            : bay
              ? bayHex(bayFull)
              : hardware
                ? fp!.status?.color || "#64748b"
                : reserved
                  ? PORT_RESERVED
                  : obs
                    ? liveHex(obs)
                    : (capability ?? portHex(tint!))
        // Undefined markers sit dim in the back; idle ports and empty bays
        // faint (the photo stays the star - mirrors the 2D ~35% outline);
        // lit ports, hardware and filled bays solid.
        // What a right-click here opens: a part's statuses, else the port's
        // or the bay's menu.
        const menu: ((at: PointerMenuAt) => void) | null =
          hardware && onMenu
            ? (at) => onMenu(m, at)
            : defined && !hardware && onObjectMenu
              ? (at) => onObjectMenu(bay ? { bay: fp.name } : { port: fp }, at)
              : null
        const opacity =
          isSel || isHot
            ? 0.9
            : !defined
              ? 0.2
              : bay
                ? bayFull
                  ? 0.66
                  : 0.32
                : !hardware && capability && !reserved
                  ? 0.32
                  : 0.66
        return (
          <group key={i}>
            {/* Drift halo: an amber quad a touch larger, sitting just
                BEHIND the marker so only its border shows - the 3D reading
                of the 2D ring. Declarative <planeGeometry> so r3f owns
                (and disposes) it; raycast off so it never eats a click. */}
            {defined && fp!.drift && !isSel && (
              <mesh
                raycast={() => null}
                position={[(m.x - 0.5) * dw, (0.5 - m.y) * boxH, 0.001]}
              >
                <planeGeometry
                  args={[m.w * dw + DRIFT_HALO_M, m.h * boxH + DRIFT_HALO_M]}
                />
                <meshBasicMaterial
                  color={PORT_DRIFT}
                  transparent
                  opacity={0.95}
                  toneMapped={false}
                  depthWrite={false}
                />
              </mesh>
            )}
            <mesh
              name={m.name}
              position={[(m.x - 0.5) * dw, (0.5 - m.y) * boxH, 0.0015]}
              onClick={(e) => {
                e.stopPropagation()
                onSelect(m)
              }}
              onPointerDown={
                menu
                  ? (e) => {
                      if (e.nativeEvent.button === 2)
                        rightDown.current = {
                          x: e.nativeEvent.clientX,
                          y: e.nativeEvent.clientY,
                        }
                    }
                  : undefined
              }
              onPointerUp={
                menu
                  ? (e) => {
                      const from = rightDown.current
                      rightDown.current = null
                      if (e.nativeEvent.button !== 2 || !from) return
                      const { clientX: x, clientY: y } = e.nativeEvent
                      if (Math.hypot(x - from.x, y - from.y) > 4) return
                      e.stopPropagation()
                      menu({ x, y })
                    }
                  : undefined
              }
              onPointerOver={(e) => {
                e.stopPropagation()
                setHoveredPort(i)
                hoveredRef.current = m
                onHover?.(m, true)
                document.body.style.cursor = "pointer"
              }}
              onPointerOut={(e) => {
                e.stopPropagation()
                setHoveredPort((cur) => (cur === i ? null : cur))
                if (hoveredRef.current === m) hoveredRef.current = null
                onHover?.(m, false)
                document.body.style.cursor = ""
              }}
            >
              <planeGeometry args={[m.w * dw, m.h * boxH]} />
              <meshBasicMaterial
                color={color}
                transparent
                opacity={opacity}
                toneMapped={false}
                depthWrite={false}
              />
              {/* The port's label, fitted inside the marker: the band is
                  capped by the marker's width and height, so a long label
                  shrinks rather than spills. */}
              {(() => {
                const t =
                  labelSource && defined
                    ? portLabelText(labelSource, {
                        label: fp!.label,
                        hideLabel: fp!.label_hidden,
                        cableLabel: fp!.cable_label,
                        peerDevice: fp!.peer?.device,
                        peerPortLabel: fp!.peer?.port_label,
                      })
                    : ""
                return t ? (
                  <FaceLabel
                    text={t}
                    position={[0, 0, 0.0005]}
                    rotation={[0, 0, 0]}
                    heightM={m.h * boxH * 0.8}
                    maxWidthM={m.w * dw * 0.9}
                    align="center"
                    fontFamily="'Inter Variable', Inter, ui-sans-serif, system-ui, sans-serif"
                    color={fp!.label_color || portLabelColor}
                    background="rgba(0,0,0,0.55)"
                  />
                ) : null
              })()}
            </mesh>
          </group>
        )
      })}
    </>
  )
}

/**
 * One racked device: a box at its true U position, clickable, wearing its
 * device-type face image on the exposed side when one exists (the rest of the
 * box keeps the role color). Rendered only in the rack's near-LOD tier, so
 * textures never load for far-away cabinets.
 */
export function DeviceMesh({
  rack,
  dev,
  rackWidthM,
  rackDepthM,
  selected,
  ghosted = false,
  selectedPort,
  showTexture,
  viewRear,
  livePorts,
  onSelect,
  onSelectPort,
  onPortMenu,
  onZoomTo,
  onLegend,
  portLabelSource = "",
  portLabelColor = "#ffffff",
  markReserved = false,
  model = null,
  leds,
  showModelPorts = false,
  onSelectModelPort,
  onDeviceMenu,
}: {
  rack: SceneRack
  dev: SceneDevice
  rackWidthM: number
  rackDepthM: number
  selected: boolean
  /** X-ray / focus dimming: the box fades to a low-opacity ghost (still
   * clickable - clicking a ghost selects it, which un-ghosts it). The
   * caller also drops `showTexture`, so ghosts never fetch images/ports. */
  ghosted?: boolean
  /** Name of the photo port currently selected on THIS device, if any. */
  selectedPort?: string | null
  /** Near tier only - keeps image fetches away from far cabinets. */
  showTexture: boolean
  /** True while the camera is behind the cabinet - picks which of the device's
   * own panels (and which photo) is the one you can see. */
  viewRear: boolean
  /** Resolve markers to real ports and poll live SNMP. Costs two fetches per
   * device, so the caller grants it only for the engaged cabinet. */
  livePorts: boolean
  onSelect: (deviceId: string) => void
  /** A photo port was clicked - anchor for HUD + cable building. `side` is
   * the device PANEL the marker lives on (image_ports front vs rear) - the
   * key face-ports resolves it under. */
  onSelectPort: (
    deviceId: string,
    marker: ImagePortMarker,
    side: "front" | "rear"
  ) => void
  /** A hardware marker right-clicked, at the pointer: its part's menu. */
  onPortMenu?: (
    deviceId: string,
    marker: ImagePortMarker,
    side: "front" | "rear",
    at: PointerMenuAt
  ) => void
  /** Double-click - fly the camera onto this device's face. Same gesture the
   * rack already answers, one level down. */
  onZoomTo?: (dev: SceneDevice) => void
  /** Report the colours this face puts on screen, so the room's legend keys
   * only those. Near tier only - a far cabinet draws no port colours. */
  onLegend?: LegendReporter
  /** The deployment's port-label choice and colour, read once by the room
   * and handed down - a device must not subscribe to /api/me on its own. */
  portLabelSource?: PortLabelSource
  portLabelColor?: string
  /** Draw ports held for a cable amber (`PORT_RESERVED`). */
  markReserved?: boolean
  /** Its 3D model in the slot (rack-model-draw), granted by the room's
   * budget: "full" draws it here, "far" is drawn instanced by the rack and
   * this keeps only the pointer's box. Null: the photo box. */
  model?: RackModelDraw | null
  /** Its status LEDs (null: none lit), on the full model. */
  leds?: DeviceLeds | null
  /** Draw the ports mapped onto the full model (near, engaged rack). */
  showModelPorts?: boolean
  /** A port on the model was clicked. */
  onSelectModelPort?: (deviceId: string, pick: MappedPortPick) => void
  /** A port or module bay right-clicked - on the photo face or the model -
   * at the pointer: the device menus for it. */
  onDeviceMenu?: OnDeviceMenu
}) {
  const [hovered, setHovered] = useState(false)
  const labelSource = effectivePortLabelSource(portLabelSource, dev.port_labels)
  const menuDev: MenuDevice = { deviceId: dev.id, deviceName: dev.name }
  // Shared geometry - the cables layer anchors runs to these same numbers.
  const { y, h, dx, dz, dw, dd, boxH, mountedRear } = deviceBoxM(
    rack,
    dev,
    rackWidthM,
    rackDepthM
  )

  // Which of the device's OWN two panels the camera can see. A full-depth box
  // on the front rail shows its front panel to the cold aisle and its REAR
  // panel to whoever is standing behind the cabinet; a rear-mounted box is the
  // other way round. Keying this off the mount face alone meant walking around
  // to the hot aisle still showed you front photos, and rear images never
  // rendered at all.
  const showingFront = viewRear === mountedRear
  const imageUrl = showingFront
    ? (dev.front_image ?? dev.rear_image)
    : (dev.rear_image ?? dev.front_image)
  const texture = useFaceTexture(showTexture ? imageUrl : null)

  // Resolve this device's markers to real ports (id + cabled state) so the
  // quads can be lit by connection status, not just drawn. Lazy: only near
  // (showTexture) devices that actually carry markers on the shown face.
  const side = showingFront ? "front" : "rear"
  // Memoized: the legend derives from these, and a fresh `[]` every render
  // would make it recompute (and re-report) forever.
  //
  // Power components with no photo marker get SYNTHETIC quads on the rear
  // panel - laid out by world.syntheticPortMarkers, the same function the
  // cable layer anchors runs with, then rendered/clicked through the exact
  // same path as photo markers. Without them a PSU inlet that no photo marks
  // simply could not be clicked to start a connection.
  const synthetic = useMemo(
    () => (side === "rear" ? syntheticPortMarkers(dev) : []),
    [dev, side]
  )
  const markers = useMemo(() => {
    const real = dev.image_ports?.[side] ?? []
    return synthetic.length ? [...real, ...synthetic] : real
  }, [dev, side, synthetic])
  // Markers still DRAW without this (they ride in the scene payload); what it
  // gates is resolving them to real ports and polling live SNMP, which is two
  // requests per device. See the caller for why that has to stay bounded.
  const wantPorts = showTexture && livePorts && markers.length > 0
  const { resolved, observed } = useFacePortState({
    deviceId: dev.id,
    markers,
    side,
    enabled: wantPorts,
    onLegend,
  })

  // A stack member lights with its stack (stack-scene): hovering or
  // selecting any member highlights every one.
  const stack = leds?.stack ?? null
  const stackScene = useStackScene()
  const stackLook = useStackLook(stack?.id)
  useStackSelect(stack?.id, selected)
  const lit = hovered || stackLook !== null

  const bodyColor =
    lit && !ghosted ? "#71717a" : dev.role_color || DEVICE_FALLBACK

  // Both SHARED across every device of the same size - see the caches above.
  // The edge line is drawn for every solid device, not just the selected one:
  // with a photo face on the front and the studio key light raking the sides,
  // an un-edged box loses its silhouette and the faceplate reads as a picture
  // floating in the rack.
  const box = sharedBox(dw, boxH, dd)
  const edges = ghosted ? null : sharedEdges(dw, boxH, dd)

  // The parts in the ports, as this viewer chose (View menu).
  const pluggables = useDrawnPluggables()
  const portsOutlined = usePortsOutlined()

  const handlers = {
    onClick: (e: ThreeEvent<MouseEvent>) => {
      e.stopPropagation()
      onSelect(dev.id)
    },
    onDoubleClick: onZoomTo
      ? (e: ThreeEvent<MouseEvent>) => {
          e.stopPropagation()
          onZoomTo(dev)
        }
      : undefined,
    onPointerOver: (e: ThreeEvent<PointerEvent>) => {
      e.stopPropagation()
      setHovered(true)
      if (stack) stackScene?.highlight.hover(stack.id)
      document.body.style.cursor = "pointer"
    },
    onPointerOut: () => {
      setHovered(false)
      if (stack) stackScene?.highlight.hover(null, stack.id)
      document.body.style.cursor = ""
    },
  }

  if (model && !ghosted) {
    // The model in its slot, drawn by the rack's instanced groups (rack-
    // model-draw); here only what is this device's own - the plugs and
    // stack heads on a full model, its bay boxes and port markers, hover
    // and selection. The pointer's target is one invisible box the model's
    // size, not its triangles.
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
              leds={leds ?? null}
              pluggables={pluggables}
              deviceId={dev.id}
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
          {(selected || lit) && (
            <lineSegments
              position={[0, mh / 2, 0]}
              geometry={sharedEdges(mw, mh, md)}
              raycast={() => null}
            >
              <lineBasicMaterial
                color={edgeColor(selected, stackLook)}
                transparent={!selected}
                opacity={selected ? 1 : 0.5}
              />
            </lineSegments>
          )}
          {hovered && stack && (
            <StackCard stack={stack} at={[-mw / 2, mh, -md / 2]} />
          )}
          {model.level === "full" && showModelPorts && onSelectModelPort && (
            <ModelPortMarkers
              outlineAll={portsOutlined}
              deviceId={dev.id}
              size={model.fit.size}
              plugged={pluggables === "hide" ? undefined : pluggedNames(leds)}
              transceivers={portTransceivers(leds)}
              selectedPort={selectedPort ?? null}
              onSelect={(pk) => onSelectModelPort(dev.id, pk)}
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

  return (
    <group position={[dx, y + h / 2, dz]} {...handlers}>
      {/* receiveShadow as well as cast: without it a device took no shadow
          from the gear above it and the rack interior rendered flat.
          Ghosts take a fixed transparent order so they can't reshuffle
          against the cabinet glass as the camera moves. */}
      <mesh
        castShadow={!ghosted}
        receiveShadow={!ghosted}
        renderOrder={ghosted ? TRANSPARENT_ORDER.ghost : 0}
        geometry={box}
      >
        {/* Ghosting = the room's one transparency convention. */}
        {ghosted ? (
          <meshStandardMaterial
            color={bodyColor}
            roughness={0.55}
            metalness={0.2}
            transparent
            opacity={0.12}
            depthWrite={false}
          />
        ) : (
          <meshStandardMaterial
            color={bodyColor}
            roughness={0.55}
            metalness={0.2}
          />
        )}
      </mesh>
      {(texture || synthetic.length > 0) && (
        // The exposed face, textured with the device-type photo, plus any
        // photo-anchored port markers on top of it. Both share one frame
        // (a hair off the box to dodge z-fighting). It sits on the side the
        // camera is on, not the side the box is bolted to: the rack's front
        // plane faces −Z, its rear +Z. Synthetic power quads don't need the
        // photo, so the frame mounts for them even with no face image.
        <group
          position={[0, 0, (dd / 2 + 0.002) * (viewRear ? 1 : -1)]}
          rotation={[0, viewRear ? 0 : Math.PI, 0]}
        >
          {texture && (
            <mesh
              geometry={sharedPlane(dw, boxH)}
              material={sharedFaceMaterial(texture)}
            />
          )}
          <PortQuads
            markers={markers}
            resolved={resolved}
            observed={observed}
            width={dw}
            height={boxH}
            selectedPort={selectedPort}
            markReserved={markReserved}
            labelSource={labelSource}
            labelColor={portLabelColor}
            // The panel this marker is ON (the shown side), not the face the
            // box is bolted to: a front-mounted server's PSU markers live in
            // image_ports.rear, and face-ports resolves per panel - passing
            // the mount face made every rear-panel port unresolvable from the
            // HUD.
            onSelect={(m) => onSelectPort(dev.id, m, side)}
            onObjectMenu={
              onDeviceMenu
                ? (target, at) => onDeviceMenu(menuDev, target, at)
                : undefined
            }
            onMenu={
              onPortMenu
                ? (m, at) => onPortMenu(dev.id, m, side, at)
                : undefined
            }
          />
        </group>
      )}
      {hovered && stack && (
        <StackCard stack={stack} at={[-dw / 2, boxH / 2, -dd / 2]} />
      )}
      {edges && (
        <lineSegments geometry={edges} raycast={() => null}>
          <lineBasicMaterial
            color={edgeColor(selected, stackLook)}
            transparent={!selected}
            opacity={selected ? 1 : 0.5}
          />
        </lineSegments>
      )}
    </group>
  )
}
