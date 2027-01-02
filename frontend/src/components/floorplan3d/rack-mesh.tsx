import { useDrawnCableWays } from "@/lib/ports-outlined"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { useFrame } from "@react-three/fiber"
import type { ComponentProps } from "react"
import * as THREE from "three"

import type { FloorTileCheck } from "@/lib/api"

import type { LegendReporter } from "@/components/speed-scale"

import { AirflowGlyphs } from "./airflow-glyphs"
import { isCameraMoving, seenDistance } from "./camera-motion"
import { DeviceInstances } from "./device-instances"
import { DeviceMesh } from "./device-mesh"
import { SideStripMesh } from "./side-strip-mesh"
import { RackRuler } from "./rack-ruler"
import { SelectionOutline } from "./selection-outline"
import type { PortLabelSource } from "@/lib/api"
import { FaceLabel } from "./text-sprite"
import { RackKitFar, RackKitShell } from "./rack-kit"
import type { KitSeat, UNumbering } from "./rack-kit"
import { LEGACY_LOOK, isEnclosed } from "./rack-kit-math"
import type { SceneLook } from "./rack-kit-math"
import { BlankingFill, RackShell } from "./rack-shell"
import { PANEL_MM } from "@/lib/faceplate-geometry"

import {
  mm,
  rackBaseM,
  rackOpeningM,
  TRANSPARENT_ORDER,
  tileWorldPose,
  deviceBoxM,
  deviceViewpoint,
  deviceYM,
  rackFootprintM,
  occludesSightLine,
  rackViewpoint,
  effectiveMount,
  sideStripBoxM,
  tierFor,
} from "./world"
import type { ScenePayload, SceneTile, Tier } from "./world"
import type { PointerMenuAt } from "@/components/pointer-menu"
import type { OnDeviceMenu } from "@/components/model-viewer-menus"
import type { DeviceLeds } from "@/lib/led-state"
import { useDeviceLeds } from "@/lib/use-device-leds"
import { stackModeLeds } from "@/lib/stacks"
import { RackCablesOffContext, useDrawnStacksMode } from "@/lib/cables-off"
import { useCableWaysFill } from "@/lib/cable-ways-pref"
import { RackCableWays } from "./cable-ways-3d"
import { pathwayFills } from "./way-geometry"
import type { ScenePathway, Vec3 } from "./way-geometry"
import { useBlanksShown } from "@/lib/blanks-pref"

import type { ModelBudget } from "./rack-models"
import { managerPlaceM } from "./rack-managers"
import { RackManagers, useManagerModels } from "./rack-managers-3d"
import {
  RackModelInstances,
  useDrawnModelDevices,
  useModelBudget,
  useRackModels,
} from "./rack-model-draw"

/** Monitoring worst-status → beacon color (same semantics as the 2D rings).
 * A DIN-rail cabinet's outline takes the same colours. */
export const CHECK_COLOR: Record<string, string> = {
  down: "#ef4444",
  degraded: "#f59e0b",
  stale: "#f59e0b",
  up: "#10b981",
}

const FRAME_COLOR = "#18181b"
const FRAME_HOVER = "#3f3f46"

const WHITE = new THREE.Color("#ffffff")

/** A tint a quarter of the way to white: the same colour, under the
 * pointer. */
function lighter(hex: string): string {
  return `#${new THREE.Color(hex).lerp(WHITE, 0.25).getHexString()}`
}

/**
 * A cabinet body's colour: its Color by tint (#247), a shade lighter under
 * the pointer, else painted steel. Selected - or pointed at from the plan's
 * rack table - it keeps it: an outline says so (selection-outline).
 */
export function rackFrameColor({
  tint,
  hovered,
  base,
}: {
  tint: string | null | undefined
  hovered: boolean
  /** The rack's own colour (its Look); left out, painted steel. */
  base?: string | null
}): string {
  if (tint) return hovered ? lighter(tint) : tint
  if (base) return hovered ? lighter(base) : base
  return hovered ? FRAME_HOVER : FRAME_COLOR
}

/** Whether a rack under the pointer is drawn lighter. That is a hint for
 * picking one among many. Close by, or with one rack on its page, it would
 * only show the rack in a colour it does not have. */
export function hoverLightens(tier: Tier, alone: boolean): boolean {
  return !alone && tier !== "detail"
}

const NO_PATHWAYS: readonly ScenePathway[] = []

/** A focus-ghosted rack (everything that is NOT the focused one). */
const FOCUS_GHOST_OPACITY = 0.08

/** Painted rack steel - slight sheen so the studio environment reads on it. */
const STEEL_ROUGHNESS = 0.6
const STEEL_METALNESS = 0.35

/** The operator's shell control: closed cabinet, open frame, or see-through.
 * ORTHOGONAL to the LOD tier - the mode owns what panels exist, the tier
 * owns geometry detail. */
export type ShellMode = "solid" | "cutaway" | "xray"

export interface Sel {
  /** "tile": a tile drawn as massing (power, cooling, unlinked, Hidden) -
   * selected, its popover pinned by the plan. */
  kind: "rack" | "cabinet" | "device" | "port" | "tile" | "manager"
  tileId: string
  /** The device; for a cable manager its id in the view (rack-managers). */
  deviceId?: string
  /** Set when kind === "port": the clicked photo-port marker. */
  portName?: string
  portKind?: string
  /** The photo the marker is on, or "model": a port mapped onto a floor
   * device's 3D model (FacePorts.model). */
  portSide?: "front" | "rear" | "model"
}

/**
 * One rack cabinet at its tile position. Three LOD tiers (see `tierFor`):
 *  - far: a single frame box + name plate (cheap - scales to large rooms)
 *  - mid: that frame plus every device in ONE instanced draw call
 *  - detail: shell per `shellMode` + one clickable box per racked device at
 *    true U position/size, wearing its device-type face image
 *
 * Shell modes: solid = side panels + smoked-glass doors; cutaway = open
 * post frame; x-ray = the open frame up close and a bare cabinet OUTLINE at
 * distance, with devices ghosted except the selected one. Lines and solid
 * frames on purpose - the first x-ray ghosted every shell box and the
 * per-frame transparency sort flickered like a broken sign.
 *
 * `ghosted` (focus on another cabinet) collapses the WHOLE rack to one
 * low-opacity box: full ghost geometry across a hall churned the same sort
 * and fetched textures nobody could see. Still clickable to move the focus.
 */
export function RackMesh(props: ComponentProps<typeof RackInView>) {
  const cablesOff = useDrawnCableWays() === "hide"
  return (
    <RackCablesOffContext.Provider value={cablesOff}>
      <RackInView {...props} />
    </RackCablesOffContext.Provider>
  )
}

function RackInView({
  plan,
  tile,
  check,
  selection,
  showUNumbers,
  showNames,
  namesScope = "all",
  namesAtEdge = false,
  showAirflow,
  shellMode = "cutaway",
  ghosted = false,
  focusDeviceId = null,
  attention = null,
  onSelect,
  onFlyTo,
  onLegend,
  onPortMenu,
  onDeviceMenu,
  portLabelSource = "",
  portLabelColor = "#ffffff",
  engaged: engagedProp = false,
  plugsFirst = false,
  markReserved = false,
  tint = null,
  highlighted = false,
  leds: roomLeds,
  budget: roomBudget,
  plate = true,
  detailM,
  onHover,
}: {
  plan: ScenePayload["plan"]
  tile: SceneTile
  check?: FloorTileCheck | null
  selection: Sel | null
  showUNumbers: boolean
  showNames: boolean
  /** Which racks carry device name plates: every one, or only the rack the
   * operator has highlighted (selected, or holding the focused device). */
  namesScope?: "all" | "selected"
  /** Name plates start at the rail edge and run outward, off the gear,
   * instead of sitting on the faceplate. */
  namesAtEdge?: boolean
  /** Draw intake/exhaust cones per device (near tier only). */
  showAirflow?: boolean
  shellMode?: ShellMode
  /** Focus mode is on and THIS rack is not the focused one. */
  ghosted?: boolean
  /** Focus is on one device in THIS rack - its siblings ghost. */
  focusDeviceId?: string | null
  /** World point the operator is looking at (the selected rack's centre);
   * racks blocking the sight line to it auto-ghost. */
  attention?: [number, number, number] | null
  onSelect: (sel: Sel) => void
  onFlyTo: (target: THREE.Vector3, position: THREE.Vector3) => void
  /** Forwarded to each device so the room's legend keys what's on screen. */
  onLegend?: LegendReporter
  /** A hardware marker right-clicked: the port it is, at the pointer. */
  onPortMenu?: (sel: Sel, at: PointerMenuAt) => void
  /** A port or module bay of a device right-clicked (photo face or model):
   * the device menus for it, at the pointer. */
  onDeviceMenu?: OnDeviceMenu
  /** Deployment port-label choice and colour, forwarded to each device. */
  portLabelSource?: PortLabelSource
  portLabelColor?: string
  /** The rack is what the view is about (one rack on its page): resolve
   * its ports and poll their live state without waiting to be selected. */
  engaged?: boolean
  /** Draw the devices with cables in full from the start: their plugs say
   * where the cables begin, which would else move when one comes closer. */
  plugsFirst?: boolean
  /** Draw ports held for a cable amber, as the 2D faceplate does. */
  markReserved?: boolean
  /** The plan's Color by colour for this rack (#247): the cabinet's body
   * takes it - the frame far off, the posts, caps and panels up close - as
   * its 2D tile's fill does. Null: painted steel. Pass it in the room's
   * frame stamp too, or the canvas keeps the old colour. */
  tint?: string | null
  /** Pointed at from outside the room - a row in the plan's rack table. */
  highlighted?: boolean
  /** The room's status LEDs by device (one request for the room). Left
   * out, the rack asks for its own model-drawn devices'. */
  leds?: Readonly<Record<string, DeviceLeds>>
  /** The room's triangle budget (rack-model-draw); left out, the rack has
   * its own. */
  budget?: ModelBudget
  /** Its name over its front. */
  plate?: boolean
  /** Nearer than this (m, to its surface) it is drawn in detail, unless it
   * is the selected one: then as any. Left out, as near as any. */
  detailM?: number
  /** The pointer comes onto the rack, or leaves it. */
  onHover?: (over: boolean) => void
}) {
  const rack = tile.rack!
  const { width, depth, height } = rackFootprintM(rack)
  // U-positioned gear renders per tier; side-mounted 0U strips render in
  // BOTH tiers (one box each - a PDU that pops in/out reads as a glitch).
  const positioned = useMemo(
    () => rack.devices.filter((d) => d.position != null),
    [rack.devices]
  )
  const mounted = useMemo(
    () =>
      rack.devices.filter(
        (d) => d.position == null && effectiveMount(rack, d) !== ""
      ),
    [rack]
  )
  // Turned by its whole facing about the tile's centre (tile-pose.ts).
  const {
    centre: [cx, cz],
    rotY,
  } = tileWorldPose(plan, tile)
  const [hovered, setHovered] = useState(false)
  const xray = shellMode === "xray"

  // Manual LOD (NOT drei <Detailed>/THREE.LOD): the raycaster ignores
  // `visible`, so an invisible far-tier solid box would sit in front of the
  // devices and eat their clicks. Mount exactly one tier instead - unmounted
  // meshes can't be raycast.
  //
  // Distance is measured to the cabinet's SURFACE (centre minus half its
  // diagonal), not its centre - centre-distance made big/edge-of-room racks
  // flip tiers later than they looked, reading as "devices missing up close".
  // `tierFor` carries the hysteresis that keeps orbiting on a boundary from
  // strobing; with the demand frameloop this runs only on frames the controls
  // already trigger.
  const [tier, setTier] = useState<Tier>("far")
  const tierRef = useRef<Tier>("far")
  const [viewRear, setViewRear] = useState(false)
  const viewRearRef = useRef(false)
  // This cabinet stands between the eye and the selected one - fade it.
  const [autoDim, setAutoDim] = useState(false)
  const autoDimRef = useRef(false)
  const centre = useMemo(
    () => new THREE.Vector3(cx, height / 2, cz),
    [cx, cz, height]
  )
  const halfDiag = useMemo(
    () => Math.hypot(width, height, depth) / 2,
    [width, height, depth]
  )
  useFrame(({ camera }) => {
    // Both swaps below go through useState, so each one re-renders this rack -
    // and a detail-tier rack re-renders two dozen DeviceMesh subtrees with
    // their queries and memos. While the camera is moving, dozens of racks
    // cross a threshold every frame, and the resulting React cascade is what
    // made every nav keypress cost 130–800 ms. Motion draws; settling
    // re-tiers. See camera-motion.ts.
    if (isCameraMoving()) return
    const dist = seenDistance(
      camera,
      camera.position.distanceTo(centre) - halfDiag
    )
    let next = tierFor(dist, tierRef.current)
    if (
      next === "detail" &&
      detailM != null &&
      selection?.tileId !== tile.id &&
      dist > (tierRef.current === "detail" ? detailM * 1.25 : detailM)
    )
      next = "mid"
    if (next !== tierRef.current) {
      tierRef.current = next
      setTier(next)
    }
    // Which side of the cabinet the eye is on. The rack group is turned by
    // rotY and its front plane faces local −Z, so the world-space front
    // normal is (−sin, 0, −cos). Normalised dot with a dead band, or the
    // panels would thrash while the camera slides along the row.
    const vx = camera.position.x - centre.x
    const vz = camera.position.z - centre.z
    const len = Math.hypot(vx, vz)
    if (len > 1e-6) {
      const d = (vx * -Math.sin(rotY) + vz * -Math.cos(rotY)) / len
      const rear = viewRearRef.current ? d < 0.05 : d < -0.05
      if (rear !== viewRearRef.current) {
        viewRearRef.current = rear
        setViewRear(rear)
      }
    }
    // Auto-ghost: when another rack is selected and this one blocks the line
    // of sight to it, fade this one out of the way. Same settle gating as the
    // tier swap, so it never churns React while the camera moves. Hysteresis
    // on the sight-line radius (engage tight, release loose) so a rack near
    // the edge of the line can't flap dim/undim as you orbit - which read as
    // the faceplates popping in and out.
    const half = Math.max(width, depth) / 2
    const r = autoDimRef.current ? half + 0.35 : half * 0.6
    const blocking =
      attention != null &&
      selection?.tileId !== tile.id &&
      occludesSightLine(
        [camera.position.x, camera.position.y, camera.position.z],
        attention,
        [centre.x, centre.y, centre.z],
        r
      )
    if (blocking !== autoDimRef.current) {
      autoDimRef.current = blocking
      setAutoDim(blocking)
    }
  })

  const rackSelected =
    selection?.tileId === tile.id && selection.kind === "rack"
  // What it is built as (rack-shell, rack-kit); an older cached payload
  // draws the cabinet it always did.
  const look = rack.look ?? LEGACY_LOOK
  const frameColor = rackFrameColor({
    tint,
    hovered: hovered && !ghosted && hoverLightens(tier, engagedProp),
    base: rack.look ? look.colour : null,
  })
  const beacon = check ? (CHECK_COLOR[check] ?? null) : null
  // The viewer's Blanks choice over the Look's fill (lib/blanks-pref).
  const blanksShown = useBlanksShown()
  // Side-mounted 0U gear on its kit's channels: a bracket behind each.
  const seats = useMemo<KitSeat[]>(
    () =>
      mounted.flatMap((d) => {
        const b = sideStripBoxM(rack, d, width, depth)
        return b.seat ? [{ name: b.seat.name, y: b.y, h: b.h }] : []
      }),
    [mounted, rack, width, depth]
  )
  // A kit with U-number strips prints the numbers on them, in place of the
  // ruler.
  const kitLabels = !!(look.kit?.model_url && look.kit.parts["label:u"])
  const numbering = useMemo<UNumbering | null>(
    () =>
      showUNumbers
        ? { start: rack.starting_unit, desc: rack.desc_units }
        : null,
    [showUNumbers, rack.starting_unit, rack.desc_units]
  )

  const flyTo = () => {
    // Same math as the HUD's front↔rear flip (world.rackViewpoint), so
    // double-click and flip can never frame the cabinet differently.
    const vp = rackViewpoint(plan, tile, height, "front")
    onFlyTo(
      new THREE.Vector3(vp.target[0], vp.target[1], vp.target[2]),
      new THREE.Vector3(vp.position[0], vp.position[1], vp.position[2])
    )
  }

  const dimmed = ghosted || autoDim
  // Focus-ghosted cabinets drop their overlays (labels on a ghost read as
  // noise); x-ray keeps them - it is still the room, just opened up.
  const showOverlays = tier === "detail" && !dimmed

  // Live port + SNMP resolution is TWO fetches per device, and it used to fire
  // for every device in the detail tier. In a full hall that is ~1000 XHRs at
  // once: Chrome runs out of resource slots (ERR_INSUFFICIENT_RESOURCES) and
  // the main thread spends the frame budget on fetch/JSON/query churn instead
  // of drawing. Only the cabinet the operator has actually engaged with -
  // selected, or holding the focused device - resolves it. That caps the
  // traffic at one rack's worth (~24 devices) no matter how big the room is.
  const engaged =
    engagedProp || selection?.tileId === tile.id || focusDeviceId != null
  const liveData = tier === "detail" && !dimmed && engaged

  // Racked devices with a 3D model draw it in their slot while the rack is
  // near (rack-model-draw): full up close, the far copy instanced further
  // off, the photo box past the room's triangle budget. Focus-ghosted
  // siblings keep their ghost box.
  const ghostIds = useMemo(
    () =>
      focusDeviceId == null
        ? null
        : new Set(
            positioned
              .filter(
                (d) =>
                  d.id !== focusDeviceId &&
                  !(
                    (selection?.kind === "device" ||
                      selection?.kind === "port") &&
                    selection.deviceId === d.id
                  )
              )
              .map((d) => d.id)
          ),
    [focusDeviceId, positioned, selection]
  )
  const rackCentre = useMemo(() => [cx, cz] as const, [cx, cz])
  const budget = useModelBudget(roomBudget)
  const waysMode = useDrawnCableWays()
  const cabled = useMemo(
    () =>
      plugsFirst && waysMode !== "hide"
        ? new Set(
            [...(rack.cords ?? []), ...(rack.ways ?? [])].flatMap((c) =>
              c.ends.map((e) => e.device)
            )
          )
        : null,
    [plugsFirst, waysMode, rack.cords, rack.ways]
  )
  const models = useRackModels({
    owner: tile.id,
    rack,
    devices: positioned,
    rackDepthM: depth,
    centre: rackCentre,
    rotY,
    active: tier === "detail" && !dimmed,
    skip: ghostIds,
    full: cabled,
    budget,
  })
  const managerId =
    selection?.kind === "manager" && selection.tileId === tile.id
      ? (selection.deviceId ?? null)
      : null
  const { managers, draws: managerModels } = useManagerModels({
    owner: tile.id,
    rack,
    depthM: depth,
    centre: rackCentre,
    rotY,
    active: tier === "detail" && !dimmed,
    skip: useCallback(
      (id: string) => focusDeviceId != null && focusDeviceId !== id,
      [focusDeviceId]
    ),
    budget,
  })
  // The units the blanking fill leaves alone: devices and managers.
  const filled = useMemo(
    () => [
      ...positioned,
      ...managers.map((m) => ({
        position: rack.desc_units
          ? rack.starting_unit + rack.u_height - m.u - m.h
          : rack.starting_unit + m.u,
        u_height: m.h,
        face: m.rear ? ("rear" as const) : ("front" as const),
        is_full_depth: false,
      })),
    ],
    [positioned, managers, rack]
  )
  // Their LEDs: the room's, else this rack's own request.
  const drawn = useDrawnModelDevices(budget)
  const ownLeds = useDeviceLeds(
    roomLeds === undefined ? drawn : [],
    roomLeds === undefined
  )
  // As the viewer's Stacks choice draws them (lib/stacks).
  const stacksMode = useDrawnStacksMode()
  const rawLeds = roomLeds ?? ownLeds
  const leds = useMemo(
    () => stackModeLeds(rawLeds, stacksMode),
    [rawLeds, stacksMode]
  )
  // Cable ways (cable-ways-3d): the viewer's choice, the fill overlay, and
  // what the kit draws of them (its managers, their covers, their fill).
  const waysFill = useCableWaysFill()
  const pathways = rack.pathways ?? NO_PATHWAYS
  const fills = useMemo(
    () =>
      waysFill
        ? pathwayFills(
            new Map(pathways.map((p) => [p.key, p])),
            rack.ways ?? []
          )
        : null,
    [waysFill, pathways, rack.ways]
  )
  const covers =
    waysMode === "show" ? "hide" : waysMode === "ghost" ? "ghost" : "solid"
  const toLocal = useMemo(() => {
    const c = Math.cos(rotY)
    const sn = Math.sin(rotY)
    return (p: Vec3): Vec3 => {
      const dx = p[0] - cx
      const dz = p[2] - cz
      return [dx * c - dz * sn, p[1], dx * sn + dz * c]
    }
  }, [cx, cz, rotY])

  return (
    <group
      position={[cx, 0, cz]}
      rotation={[0, rotY, 0]}
      onClick={(e) => {
        e.stopPropagation()
        onSelect({ kind: "rack", tileId: tile.id })
      }}
      onDoubleClick={(e) => {
        e.stopPropagation()
        flyTo()
      }}
      onPointerOver={(e) => {
        e.stopPropagation()
        setHovered(true)
        onHover?.(true)
        document.body.style.cursor = "pointer"
      }}
      onPointerOut={() => {
        setHovered(false)
        onHover?.(false)
        document.body.style.cursor = ""
      }}
    >
      {dimmed ? (
        // Focus context or sight-line blocker: one ghost box, still clickable.
        <Frame
          w={width}
          h={height}
          d={depth}
          color={frameColor}
          ghostOpacity={FOCUS_GHOST_OPACITY}
        />
      ) : tier === "detail" ? (
        <group>
          {/* X-ray up close = the open cutaway frame; the see-through story
              is told by the ghosted DEVICES, not by transparent tin. */}
          <RackBody
            rackId={rack.id}
            look={look}
            units={rack.u_height}
            w={width}
            h={height}
            d={depth}
            color={frameColor}
            mode={xray ? "cutaway" : shellMode}
            seats={seats}
            numbering={showOverlays ? numbering : null}
            baseM={rackBaseM(rack)}
            shiftM={(rackOpeningM(rack) - mm(PANEL_MM.opening)) / 2}
            pathways={pathways}
            covers={covers}
            fills={fills}
          />
          {look.blanking_fill && blanksShown && (
            <BlankingFill
              rack={rack}
              look={look}
              devices={filled}
              depth={depth}
            />
          )}
          {positioned.map((d) => {
            const isSel =
              (selection?.kind === "device" || selection?.kind === "port") &&
              selection.deviceId === d.id
            // Only FOCUS ghosts devices (spotlighting one, dimming its rack
            // siblings). X-ray deliberately does not: x-ray removes the TIN,
            // not the equipment - faceplates and ports stay rendered and
            // clickable (owner override of the original ghost-except-
            // selected spec).
            const devGhost =
              !isSel && focusDeviceId != null && d.id !== focusDeviceId
            return (
              <DeviceMesh
                key={d.id}
                rack={rack}
                dev={d}
                model={models.get(d.id) ?? null}
                leds={leds[d.id] ?? null}
                showModelPorts={liveData}
                onDeviceMenu={onDeviceMenu}
                onSelectModelPort={(deviceId, pk) =>
                  onSelect({
                    kind: "port",
                    tileId: tile.id,
                    deviceId,
                    portName: pk.port.marker,
                    portKind: pk.port.kind ?? "interface",
                    portSide: "model",
                  })
                }
                rackWidthM={width}
                rackDepthM={depth}
                selected={isSel}
                ghosted={devGhost}
                selectedPort={
                  selection?.kind === "port" && selection.deviceId === d.id
                    ? selection.portName
                    : null
                }
                showTexture={!devGhost}
                viewRear={viewRear}
                livePorts={liveData}
                onLegend={onLegend}
                portLabelSource={portLabelSource}
                portLabelColor={portLabelColor}
                markReserved={markReserved}
                onZoomTo={(target) => {
                  // Same fly-to channel the rack's own double-click uses,
                  // one level down: frame THIS device's face.
                  const vp = deviceViewpoint(
                    plan,
                    tile,
                    deviceBoxM(rack, target, width, depth)
                  )
                  onFlyTo(
                    new THREE.Vector3(...vp.target),
                    new THREE.Vector3(...vp.position)
                  )
                }}
                onSelect={(deviceId) =>
                  onSelect({ kind: "device", tileId: tile.id, deviceId })
                }
                onSelectPort={(deviceId, marker, side) =>
                  onSelect({
                    kind: "port",
                    tileId: tile.id,
                    deviceId,
                    portName: marker.name,
                    portKind: marker.kind,
                    portSide: side,
                  })
                }
                onPortMenu={
                  onPortMenu
                    ? (deviceId, marker, side, at) =>
                        onPortMenu(
                          {
                            kind: "port",
                            tileId: tile.id,
                            deviceId,
                            portName: marker.name,
                            portKind: marker.kind,
                            portSide: side,
                          },
                          at
                        )
                    : undefined
                }
              />
            )
          })}
          <RackModelInstances draws={models} leds={leds} />
        </group>
      ) : (
        <group>
          {xray ? (
            <OutlineShell
              w={width}
              h={height}
              d={depth}
              color={tint ?? undefined}
            />
          ) : !isEnclosed(look.frame) ? (
            // An open frame is never a closed box, near or far: Danbyte's
            // own posts and frame, a few boxes.
            <RackShell
              rackId={rack.id}
              look={look}
              w={width}
              h={height}
              d={depth}
              color={frameColor}
              mode="cutaway"
            />
          ) : tier === "mid" && look.kit?.far_url ? (
            // Mid range: the kit's far box; far off, the plain one.
            <RackKitFar
              url={look.kit.far_url}
              w={width}
              h={height}
              d={depth}
              color={frameColor}
              fallback={
                <Frame w={width} h={height} d={depth} color={frameColor} />
              }
            />
          ) : (
            <Frame w={width} h={height} d={depth} color={frameColor} />
          )}
          {/* Mid range: the gear is there, in one draw call, unreadable. */}
          {tier === "mid" && (
            <DeviceInstances
              rack={rack}
              devices={positioned}
              rackWidthM={width}
              rackDepthM={depth}
            />
          )}
        </group>
      )}
      {!dimmed && tier !== "far" && (
        <RackManagers
          rack={rack}
          depthM={depth}
          managers={managers}
          draws={managerModels}
          cables={waysMode}
          fill={waysFill}
          selectedId={managerId}
          focusId={focusDeviceId}
          interactive={tier === "detail"}
          onSelect={(deviceId) =>
            onSelect({ kind: "manager", tileId: tile.id, deviceId })
          }
          onZoomTo={(m) => {
            const p = managerPlaceM(rack, m, depth)
            const vp = deviceViewpoint(plan, tile, {
              y: p.y,
              h: p.h,
              boxH: p.h,
              dx: 0,
              dz: p.z,
              dd: 0,
              mountedRear: m.rear,
            })
            onFlyTo(
              new THREE.Vector3(...vp.target),
              new THREE.Vector3(...vp.position)
            )
          }}
        />
      )}
      {!dimmed && (
        <RackCableWays
          rack={rack}
          tier={tier}
          mode={waysMode}
          fill={waysFill}
          kitDrawn={!!look.kit?.model_url}
          toLocal={toLocal}
          selectedDevice={
            selection?.kind === "device" || selection?.kind === "port"
              ? (selection.deviceId ?? null)
              : null
          }
        />
      )}
      {!dimmed &&
        mounted.map((d) => (
          <SideStripMesh
            key={d.id}
            rack={rack}
            dev={d}
            rackWidthM={width}
            rackDepthM={depth}
            selected={
              (selection?.kind === "device" || selection?.kind === "port") &&
              selection.deviceId === d.id
            }
            selectedPort={
              selection?.kind === "port" && selection.deviceId === d.id
                ? selection.portName
                : null
            }
            // Outlet quads are a near-range affordance, like every overlay;
            // so is a seated strip's model.
            showPorts={tier === "detail"}
            showModel={tier === "detail"}
            onSelect={() =>
              onSelect({ kind: "device", tileId: tile.id, deviceId: d.id })
            }
            onSelectPort={(marker, side) =>
              onSelect({
                kind: "port",
                tileId: tile.id,
                deviceId: d.id,
                portName: marker.name,
                portKind: marker.kind,
                portSide: side,
              })
            }
          />
        ))}
      {/* Airflow cues - near tier only, like every overlay; the glyph layer
          reports its legend content and retracts it on unmount. */}
      {showOverlays && showAirflow && (
        <AirflowGlyphs rack={rack} legendKey={tile.id} onLegend={onLegend} />
      )}
      {/* Overlays - near tier only, and drawn FLAT on the front face so they
          stay anchored (billboards piled up in the aisle). */}
      {showOverlays && showUNumbers && !kitLabels && (
        <RackRuler rack={rack} width={width} depth={depth} />
      )}
      {showOverlays &&
        showNames &&
        (namesScope !== "selected" || engaged) &&
        positioned.map((dev) => {
          const { y, h } = deviceYM(rack, dev)
          return namesAtEdge ? (
            // Off the gear: the plate starts just past the rail opening (the
            // frame strip) and runs outward, so nothing on the faceplate is
            // covered. The face is drawn mirrored (π about Y), so "outward
            // to the viewer's right" is world −x here.
            <FaceLabel
              key={`name-${dev.id}`}
              text={dev.name}
              heightM={Math.min(0.03, h * 0.7)}
              align="left"
              anchorX="left"
              position={[
                -(rackOpeningM(rack) / 2 + 0.01),
                y + h / 2,
                -depth / 2 - 0.01,
              ]}
            />
          ) : (
            <FaceLabel
              key={`name-${dev.id}`}
              text={dev.name}
              // On the face, just right of the U-ruler rail, at the device's
              // slot; a hair in front of the photo. Height ≈ ⅔U so it fits.
              heightM={Math.min(0.03, h * 0.7)}
              align="left"
              position={[
                -width / 2 + (showUNumbers ? 0.09 : 0.03),
                y + h / 2,
                -depth / 2 - 0.01,
              ]}
            />
          )
        })}
      {(rackSelected || highlighted) && !dimmed && (
        <SelectionOutline w={width} h={height} d={depth} />
      )}
      {beacon && !dimmed && (
        // raycast disabled - decoration must never steal the rack's clicks.
        <mesh position={[0, height + 0.03, 0]} raycast={() => null}>
          <boxGeometry args={[width * 0.6, 0.05, 0.06]} />
          <meshStandardMaterial
            color={beacon}
            emissive={beacon}
            emissiveIntensity={0.6}
          />
        </mesh>
      )}
      {/* Rack name plate - flat on the front, above the top U, facing the
          aisle. Flat (not billboard) so neighbours don't overlap. */}
      {!dimmed && plate && (
        <FaceLabel
          text={tile.label || rack.name}
          heightM={0.11}
          align="center"
          position={[0, height + 0.09, -depth / 2 - 0.01]}
        />
      )}
    </group>
  )
}

/** Far-tier cabinet body: one solid box (ghosted while focus is elsewhere). */
function Frame({
  w,
  h,
  d,
  color,
  ghostOpacity = 0,
}: {
  w: number
  h: number
  d: number
  color: string
  ghostOpacity?: number
}) {
  // Ghosts neither cast nor catch shadows - a see-through box with a solid
  // shadow reads as a bug.
  const ghost = ghostOpacity > 0
  return (
    <mesh
      position={[0, h / 2, 0]}
      castShadow={!ghost}
      receiveShadow={!ghost}
      renderOrder={ghost ? TRANSPARENT_ORDER.ghost : 0}
    >
      <boxGeometry args={[w, h, d]} />
      {/* Keyed single material with explicit mode props - a same-type
          solid/ghost ternary is diffed in place and r3f resets removed props
          to 0 (transparent=0 breaks three's strict checks; see WallMesh). */}
      <meshStandardMaterial
        key={ghost ? "ghost" : "solid"}
        color={color}
        roughness={STEEL_ROUGHNESS}
        metalness={STEEL_METALNESS}
        transparent={ghost}
        opacity={ghost ? ghostOpacity : 1}
        depthWrite={!ghost}
      />
    </mesh>
  )
}

/**
 * Far-tier x-ray: the cabinet as a bare edge outline. Lines have no
 * transparency-sort order to lose, which is the whole reason this replaced
 * ghost boxes. The invisible box underneath keeps the cabinet clickable
 * (colorWrite/depthWrite off - raycastable, never drawn).
 */
function OutlineShell({
  w,
  h,
  d,
  color = "#71717a",
}: {
  w: number
  h: number
  d: number
  /** The rack's Color by tint, else a neutral grey. */
  color?: string
}) {
  const edges = useMemo(
    () => new THREE.EdgesGeometry(new THREE.BoxGeometry(w, h, d)),
    [w, h, d]
  )
  useEffect(() => () => edges.dispose(), [edges])
  return (
    <group>
      <mesh position={[0, h / 2, 0]}>
        <boxGeometry args={[w, h, d]} />
        <meshBasicMaterial colorWrite={false} depthWrite={false} />
      </mesh>
      <lineSegments
        geometry={edges}
        position={[0, h / 2, 0]}
        raycast={() => null}
      >
        <lineBasicMaterial color={color} transparent opacity={0.9} />
      </lineSegments>
    </group>
  )
}

/**
 * Near-tier cabinet: built from its rack kit when it has one (rack-kit),
 * else Danbyte's own drawn rack from its Look (rack-shell), which also
 * stands in while the kit loads.
 */
function RackBody({
  rackId,
  look,
  units,
  w,
  h,
  d,
  color,
  mode,
  seats,
  numbering,
  baseM,
  shiftM,
  pathways,
  covers,
  fills,
}: {
  rackId: string
  look: SceneLook
  units: number
  w: number
  h: number
  d: number
  color: string
  mode: "solid" | "cutaway"
  seats: readonly KitSeat[]
  numbering: UNumbering | null
  baseM: number
  shiftM: number
  pathways: readonly ScenePathway[]
  covers: "hide" | "ghost" | "solid"
  fills: ReadonlyMap<string, string> | null
}) {
  const own = (
    <RackShell
      rackId={rackId}
      look={look}
      w={w}
      h={h}
      d={d}
      color={color}
      mode={mode}
    />
  )
  if (!look.kit?.model_url) return own
  return (
    <RackKitShell
      rackId={rackId}
      kit={look.kit}
      look={look}
      units={units}
      w={w}
      h={h}
      d={d}
      color={color}
      mode={mode}
      seats={seats}
      numbering={numbering}
      baseM={baseM}
      shiftM={shiftM}
      pathways={pathways}
      covers={covers}
      fills={fills}
      fallback={own}
    />
  )
}
