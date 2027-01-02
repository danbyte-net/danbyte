import {
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react"
import type { ReactNode } from "react"
import { createPortal } from "react-dom"
import { Scan } from "lucide-react"

import * as THREE from "three"

import { lazyChunk } from "@/lib/lazy-chunk"
import { roomQuality } from "@/lib/render-quality"
import type { RenderQualitySetting } from "@/lib/render-quality"
import { Link } from "@tanstack/react-router"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  Cable,
  FacePorts,
  FloorPlanLiveState,
  FloorPlanFloor,
  FloorPlanStack,
  ImagePortMarker,
  InventoryItemRow,
  Paginated,
  Rack,
  TerminationInput,
} from "@/lib/api"
import { legendIsEmpty } from "@/lib/faceplate-colors"
import { useLegendCollector } from "@/components/speed-scale"
import { FaceplateLegend } from "@/components/device-faceplate"
import { LegendFrame } from "@/components/map-legend"
import { InventoryItemDialog } from "@/components/device-inventory-pane"
import { InstallModuleDialog } from "@/components/device-modules-pane"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Loading } from "@/components/loading"
import { useCameraMode } from "@/lib/camera-mode"
import { CameraModeToggle } from "@/components/camera-mode-toggle"
import { BarButton, BarIconButton } from "@/components/map-toolbar"
import { OpenLink } from "@/components/open-link"
import { cn } from "@/lib/utils"
import { BESIDE_LEVELS } from "@/components/floorplan/level-mode"
import { Checkbox } from "@/components/ui/checkbox"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { CableForm } from "@/components/cable-form"
import { QueryError } from "@/components/query-error"
import { StackCableCard } from "@/components/stack-cable-tools"
import { useMe } from "@/lib/use-me"
import { usePortLabelsShown } from "@/lib/port-labels-pref"

import {
  cableEndsAnchored,
  cableRunBox,
  CablesLayer,
  CableTrace3D,
  roomWayExits,
  useCabinetEntries,
  useCablePaths,
} from "./cable-trace-3d"
import {
  CabinetDeviceHoverHud,
  CabinetDeviceHud,
  CabinetHoverHud,
  CabinetHud,
  CabinetPortHoverHud,
  CabinetPortHud,
  createHoverStore,
  deviceHoverKey,
  portHoverKey,
} from "./cabinet-hud"
import { CabinetMesh } from "./cabinet-mesh"
import { DeviceHud, PortHud, rackPortPosition } from "./hud-cards"
import { PartMarkerMenu, useCanSetPartStatus } from "@/components/part-status"
import type { PartMarkerAt } from "@/components/part-status"
import { useDeviceMenus } from "@/components/model-viewer-menus"
import type { OnDeviceMenu } from "@/components/model-viewer-menus"
import type { FlyToRequest, NavApi } from "./camera-rig"
import { isEditableTarget, useEscapeLadder } from "./escape"
import { edgeSolids, middleOf, tileSolids, wallSolids } from "./solids"
import { ViewControl } from "./view-control"
import type { MenuSpot } from "./view-control"
import { ViewMenu } from "./view-menu"
import { WalkControls } from "./walk-legend"
import { WalkOverlay, WalkRig } from "./walk-rig"
import { setWalkLegend, useWalkLegend } from "./walk-store"
import {
  areaBox,
  floorFootprint,
  planBounds,
  smallestArea,
  wallBox,
} from "./focus-boxes"
import type { FocusBox } from "./focus-boxes"
import { doorKey, setDoorOpen } from "./door-state"
import { boxViewpoint, objectViewpoint, stripEnd } from "./object-viewpoint"
import type { Viewpoint } from "./object-viewpoint"
import type { SceneFocus } from "./scene-focus"
import { Room } from "./room"
import type { DrawingFloor } from "./room"
import { RackMesh } from "./rack-mesh"
import { newModelBudget, useDrawnModelDevices } from "./rack-model-draw"
import { useDeviceLedsPayload } from "@/lib/use-device-leds"
import { stackCableIds, stackOf } from "@/lib/stacks"
import { CablesOffContext } from "@/lib/cables-off"
import { setLidsShown, useLidsShown, useViewKey } from "@/lib/lids-pref"
import { useStacksMode } from "@/lib/stacks-pref"
import type { Sel, ShellMode } from "./rack-mesh"
import { RackHud } from "./rack-hud"
import { HudActions } from "./hud-actions"
import type { HudActionsProps } from "./hud-actions"
import { useRoomActionsPlace } from "@/components/floorplan/room-actions"
import { roomStamp } from "./room-stamp"
import type { AreaShape, LabelShape } from "@/components/floorplan/shapes"
import type { ExplodeStore } from "@/components/floorplan/level-explode"
import { useTheme } from "@/components/theme-provider"

import { AreaFloorMesh } from "./area-floor-mesh"
import type { EditHandlesProps } from "./edit-handles"
import { CameraFanMeshes } from "./camera-fan-mesh"
import type { CameraView } from "@/components/floorplan/camera-view"
import { RaisedFloorMesh } from "./raised-floor-mesh"
import { raisedRegions } from "../floorplan/raised-floor-shape"
import { NoWebGL, Stage, roomLights } from "./stage"
import { ReadableNames3D, sceneTileName } from "./readable-names"
import { planTexts } from "./plan-text"
import type { PlanTextShow } from "./plan-text"
import { createPlanTextBus } from "./plan-text-bus"
import { PlanTextDriver, PlanTextLayer } from "./plan-text-layer"
import { SummaryMembers3D, createSummaryStore } from "./summary-picker"
import { TileGhostMesh } from "./tile-ghost-mesh"
import { FloorDevicesLayer, isPlacedDevice } from "./floor-device-mesh"
import { aimedScene } from "@/components/floorplan/hand-view"
import { isMounted } from "../floorplan/mounting"
import { TrayCut } from "../floorplan/tray-end"
import { useLookThrough } from "./look-through"
import { MountsLayer } from "./mount-hardware"
import { cameraEyes, hungView } from "./mount-pose"
import { TrayBaskets } from "./tray-mesh"
import { WallMesh } from "./wall-mesh"
import { sceneKey, useScene } from "./use-scene"
import { BuildingLevels, RiserRuns, Roofline, Slab } from "./building"
import {
  gridBox,
  levelsBounds,
  lowestFloor,
  placeLevels,
} from "./building-math"
import { ExplodeDriver } from "./level-explode-3d"
import { ManagerHud } from "./manager-hud"
import { CableStores, useNaturalWays, usePortCable } from "./natural-cables"
import { StackCables, StackSceneContext, newStackScene } from "./stack-scene"
import { WayTraceParts } from "./cable-ways-3d"
import { TraceCard, TraceHighlight } from "./trace-highlight"
import { TraceStore } from "./trace-store"
import { CableWayStore } from "@/lib/cable-way-store"
import type { CableWaysScene } from "./cable-ways-3d"
import { useCableShapeChoice, useCableWaysMode } from "@/lib/cable-ways-pref"
import { shareRoomQuality } from "@/lib/room-quality"
import { useDrawnPluggables } from "@/lib/ports-outlined"
import type { StackScene } from "./stack-scene"
import { CordEndStore } from "@/lib/cord-run"
import { poseBounds, tilePose } from "../floorplan/tile-pose"
import type { LevelMode } from "./building-math"
import {
  cabinetBoxM,
  cellM,
  cellToWorld,
  floorDeviceBoxM,
  mm,
  rackFootprintM,
  rackViewpoint,
  rowAxes,
  sceneRaised,
  tileStandsIn,
  webglSupported,
  type ScenePayload,
  type SceneTile,
  type SceneTray,
  trayAt,
  trayElevationM,
} from "./world"

const NO_AREAS: AreaShape[] = []
const NO_LABELS: LabelShape[] = []

type Spot = [number, number, number]

/** The building around the active level of an aligned floor plan. */
export interface Building3D {
  stack: FloorPlanStack
  mode: LevelMode
  /** The explode the levels ease toward (0-1 of a storey) - read in the
   * frame loop, never through a render. */
  explode: ExplodeStore
  /** Another level clicked: make it the active one, flying to `tileId`. */
  onGoLevel: (floorId: string, tileId?: string) => void
}

/**
 * The 3D room view - the floor plan extruded into a navigable scene: racks as
 * cabinets at their tile positions (clickable devices at true U positions up
 * close), trays at their recorded elevations, monitoring beacons from the same
 * `/state/` poll the 2D canvas uses. Double-click a rack to fly the camera to
 * its front; `traceCableId` traces that cable (trace-highlight).
 *
 * This module (and everything under `floorplan3d/`) is the ONLY place three.js
 * may be imported; the route loads it via `React.lazy` so the 3D stack stays
 * in its own chunk. Default export for `lazy()`.
 */
/** How much of the room's right side the plan's detail panel covers (px). */
function panelInset(): number {
  const room = document.querySelector("[data-floor-canvas] canvas")
  const panel = document.querySelector("[data-map-panel]")
  if (!room || !panel) return 0
  const r = room.getBoundingClientRect()
  return Math.max(0, r.right - panel.getBoundingClientRect().left)
}

const NO_VIEWS: readonly CameraView[] = []

/** The selected object's handles: in their own chunk, asked for in Edit. */
const EditHandles = lazyChunk(() => import("./edit-handles"))

/** The plan being edited in the room: the page's own draft, selection and
 * history - the room only draws and reports. */
export interface SceneEdit {
  /** The draft laid over the saved room (floorplan/scene-draft.ts). */
  draft: (saved: ScenePayload) => ScenePayload
  selectedId: string | null
  onSelect: (tileId: string | null) => void
  /** What is changed on the plan's drawing only, clicked: a wall, a tray,
   * an area (null: something else). */
  onStructure: (
    row: { kind: "wall" | "tray" | "area"; id: string } | null
  ) => void
  /** The selected tile's handles. */
  handles: Omit<EditHandlesProps, "scene" | "views" | "view"> | null
}

/** The room's selection for a tile chosen on the plan. */
function tileSel(
  data: ScenePayload | undefined,
  id: string | null
): Sel | null {
  const t = id ? data?.tiles.find((x) => x.id === id) : null
  if (!t) return null
  return t.rack
    ? { kind: "rack", tileId: t.id }
    : t.cabinet
      ? { kind: "cabinet", tileId: t.id }
      : t.device
        ? { kind: "device", tileId: t.id, deviceId: t.device.id }
        : { kind: "tile", tileId: t.id }
}

export default function FloorScene3D({
  planId,
  liveState,
  hiddenTileIds,
  recedeTileIds = null,
  traceCableId,
  onOpenCable,
  onOpenLanes,
  onOpenDevice,
  onOpenTile,
  focusTarget = null,
  showUNumbers = false,
  showNames = false,
  namesScope = "all",
  namesAtEdge = false,
  showAirflow = false,
  floorPeek = false,
  showCables = false,
  showWalls = true,
  showCeiling = false,
  shellMode = "cutaway",
  quality = "auto",
  cableScale = 1,
  cableLook = "auto",
  tints,
  racks,
  pointTileIds,
  focusRack = null,
  drawingFloor = null,
  areas = NO_AREAS,
  labels = NO_LABELS,
  showPlanLabels = true,
  showAreaNames = true,
  showZoneLabels = true,
  readableNames = false,
  readableIcons = true,
  readableCallouts = true,
  muteBackground = true,
  building = null,
  cameraViews = NO_VIEWS,
  edit = null,
}: {
  /** Edit is on: the room draws the draft and a click selects in it. */
  edit?: SceneEdit | null
  /** The cameras' views, cut short by the walls (camera-view.ts): flat
   * fans on the floor. Empty with Display > Camera FOV cones off. */
  cameraViews?: readonly CameraView[]
  /** An aligned floor plan: its other levels drawn around this one, as
   * the level mode says (building.tsx). */
  building?: Building3D | null
  planId: string
  liveState: FloorPlanLiveState | null
  /** Tiles the plan's eyes have switched off - not drawn here either. */
  hiddenTileIds?: Set<string>
  /** Tiles the plan's filter leaves out: ghosted, as focus ghosts. */
  recedeTileIds?: ReadonlySet<string> | null
  traceCableId?: string | null
  /** A tray's card: its lanes, in their editor. */
  onOpenLanes?: (trayId: string) => void
  /** A cable run clicked: the plan's cable panel in place of the room's
   * cable card (null: clicked away). */
  onOpenCable?: (cableId: string | null) => void
  /** A device clicked: the plan's device panel in place of its card. */
  onOpenDevice?: (tileId: string, deviceId: string) => void
  /** A tile drawn as massing clicked (power, cooling, unlinked, Hidden):
   * the plan pins its popover at `at` (px in the room); null: deselected. */
  onOpenTile?: (tileId: string | null, at?: { x: number; y: number }) => void
  /** Fly to a cable's run or a tile (Find, Show on plan); a new `n` flies
   * again. */
  focusTarget?: SceneFocus | null
  /** Overlay toggles - owned by the route's View popover, like the 2D prefs. */
  showUNumbers?: boolean
  showNames?: boolean
  /** Name plates on every rack, or only the highlighted one. */
  namesScope?: "all" | "selected"
  /** Name plates start at the rail edge and run off the gear. */
  namesAtEdge?: boolean
  showAirflow?: boolean
  /** Lift the raised floor: translucent finished-floor slabs so underfloor
   * trays and cable runs read through the plenum. */
  floorPeek?: boolean
  showCables?: boolean
  /** Walls default ON - a drawn wall that silently didn't render would read
   * as a bug; hiding the room shell is the opt-in. */
  showWalls?: boolean
  /** Ceiling plane - default OFF; it only reads from inside the room. */
  showCeiling?: boolean
  /** Cabinet shell: solid (doors on) / cutaway (open frame) / x-ray. */
  shellMode?: ShellMode
  /** Effects budget (shadows, AO, dpr) - per-device, "auto" probes the GPU. */
  quality?: RenderQualitySetting
  /** Cable jacket multiplier - 1 is life size; per-device, from the View menu. */
  cableScale?: number
  /** Tubes, lines, or auto (tubes up to the room's tube limit). */
  cableLook?: "auto" | "tubes" | "lines"
  /** Each rack tile's colour under the plan's Color by (#247), by tile id -
   * the 2D fill, as the cabinet's tint. */
  tints?: ReadonlyMap<string, string>
  /** The plan's racks with their figures, by rack id, when the plan has
   * asked for them - the selected rack's card reads them. */
  racks?: ReadonlyMap<string, Rack>
  /** Rack tiles pointed at from the rack table: lit as selected. */
  pointTileIds?: ReadonlySet<string>
  /** A rack table row clicked: select that rack and fly to its front. A
   * new `n` flies again to the same rack. */
  focusRack?: { tileId: string; n: number } | null
  /** The plan's CAD drawing as the floor texture (room.tsx). */
  drawingFloor?: DrawingFloor | null
  /** Rooms and areas drawn on the plan: flat tints on the floor, and
   * their names on it. */
  areas?: AreaShape[]
  /** The labels placed on the plan, written on the floor (plan-text.ts). */
  labels?: LabelShape[]
  /** Display > Labels (3D): the placed labels and the trays' names. */
  showPlanLabels?: boolean
  /** Display > Room & area names (3D). */
  showAreaNames?: boolean
  /** Display > Zone labels: the zones' names, as on the 2D plan. */
  showZoneLabels?: boolean
  /** Display > Object size: Readable - every object's name at one size on
   * screen, thinned (readable-names.tsx). */
  readableNames?: boolean
  /** Display > Icons when zoomed out: the names' plates carry the
   * object's icon. */
  readableIcons?: boolean
  /** Display > Callouts: a crowd of Readable names is called out or
   * summarised (name-layout.ts). */
  readableCallouts?: boolean
  /** Display > Muted background: the floor's picture muted as on the 2D
   * plan. */
  muteBackground?: boolean
}) {
  const saved = useScene(planId)
  const draft = edit?.draft
  const drafted = useMemo(
    () => (draft && saved.data ? draft(saved.data) : null),
    [saved.data, draft]
  )
  // Cameras whose view is set by hand are turned to it.
  const plain = drafted ?? saved.data
  const data3d = useMemo(() => aimedScene(plain), [plain])
  const scene = { data: data3d, isError: saved.isError, error: saved.error }
  const qc = useQueryClient()
  // At explode 0: the explode lifts each level's group in the frame loop
  // (level-explode-3d.tsx), so a slider step rebuilds nothing and leaves
  // the camera's target alone.
  const stackFloors = building?.stack.floors
  const levelMode = building?.mode
  const levels = useMemo(
    () =>
      stackFloors && levelMode
        ? placeLevels(stackFloors, planId, levelMode, 0)
        : [],
    [stackFloors, levelMode, planId]
  )
  const explodeStore = building?.explode ?? null
  // Read once here; every rack and device gets the values as props. The
  // viewer's own switch (View menu) can clear the labels off this screen.
  const { faceplatePortLabels, faceplatePortLabelColor } = useMe()
  const portLabelsShown = usePortLabelsShown()
  // One triangle budget for every model in the room - floor devices first,
  // racked ones nearest first (rack-model-draw) - and one polled LED
  // request for every device drawing a model.
  const [modelBudget] = useState(newModelBudget)
  const rackModelIds = useDrawnModelDevices(modelBudget)
  const sceneTiles = scene.data?.tiles
  const floorModelIds = useMemo(
    () =>
      (sceneTiles ?? []).flatMap((t) => (t.device?.model ? [t.device.id] : [])),
    [sceneTiles]
  )
  const { devices: roomLeds, stacks: roomStacks } = useDeviceLedsPayload(
    useMemo(
      () => [...floorModelIds, ...rackModelIds],
      [floorModelIds, rackModelIds]
    )
  )
  // Switch stacks (stack-scene): their cables are drawn by the stack
  // layer, as the viewer's Stacks choice says - never twice by the room's.
  const [stackScene] = useState(newStackScene)
  const stacksMode = useStacksMode()
  const stackCables = useMemo(() => stackCableIds(roomStacks), [roomStacks])
  const [selection, setSelection] = useState<Sel | null>(null)
  // A click on a port with a stack cable picks that cable (the card,
  // stack-cable-tools).
  const portSel = selection?.kind === "port" ? selection : null
  useEffect(() => {
    if (portSel?.deviceId && portSel.portName)
      stackScene.links.selectPort(portSel.deviceId, portSel.portName)
  }, [stackScene, portSel?.deviceId, portSel?.portName])
  // A right-click on a disk or a PSU: its part's statuses at the pointer.
  const canSetStatus = useCanSetPartStatus()
  const [partMenu, setPartMenu] = useState<PartMarkerAt | null>(null)
  // A right-click on a port or a module bay (photo face or model): the
  // device menus the 3D viewer opens. A write there redraws the room's
  // cables and seated modules from the scene payload.
  const deviceMenus = useDeviceMenus({
    onChanged: () =>
      void qc.invalidateQueries({ queryKey: ["floor-plan-scene"] }),
  })
  const [view] = useState(() => new ViewControl())
  const onDeviceMenu = useCallback<OnDeviceMenu>(
    (dev, target, at) => {
      setPartMenu(null)
      view.claim(deviceMenus.open(dev, target, at))
    },
    [deviceMenus.open, view]
  )
  const openPartMenu = (at: PartMarkerAt) => {
    view.claim(true)
    setPartMenu(at)
  }
  const [cableSel, setCableSel] = useState<string | null>(null)
  // Cable ways (cable-ways-3d): the picked cable lights its way through
  // the racks; a click on one in a rack opens its card like a run's.
  const [waysStore] = useState(() => new CableWayStore())
  const [traceStore] = useState(() => new TraceStore())
  const waysMode = useCableWaysMode()
  const lidsShown = useLidsShown(showCables ? waysMode : "hide")
  useViewKey("l", () => setLidsShown(!lidsShown))
  const pickWayRef = useRef<(id: string) => void>(() => {})
  /** An opened tray: near rail dropped in 3D, contents listed in the HUD. */
  const [traySel, setTraySel] = useState<string | null>(null)
  const flyToRef = useRef<FlyToRequest | null>(null)
  const openingRef = useRef<{ position: Spot; target: Spot } | null>(null)
  // The camera's framing calls (frame a box, fit the whole plan).
  const navRef = useRef<NavApi | null>(null)
  const panelPlace = useRoomActionsPlace()
  view.canWalk = true
  const mouseMode = useCameraMode()
  const walking = useSyncExternalStore(view.subscribe, () => view.walking)
  const walkLegendOpen = useWalkLegend()
  const [walkButton] = useState(() => ({
    start: () => view.startWalk(),
    stop: () => view.stopWalk(),
  }))
  const [walkFrom] = useState(
    () => (at: MenuSpot) => view.startWalk(at.spot.point)
  )
  const sceneWalls = scene.data?.walls
  const scenePlan = scene.data?.plan
  const wallsShown = useMemo(
    () =>
      showWalls && shellMode !== "xray" && scenePlan && sceneWalls
        ? wallSolids(scenePlan, sceneWalls)
        : [],
    [showWalls, shellMode, scenePlan, sceneWalls]
  )
  // An area (a building on a site plan) or a wall clicked: a navigation
  // target only - F or a double-click frames it.
  const [structSel, setStructSel] = useState<{
    kind: "area" | "wall"
    id: string
  } | null>(null)
  // Focus (F): the selected rack/device stays lit, the rest of the room
  // ghosts. Session state, deliberately not persisted - it is a look, not a
  // preference.
  const [focusOn, setFocusOn] = useState(false)
  // Placed devices whose 3D model is over the room's triangle budget and
  // draws as its bounding box.
  const [tooDetailed, setTooDetailed] = useState<string[]>([])
  // Isolation: only these tile ids render (zone click or "Isolate row").
  const [isolation, setIsolation] = useState<{
    label: string
    ids: Set<string>
  } | null>(null)
  // Another floor: what was picked, isolated or focused belongs to the last.
  const [onPlan, setOnPlan] = useState(planId)
  if (onPlan !== planId) {
    setOnPlan(planId)
    setSelection(null)
    setIsolation(null)
    setTraySel(null)
    setStructSel(null)
    setFocusOn(false)
  }
  // Which face the camera last framed for the selected rack - the HUD's
  // front↔rear flip toggles it.
  const [viewSide, setViewSide] = useState<"front" | "rear">("front")
  // Per-area raised-floor lifts (click an area's edge skirt) - the global
  // "Lift raised floor" toggle and x-ray still lift everything.
  const [liftedIds, setLiftedIds] = useState<Set<string>>(new Set())
  // The cabinet under the pointer, for its card - kept out of this
  // component's state so a hover never re-renders the room.
  const [hoverStore] = useState(createHoverStore)
  // Readable's summary plates: the one hovered and the one opened.
  const [summaryStore] = useState(createSummaryStore)
  // The plan's own text and the Readable plates share one collision pass.
  const [textBus] = useState(createPlanTextBus)
  const dark = useTheme().theme === "dark"
  const textShow = useMemo<PlanTextShow>(
    () => ({
      labels: showPlanLabels,
      areaNames: showAreaNames,
      zoneNames: showZoneLabels,
      // Rows are named under Callouts: Auto, as on the 2D plan.
      rowNames: readableCallouts,
      readable: readableNames,
    }),
    [
      showPlanLabels,
      showAreaNames,
      showZoneLabels,
      readableCallouts,
      readableNames,
    ]
  )
  const sceneData = scene.data
  // Touching raised floors of one depth and colour are one pad.
  const raisedPads = useMemo(
    () => raisedRegions((sceneData?.raised_floors ?? []).map(sceneRaised)),
    [sceneData?.raised_floors]
  )
  // The see-through ones. X-ray lifts them all - the plenum is half the point.
  const liftedPads = useMemo(
    () =>
      raisedPads.filter(
        (rg) =>
          floorPeek ||
          shellMode === "xray" ||
          rg.rows.some((r) => liftedIds.has(r.id))
      ),
    [raisedPads, floorPeek, shellMode, liftedIds]
  )
  // The racks a tray can stand on: a hidden one carries no posts.
  const trayRacks = useMemo(
    () =>
      (sceneData?.tiles ?? []).filter(
        (t) =>
          t.rack &&
          !hiddenTileIds?.has(t.id) &&
          (!isolation || isolation.ids.has(t.id))
      ),
    [sceneData?.tiles, hiddenTileIds, isolation]
  )
  const activeTexts = useMemo(
    () =>
      sceneData
        ? planTexts({
            scene: {
              ...sceneData,
              tiles: sceneData.tiles.filter((t) => !hiddenTileIds?.has(t.id)),
            },
            areas,
            labels,
            show: textShow,
            dark,
          })
        : [],
    [sceneData, hiddenTileIds, areas, labels, textShow, dark]
  )
  // The same for a device inside an open cabinet, keyed tile/device.
  const [deviceHover] = useState(createHoverStore)
  const hoverCabinetDevice = useCallback(
    (tileId: string, deviceId: string, on: boolean) =>
      deviceHover.set(deviceHoverKey(tileId, deviceId), on),
    [deviceHover]
  )
  // And for a port on one of those devices' photos.
  const [portHover] = useState(createHoverStore)
  const hoverCabinetPort = useCallback(
    (tileId: string, deviceId: string, marker: ImagePortMarker, on: boolean) =>
      portHover.set(
        portHoverKey({
          tileId,
          deviceId,
          marker: marker.name,
          kind: marker.kind,
        }),
        on
      ),
    [portHover]
  )
  // Cabinet doors standing open, by tile. Opening one is what fetches its
  // insides, so a room never loads the contents of a shut cabinet.
  const [openDoors, setOpenDoors] = useState<ReadonlySet<string>>(
    () => new Set()
  )
  const toggleDoor = (tileId: string) =>
    setOpenDoors((prev) => {
      const next = new Set(prev)
      if (next.has(tileId)) next.delete(tileId)
      else next.add(tileId)
      return next
    })
  // invalidate() bridge for HUD-triggered camera moves: DOM buttons live
  // outside the <Canvas>, and with frameloop="demand" a bare flyToRef
  // mutation would sit unnoticed until something else rendered a frame.
  const invalidateRef = useRef<(() => void) | null>(null)
  // Where the room's drawn cords start their cables (cord-ends).
  const [cordEnds] = useState(() => new CordEndStore())
  const waysBase = useMemo<CableWaysScene>(
    () => ({
      store: waysStore,
      cords: cordEnds,
      trace: traceStore,
      onPick: (id) => pickWayRef.current(id),
    }),
    [waysStore, cordEnds, traceStore]
  )
  const rq = roomQuality(
    quality,
    scene.data?.tiles.filter((t) => t.rack && !hiddenTileIds?.has(t.id)).length
  )
  useEffect(() => shareRoomQuality(rq), [rq])
  const natural = useCableShapeChoice(rq).value === "natural"
  const waysScene = useNaturalWays(waysBase, natural && showCables)
  usePortCable({
    ways: waysScene,
    rack: scene.data?.tiles.find((t) => t.id === portSel?.tileId)?.rack ?? null,
    port: portSel,
    hidden: waysMode === "hide",
    all: showCables,
    portsFirst: useDrawnPluggables() === "ghost",
  })
  // Where the racks' ways leave them: the room's runs carry on from there.
  const wayExits = useMemo(
    () => (scene.data ? roomWayExits(scene.data) : null),
    [scene.data]
  )
  const cabinetEntries = useCabinetEntries(planId, scene.data, cableScale)
  const wayCableIds = useMemo(
    () =>
      new Set(
        (scene.data?.tiles ?? []).flatMap((t) =>
          (t.rack?.ways ?? []).map((w) => w.cable_id)
        )
      ),
    [scene.data]
  )
  const wayPicked =
    waysMode !== "hide" && cableSel != null && wayCableIds.has(cableSel)
  useEffect(() => {
    waysStore.select(cableSel ?? traceCableId ?? null)
  }, [waysStore, cableSel, traceCableId])
  pickWayRef.current = (id: string) => {
    setSelection(null)
    setStructSel(null)
    setTraySel(null)
    setCableSel(id)
    onOpenCable?.(id)
  }

  // ── Cable building ─────────────────────────────────────────────────────────
  // `connecting` holds the resolved A end while the user picks the far end in
  // 3D; `modal` opens the cable creator (pre-seeded with A, and B for the
  // pick-both flow). A port marker only carries a template name, so we resolve
  // it to a real termination via /devices/{id}/face-ports/ before cabling.
  const [connecting, setConnecting] = useState<{
    portLabel: string
    a: TerminationInput
    tileId: string
  } | null>(null)
  const [modal, setModal] = useState<{
    initialA: TerminationInput[]
    initialB?: TerminationInput[]
  } | null>(null)
  // Routing choice for the new cable: a same-rack patch stays point-to-point;
  // a cross-rack run can be assigned to ducts (trays) right here.
  const [routing, setRouting] = useState<"p2p" | "trays">("p2p")
  const [routeTrayIds, setRouteTrayIds] = useState<string[]>([])

  // ── Module install / part edit from a marker ──────────────────────────────
  // The same dialogs the 2D faceplate opens, hosted as plain DOM overlays
  // beside the cable modal (never inside the <Canvas>).
  const [installBay, setInstallBay] = useState<{
    deviceId: string
    id: string
    name: string
  } | null>(null)
  const [partEdit, setPartEdit] = useState<{
    deviceId: string
    id: string
    name: string
  } | null>(null)
  // Parts list for the editor - fetched only while it's open, on the Hardware
  // tab's cache key so an edit lands in both places.
  const partInventory = useQuery({
    queryKey: ["device-inventory", partEdit?.deviceId],
    queryFn: () =>
      api<Paginated<InventoryItemRow>>(
        `/api/inventory-items/?device=${partEdit!.deviceId}&page_size=500`
      ),
    enabled: !!partEdit,
  })
  const partItem = partEdit
    ? ((partInventory.data?.results ?? []).find((i) => i.id === partEdit.id) ??
      null)
    : null

  const resolvePort = async (sel: Sel) => {
    if (!sel.deviceId || !sel.portName) return null
    const fp = await qc.fetchQuery({
      queryKey: ["device-face-ports", sel.deviceId],
      queryFn: () => api<FacePorts>(`/api/devices/${sel.deviceId}/face-ports/`),
      staleTime: 30_000,
    })
    const list = sel.portSide
      ? (fp[sel.portSide] ?? [])
      : [...fp.front, ...fp.rear]
    return list.find((p) => p.marker === sel.portName) ?? null
  }

  // From the port HUD: "maker" opens the creator seeded with A only; "3d" arms
  // pick-the-far-end mode.
  const startConnect = async (sel: Sel, path: "maker" | "3d") => {
    const a = await resolvePort(sel)
    if (!a?.id || !a.kind) {
      toast.error("This port isn't defined on the device yet - can't cable it.")
      return
    }
    if (a.connected) {
      toast.error(`${a.name} is already cabled.`)
      return
    }
    const aInput: TerminationInput = { kind: a.kind, id: a.id }
    if (path === "maker") {
      setSelection(null)
      setRouting(scene.data?.trays.length ? "trays" : "p2p")
      setRouteTrayIds([])
      setModal({ initialA: [aInput] })
      return
    }
    setConnecting({ portLabel: a.name, a: aInput, tileId: sel.tileId })
  }

  // The far end was clicked while arming - resolve it and open the creator with
  // both ends seeded.
  const pickFarEnd = async (sel: Sel) => {
    if (!connecting) return
    const b = await resolvePort(sel)
    if (!b?.id || !b.kind) {
      toast.error("This port isn't defined on the device yet - can't cable it.")
      return
    }
    if (b.connected) {
      toast.error(`${b.name} is already cabled.`)
      return
    }
    if (b.id === connecting.a.id) {
      toast.error("Pick a different port for the other end.")
      return
    }
    // Same rack → a point-to-point patch; cross-rack defaults to ducts when
    // the plan has any to route through.
    const sameRack = connecting.tileId === sel.tileId
    setRouting(!sameRack && scene.data?.trays.length ? "trays" : "p2p")
    setRouteTrayIds([])
    setModal({
      initialA: [connecting.a],
      initialB: [{ kind: b.kind, id: b.id }],
    })
    setConnecting(null)
    setSelection(null)
  }

  // Assign the freshly created cable to the chosen ducts (tray M2M is set by
  // ids, so read-modify-write each tray).
  const assignTrays = async (cableId: string) => {
    for (const trayId of routeTrayIds) {
      try {
        const tray = await api<{ cables: { id: string }[] }>(
          `/api/floor-plan-trays/${trayId}/`
        )
        await api(`/api/floor-plan-trays/${trayId}/`, {
          method: "PATCH",
          body: JSON.stringify({
            cable_ids: [...new Set([...tray.cables.map((c) => c.id), cableId])],
          }),
        })
      } catch {
        toast.error(
          "Couldn't assign the cable to a duct - set it on the 2D plan."
        )
        return
      }
    }
  }

  // While arming, a port click is the far end; otherwise it selects normally.
  const handleSelect = (sel: Sel) => {
    if (connecting && sel.kind === "port") {
      void pickFarEnd(sel)
      return
    }
    // The plan's panel of a cable goes with it.
    if (cableSel) onOpenCable?.(null)
    setCableSel(null)
    setStructSel(null)
    if (edit) {
      setTraySel(null)
      setSelection(tileSel(scene.data, sel.tileId))
      edit.onSelect(sel.tileId)
      return
    }
    // A different cabinet resets the flip - you arrive at its front. (Plain
    // sequential setState: the first version nested this inside the
    // setSelection updater, and a state update from inside an updater is a
    // render-phase side effect React is allowed to double-fire.)
    if (selection?.tileId !== sel.tileId) setViewSide("front")
    setSelection(sel)
    if (sel.kind === "device" && sel.deviceId)
      onOpenDevice?.(sel.tileId, sel.deviceId)
  }

  // In Edit the plan's selection is the room's: undo, Escape and the panel
  // change it there.
  const editRef = useRef(edit)
  editRef.current = edit
  const editing = !!edit
  const editSel = edit?.selectedId ?? null
  const sceneRef = useRef(scene.data)
  sceneRef.current = scene.data
  const loaded = !!scene.data
  useEffect(() => {
    if (!editing) return
    setSelection(tileSel(sceneRef.current, editSel))
    if (editSel) {
      setStructSel(null)
      setTraySel(null)
      setCableSel(null)
    }
  }, [editing, editSel, loaded])
  // Entering or leaving Edit starts without the other's cards.
  useEffect(() => {
    setCableSel(null)
    setTraySel(null)
    setStructSel(null)
    setConnecting(null)
    if (!editing) setSelection(null)
  }, [editing])
  const structId = traySel ?? structSel?.id ?? null
  const structKind = traySel ? "tray" : (structSel?.kind ?? null)
  useEffect(() => {
    editRef.current?.onStructure(
      structId && structKind ? { kind: structKind, id: structId } : null
    )
  }, [editing, structId, structKind])

  // A massing tile's popover lives on the plan: it closes whenever the
  // selection moves off that tile, however it moved.
  const onOpenTileRef = useRef(onOpenTile)
  onOpenTileRef.current = onOpenTile
  const selTileId = selection?.kind === "tile" ? selection.tileId : null
  const hadTile = useRef(false)
  useEffect(() => {
    if (selTileId) hadTile.current = true
    else if (hadTile.current) {
      hadTile.current = false
      if (!editRef.current) onOpenTileRef.current?.(null)
    }
  }, [selTileId])

  const links = stackScene.links
  const marked =
    !!selection ||
    !!structSel ||
    !!cableSel ||
    !!traySel ||
    !!traceCableId ||
    !!links.selected
  view.card = !!selection || !!cableSel || !!traySel
  /** Everything marked in the room let go; whether anything was. */
  const clearMarks = () => {
    setSelection(null)
    setStructSel(null)
    setTraySel(null)
    setCableSel(null)
    links.clear()
    // Its panel goes with it.
    if (marked) onOpenCable?.(null)
    return marked
  }
  useEscapeLadder(
    {
      first: () => {
        if (connecting) setConnecting(null)
        return !!connecting
      },
      clear: () => {
        if (!clearMarks()) return false
        setFocusOn(false)
        return true
      },
      widen: () => {
        if (view.walking) {
          view.stopWalk()
          return true
        }
        if (!focusOn && !isolation) return false
        setFocusOn(false)
        setIsolation(null)
        return true
      },
    },
    view,
    marked
  )

  // F on a rack, cabinet or device toggles focus, flying to its front on
  // the way in; on an area or wall it frames it.
  useEffect(() => {
    const flyTo = (vp: {
      target: [number, number, number]
      position: [number, number, number]
    }) => {
      flyToRef.current = {
        target: new THREE.Vector3(...vp.target),
        position: new THREE.Vector3(...vp.position),
      }
      invalidateRef.current?.()
    }
    const frame = (box: FocusBox | null) => {
      if (box) navRef.current?.frame(box.min, box.max)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return
      if (isEditableTarget(e.target)) return
      const d = scene.data
      if (e.key === "f" || e.key === "F") {
        if (selection) {
          const t = d?.tiles.find((x) => x.id === selection.tileId)
          const height = t?.rack
            ? rackFootprintM(t.rack).height
            : t?.cabinet
              ? cabinetBoxM(t.cabinet).height
              : t?.device
                ? (floorDeviceBoxM(t.device)?.h ?? 0.5)
                : null
          const hung = d && t ? hungView(d, t) : null
          if (!focusOn && hung) flyTo(hung)
          else if (!focusOn && d && t && height != null) {
            setViewSide("front")
            flyTo(rackViewpoint(d.plan, t, height, "front"))
          }
          setFocusOn((v) => !v)
        } else if (structSel && d) {
          if (structSel.kind === "area") {
            const a = areas.find((x) => x.id === structSel.id)
            frame(a ? areaBox(d.plan, a) : null)
          } else {
            const w = d.walls?.find((x) => x.id === structSel.id)
            frame(w ? wallBox(d.plan, w) : null)
          }
        }
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [selection, structSel, focusOn, scene.data, areas])

  // A rack table row clicked under the room: select that rack and fly to
  // its front - the double-click's framing - once the room has loaded.
  const focusedRef = useRef(0)
  useEffect(() => {
    const d = scene.data
    if (!focusRack || !d || focusedRef.current === focusRack.n) return
    const t = d.tiles.find((x) => x.id === focusRack.tileId)
    if (!t?.rack) return
    focusedRef.current = focusRack.n
    setCableSel(null)
    setTraySel(null)
    setSelection({ kind: "rack", tileId: t.id })
    setViewSide("front")
    const vp = rackViewpoint(d.plan, t, rackFootprintM(t.rack).height, "front")
    flyToRef.current = {
      target: new THREE.Vector3(...vp.target),
      position: new THREE.Vector3(...vp.position),
    }
    // A prop change, demand frameloop: kick a frame so the rig moves.
    invalidateRef.current?.()
  }, [focusRack, scene.data])

  // Find or the plan's panels: fly to a cable's run or a tile. The cable
  // paths are the plan's own query, so this waits for them.
  const focusPaths = useCablePaths(planId)
  const focusTargetRef = useRef(0)
  useEffect(() => {
    const d = scene.data
    if (!focusTarget || !d || focusTargetRef.current === focusTarget.n) return
    if (focusTarget.kind === "cable") {
      const cp = focusPaths.data?.cables.find((c) => c.id === focusTarget.id)
      if (!cp) return
      focusTargetRef.current = focusTarget.n
      const box = cableRunBox(d, cp)
      if (box) navRef.current?.frame(box.min, box.max)
      return
    }
    if (focusTarget.kind === "tray") {
      const tray = d.trays.find((x) => x.id === focusTarget.id)
      if (!tray) return
      focusTargetRef.current = focusTarget.n
      setTraySel(tray.id)
      const c = cellM(d.plan)
      const y = trayElevationM(d.plan, tray, d.raised_floors)
      const xs = tray.points.map((p) => p[0] * c)
      const zs = tray.points.map((p) => p[1] * c)
      // Not framed: on arrival there is no camera yet, and this waits for it.
      const [x0, x1] = [Math.min(...xs), Math.max(...xs)]
      const [z0, z1] = [Math.min(...zs), Math.max(...zs)]
      const target = new THREE.Vector3((x0 + x1) / 2, y, (z0 + z1) / 2)
      const far = Math.max(x1 - x0, z1 - z0, 2)
      flyToRef.current = {
        target,
        position: target
          .clone()
          .add(new THREE.Vector3(far * 0.45, far * 0.75, far * 1.2)),
      }
      invalidateRef.current?.()
      return
    }
    // Flown to, not framed: on arrival there is no camera yet.
    const fly = (vp: Viewpoint) => {
      flyToRef.current = {
        target: new THREE.Vector3(...vp.target),
        position: new THREE.Vector3(...vp.position),
      }
      invalidateRef.current?.()
    }
    if (focusTarget.kind === "area") {
      const area = areas.find((x) => x.id === focusTarget.id)
      const box = area ? areaBox(d.plan, area) : null
      if (!box) return
      focusTargetRef.current = focusTarget.n
      fly(boxViewpoint(box.min, box.max))
      return
    }
    const t = d.tiles.find((x) => x.id === focusTarget.id)
    if (!t) return
    focusTargetRef.current = focusTarget.n
    // The panel that opens beside it is about this object: marked here too.
    const deviceId = focusTarget.deviceId ?? t.device?.id
    if (deviceId) setSelection({ kind: "device", tileId: t.id, deviceId })
    else if (t.rack) setSelection({ kind: "rack", tileId: t.id })
    else if (t.cabinet) setSelection({ kind: "cabinet", tileId: t.id })
    // A device in a cabinet is behind its door.
    if (t.cabinet && focusTarget.deviceId)
      setOpenDoors((prev) => new Set(prev).add(t.id))
    if (t.rack) setViewSide("front")
    const racked = t.rack?.devices.find((x) => x.id === focusTarget.deviceId)
    if (t.rack && racked) {
      // Not behind the door: both leaves of a split one.
      const side =
        racked.position == null
          ? stripEnd(racked)
          : racked.face === "rear"
            ? "rear"
            : "front"
      for (const leaf of [0, 1])
        setDoorOpen(doorKey(t.rack.id, side, leaf), true)
    }
    const vp = objectViewpoint(d, t, focusTarget.deviceId)
    if (vp) {
      fly(vp)
      return
    }
    const c = cellM(d.plan)
    const b = poseBounds(tilePose(t))
    fly(boxViewpoint([b.minX * c, 0, b.minY * c], [b.maxX * c, 1, b.maxY * c]))
  }, [focusTarget, scene.data, focusPaths.data, areas])

  // Every near-tier device reports the colours it draws; the HUD legend keys
  // their union (and hides when nothing photo-anchored is in view). Above the
  // WebGL/loading early returns - hook order has to be unconditional.
  const { content: legend, report: onLegend } = useLegendCollector()
  const supported = useMemo(webglSupported, [])
  // Where the operator is looking: the selected rack's centre. Racks between
  // the camera and this point auto-ghost (see RackMesh). Above the early
  // returns - hook order must be unconditional.
  const attention = useMemo<[number, number, number] | null>(() => {
    const d = scene.data
    if (!selection || !d) return null
    const t = d.tiles.find((x) => x.id === selection.tileId)
    const height = t?.rack
      ? rackFootprintM(t.rack).height
      : t?.cabinet
        ? cabinetBoxM(t.cabinet).height
        : null
    if (!t || height == null) return null
    const [ax, az] = cellToWorld(d.plan, t.x + t.w / 2, t.y + t.h / 2)
    return [ax, height / 2, az]
  }, [selection, scene.data])

  const through = useLookThrough(
    scene.data,
    edit ? edit.selectedId : (selection?.tileId ?? null),
    view,
    walking
  )
  const eyes = useMemo(
    () => (scene.data ? cameraEyes(scene.data) : undefined),
    [scene.data]
  )
  const hungTiles = useMemo(
    () =>
      (scene.data?.tiles ?? []).filter(
        (t) =>
          isMounted(t) &&
          !hiddenTileIds?.has(t.id) &&
          (!isolation || isolation.ids.has(t.id))
      ),
    [scene.data, hiddenTileIds, isolation]
  )

  if (!supported) return <NoWebGL />
  if (scene.isError)
    return (
      <div className="p-4">
        <QueryError error={scene.error} />
      </div>
    )
  if (!scene.data) return <Loading />

  const data = scene.data
  const { plan } = data
  const [w, d] = cellToWorld(plan, plan.grid_width, plan.grid_height)
  const rackTiles = data.tiles.filter(
    (t) => t.kind === "rack" && t.rack && !hiddenTileIds?.has(t.id)
  )
  // DIN-rail cabinets: closed boxes at their outer size.
  const cabinetTiles = data.tiles.filter(
    (t) => t.cabinet && !hiddenTileIds?.has(t.id)
  )
  const diag = Math.max(w, d)
  // A building is framed by what stands on the levels on show, as far as
  // they are loaded; a second Fit all takes in the whole grid. Both read the
  // spread as it stands.
  const shownFootprint = (f: FloorPlanFloor) => {
    const s =
      f.id === planId ? data : qc.getQueryData<ScenePayload>(sceneKey(f.id))
    return s ? floorFootprint(s, hiddenTileIds) : null
  }
  const stacked = !!building && levels.length > 1
  const spread = () => explodeStore?.get() ?? 0
  const wholeBounds = () => levelsBounds(levels, gridBox, spread())
  const fitBounds = stacked
    ? () => levelsBounds(levels, shownFootprint, spread()) ?? wholeBounds()
    : planBounds(plan)
  // Where the camera is put first, and what it looks at. In a building once
  // and for all: another level or mode leaves the view where it is.
  const opening = openingRef.current ?? {
    position: stacked
      ? ([w / 2 + 0.55, 1.4, d / 2 + 0.45] as Spot)
      : ([w / 2 + diag * 0.55, diag * 0.6, d + diag * 0.45] as Spot),
    target: [w / 2, 0.8, d / 2] as Spot,
  }
  openingRef.current = stacked ? opening : null
  const activeLevel = levels.find((l) => l.look === "active")
  const roofLevel =
    building?.mode === "upto" && activeLevel
      ? (levels[levels.length - 1] ?? null)
      : null
  const selTile = selection
    ? (rackTiles.find((t) => t.id === selection.tileId) ?? null)
    : null
  const selDevice =
    (selection?.kind === "device" || selection?.kind === "port") && selTile
      ? (selTile.rack!.devices.find((x) => x.id === selection.deviceId) ?? null)
      : null
  // A port mapped onto a floor device's 3D model, selected.
  const selFloorPort =
    selection?.kind === "port" && selection.portSide === "model"
      ? (data.tiles.find((t) => t.id === selection.tileId && t.device) ?? null)
      : null
  // A device standing on the floor, selected.
  const selFloor =
    selection?.kind === "device"
      ? (data.tiles.find((t) => t.id === selection.tileId && t.device) ?? null)
      : null
  const selCabinet =
    selection?.kind === "cabinet"
      ? (cabinetTiles.find((t) => t.id === selection.tileId) ?? null)
      : null
  // The cabinet behind a tile, for the cards of the devices inside it.
  const cabinetOf = (tileId: string) => {
    const t = cabinetTiles.find((x) => x.id === tileId)
    return t?.cabinet
      ? { id: t.cabinet.id, name: t.label || t.cabinet.name }
      : null
  }
  // A device clicked inside an open cabinet: that cabinet. A port on one of
  // its devices' photos the same.
  const selCabinetDevice =
    selection?.kind === "device" ? cabinetOf(selection.tileId) : null
  const selCabinetPort =
    selection?.kind === "port" ? cabinetOf(selection.tileId) : null

  // ── Isolation ──────────────────────────────────────────────────────────
  // Pure client state: a set of tile ids that stay mounted, everything else
  // unmounts (hidden racks can't be raycast, so nothing invisible eats
  // clicks). Zones and the room shell always stay - they are the context.
  // Entry points live on the rack HUD: a first version made zone patches
  // clickable, and every empty-floor click inside a zone isolated instead
  // of deselecting.
  const nonZoneTiles = data.tiles.filter((t) => !t.is_zone)
  const isolateZone = (zone: SceneTile) => {
    const ids = new Set(
      nonZoneTiles.filter((t) => tileStandsIn(t, zone)).map((t) => t.id)
    )
    if (ids.size === 0) {
      toast.info("Nothing stands in that zone yet.")
      return
    }
    setIsolation({
      label: zone.label || zone.type_name || "zone",
      ids,
    })
  }
  // Zones a tile stands in, most specific (smallest) first - powers the
  // HUD's "Isolate zone".
  const zonesAround = (tile: SceneTile | null) =>
    tile
      ? data.tiles
          .filter((z) => z.is_zone && tileStandsIn(tile, z))
          .sort((a, b) => a.w * a.h - b.w * b.h)
      : []
  const zonesForSelected = zonesAround(selTile)
  const zonesForCabinet = zonesAround(selCabinet)
  const isolateRow = (anchor: SceneTile) => {
    // A row is whichever axis the hall actually runs: the alignment
    // (same-y vs same-x) that catches more racks wins.
    // A turned row (free plan) runs along the anchor's own axes.
    const along = rowAxes(anchor)
    const sameY = rackTiles.filter((t) => along(t).sameY).length
    const sameX = rackTiles.filter((t) => along(t).sameX).length
    const ids = new Set(
      nonZoneTiles
        .filter((t) => (sameY >= sameX ? along(t).sameY : along(t).sameX))
        .map((t) => t.id)
    )
    setIsolation({
      label: `${anchor.label || anchor.rack?.name || anchor.cabinet?.name || "rack"} row`,
      ids,
    })
  }
  const shownRacks = isolation
    ? rackTiles.filter((t) => isolation.ids.has(t.id))
    : rackTiles
  const shownCabinets = isolation
    ? cabinetTiles.filter((t) => isolation.ids.has(t.id))
    : cabinetTiles
  // Readable: the names of what the room shows.
  const namedTiles = nonZoneTiles.filter(
    (t) => !hiddenTileIds?.has(t.id) && (!isolation || isolation.ids.has(t.id))
  )

  // A summary's member picked: select it and fly to its front, as F does;
  // anything that is not a rack, cabinet or device is framed.
  const goToTile = (tileId: string) => {
    const t = data.tiles.find((x) => x.id === tileId)
    if (!t) return
    const height = t.rack
      ? rackFootprintM(t.rack).height
      : t.cabinet
        ? cabinetBoxM(t.cabinet).height
        : t.device
          ? (floorDeviceBoxM(t.device)?.h ?? 0.5)
          : null
    if (height == null) {
      frameTiles([tileId])
      return
    }
    setFocusOn(false)
    handleSelect(
      t.rack
        ? { kind: "rack", tileId }
        : t.cabinet
          ? { kind: "cabinet", tileId }
          : { kind: "device", tileId, deviceId: t.device!.id }
    )
    setViewSide("front")
    const vp = hungView(data, t) ?? rackViewpoint(plan, t, height, "front")
    flyToRef.current = {
      target: new THREE.Vector3(...vp.target),
      position: new THREE.Vector3(...vp.position),
    }
    invalidateRef.current?.()
  }
  // Zoom to these: the tiles' boxes, framed together.
  const frameTiles = (ids: readonly string[]) => {
    const want = new Set(ids)
    const ts = data.tiles.filter((t) => want.has(t.id))
    if (!ts.length) return
    const c = cellM(plan)
    const top = (t: SceneTile) =>
      isMounted(t)
        ? mm(t.height_above_floor_mm ?? 0)
        : t.rack
          ? rackFootprintM(t.rack).height
          : t.cabinet
            ? cabinetBoxM(t.cabinet).height
            : t.device
              ? (floorDeviceBoxM(t.device)?.h ?? 0.5)
              : 1
    // The tiles as drawn: a turned tile's corners reach past its rect.
    const bs = ts.map((t) => poseBounds(tilePose(t)))
    navRef.current?.frame(
      [
        Math.min(...bs.map((b) => b.minX)) * c,
        0,
        Math.min(...bs.map((b) => b.minY)) * c,
      ],
      [
        Math.max(...bs.map((b) => b.maxX)) * c,
        Math.max(...ts.map(top)),
        Math.max(...bs.map((b) => b.maxY)) * c,
      ]
    )
    invalidateRef.current?.()
  }

  // HUD front↔rear flip - same viewpoint math as the double-click fly-to.
  const flipView = () => {
    if (!selTile?.rack) return
    const side = viewSide === "front" ? "rear" : "front"
    const { height } = rackFootprintM(selTile.rack)
    const vp = rackViewpoint(plan, selTile, height, side)
    flyToRef.current = {
      target: new THREE.Vector3(vp.target[0], vp.target[1], vp.target[2]),
      position: new THREE.Vector3(
        vp.position[0],
        vp.position[1],
        vp.position[2]
      ),
    }
    setViewSide(side)
    // DOM button, demand frameloop: kick a frame so the rig sees the request.
    invalidateRef.current?.()
  }

  // What the room can do with the selected object: on its card, or in the
  // plan's panel when that shows the same object.
  const inPanel =
    !!panelPlace &&
    selection?.tileId === panelPlace.tileId &&
    (panelPlace.deviceId === null
      ? !selection.deviceId || !!selFloor
      : selection.deviceId === panelPlace.deviceId)
  const isolates = (
    tile: SceneTile,
    zones: ReturnType<typeof zonesAround>
  ) => ({
    onIsolateRow: () => isolateRow(tile),
    onIsolateZone: zones.length > 0 ? () => isolateZone(zones[0]) : undefined,
  })
  const focusAction = {
    focused: focusOn,
    onToggleFocus: () => setFocusOn((v) => !v),
  }
  const actions: HudActionsProps | null =
    selTile && selection?.kind === "rack"
      ? {
          ...focusAction,
          second: {
            label: viewSide === "front" ? "View rear" : "View front",
            onClick: flipView,
          },
          ...isolates(selTile, zonesForSelected),
        }
      : selCabinet
        ? {
            ...focusAction,
            second: {
              label: openDoors.has(selCabinet.id) ? "Close door" : "Open door",
              onClick: () => toggleDoor(selCabinet.id),
            },
            ...isolates(selCabinet, zonesForCabinet),
          }
        : selection?.kind === "device"
          ? focusAction
          : null

  // A click into nothing - or, in a building, on empty floor: that one stops
  // at the floor, or it would reach the level below.
  const clickEmpty = () => {
    clearMarks()
    edit?.onSelect(null)
    setConnecting(null)
    // Focus follows the selection: both end.
    setFocusOn(false)
  }
  const inBuilding = !!building && levels.length > 1 && building.mode !== "only"

  return (
    // data-floor-canvas: a click in the room is the room's to interpret, as
    // on the 2D canvas - the pinned tile popover does not dismiss on it.
    <div className="relative h-full min-h-0 w-full" data-floor-canvas="">
      <Stage
        // Another building opens on its own view.
        key={stacked ? building.stack.id : undefined}
        quality={rq}
        camera={{
          position: opening.position,
          far: diag * 10 + 50,
        }}
        lights={roomLights(w, d, diag)}
        controls={{
          target: opening.target,
          maxDistance: diag * 8 + 20,
          requestRef: flyToRef,
          navRef,
          bounds: fitBounds,
          whole: stacked ? wholeBounds : undefined,
          lowest: stacked ? () => lowestFloor(levels, spread()) : undefined,
          view,
          insetRight: panelInset,
          solids: wallsShown,
        }}
        // Every view setting, the racks' tints among them: a change the
        // demand frameloop doesn't see would leave the old picture.
        stamp={roomStamp({
          levels: building?.mode,
          showWalls,
          showCables,
          showCeiling,
          showAirflow,
          showNames,
          namesScope,
          namesAtEdge,
          showUNumbers,
          floorPeek,
          shellMode,
          quality: rq,
          tints,
          pointed: pointTileIds,
          readableNames,
          readableCallouts,
          planText: [
            showPlanLabels,
            showAreaNames,
            showZoneLabels,
            activeTexts.length,
            cameraViewsStamp(cameraViews),
          ].join(),
        })}
        invalidateRef={invalidateRef}
        onPointerMissed={clickEmpty}
      >
        <RoomContexts
          stacks={stackScene}
          ways={waysScene}
          cablesOff={!showCables}
        >
          <ExplodeDriver store={explodeStore} />
          <Room
            scene={data}
            xray={shellMode === "xray"}
            ceiling={showCeiling}
            drawingFloor={drawingFloor}
            muted={muteBackground}
            slab={!inBuilding}
            onFloor={inBuilding ? clickEmpty : undefined}
            lifted={liftedPads}
          />
          {inBuilding && (
            <>
              <Slab
                scene={data}
                sink
                lifted={liftedPads}
                onClick={clickEmpty}
              />
              <BuildingLevels
                levels={levels}
                explode={explodeStore}
                onGo={building.onGoLevel}
                onEmpty={clickEmpty}
                ghostWalls={showCables}
                muted={muteBackground}
              />
              {roofLevel && roofLevel !== activeLevel && (
                <Roofline placement={roofLevel} explode={explodeStore} />
              )}
              {showCables && (
                <RiserRuns
                  levels={levels}
                  explode={explodeStore}
                  selectedId={cableSel}
                  onSelect={(id) => {
                    setSelection(null)
                    setStructSel(null)
                    setTraySel(null)
                    setCableSel(id)
                    onOpenCable?.(id)
                  }}
                />
              )}
            </>
          )}
          {through.room}
          {cameraViews.length > 0 && !through.on && (
            <CameraFanMeshes plan={plan} views={cameraViews} eyes={eyes} />
          )}
          {edit?.handles &&
            !through.on &&
            !walking &&
            mouseMode === "select" && (
              <Suspense fallback={null}>
                <EditHandles
                  key={edit.handles.tile.id}
                  scene={data}
                  view={view}
                  views={cameraViews}
                  {...edit.handles}
                />
              </Suspense>
            )}
          {areas.map((a) => (
            <AreaFloorMesh
              key={a.id}
              plan={plan}
              area={a}
              selected={structSel?.kind === "area" && structSel.id === a.id}
              onPick={(ids, frame) => {
                // Floor inside an area: what a click into nothing does, and
                // the area (the innermost under the pointer) as the target.
                const hit = smallestArea(areas, ids, plan)
                setSelection(null)
                edit?.onSelect(null)
                setConnecting(null)
                setCableSel(null)
                setTraySel(null)
                setFocusOn(false)
                setStructSel(hit ? { kind: "area", id: hit.id } : null)
                const box = hit && frame ? areaBox(plan, hit) : null
                if (box) navRef.current?.frame(box.min, box.max)
              }}
            />
          ))}
          {walking && (
            <WalkRig
              view={view}
              solids={[
                ...edgeSolids(plan),
                ...(showWalls ? wallSolids(plan, data.walls ?? []) : []),
                ...tileSolids(plan, namedTiles),
              ]}
              walls={showWalls ? wallSolids(plan, data.walls ?? []) : []}
              home={middleOf(plan, tileSolids(plan, namedTiles))}
            />
          )}
          {shownRacks.map((t) => (
            <RackMesh
              key={t.id}
              plan={plan}
              tile={t}
              check={liveState?.tiles[t.id]?.check ?? null}
              tint={tints?.get(t.id) ?? null}
              highlighted={!!pointTileIds?.has(t.id)}
              selection={selection}
              attention={attention}
              showUNumbers={showUNumbers}
              showNames={showNames}
              namesScope={namesScope}
              namesAtEdge={namesAtEdge}
              portLabelSource={portLabelsShown ? faceplatePortLabels : ""}
              portLabelColor={faceplatePortLabelColor}
              showAirflow={showAirflow}
              shellMode={shellMode}
              ghosted={
                (focusOn && !!selection && selection.tileId !== t.id) ||
                !!recedeTileIds?.has(t.id)
              }
              focusDeviceId={
                focusOn && selection?.tileId === t.id
                  ? (selection.deviceId ?? null)
                  : null
              }
              onSelect={handleSelect}
              onLegend={onLegend}
              onDeviceMenu={onDeviceMenu}
              onPortMenu={
                canSetStatus
                  ? (sel, at) =>
                      sel.deviceId &&
                      sel.portName &&
                      openPartMenu({
                        ...at,
                        deviceId: sel.deviceId,
                        marker: sel.portName,
                        side:
                          sel.portSide === "model" ? undefined : sel.portSide,
                      })
                  : undefined
              }
              onFlyTo={(target, position) => {
                flyToRef.current = { target, position }
                setViewSide("front")
              }}
              leds={roomLeds}
              budget={modelBudget}
            />
          ))}
          {shownCabinets.map((t) => (
            <CabinetMesh
              key={t.id}
              plan={plan}
              tile={t}
              check={liveState?.tiles[t.id]?.check ?? null}
              selected={
                selection?.tileId === t.id && selection.kind === "cabinet"
              }
              ghosted={
                (focusOn && !!selection && selection.tileId !== t.id) ||
                !!recedeTileIds?.has(t.id)
              }
              xray={shellMode === "xray"}
              attention={attention}
              doorOpen={openDoors.has(t.id)}
              selectedDeviceId={
                selection?.tileId === t.id &&
                (selection.kind === "device" || selection.kind === "port")
                  ? (selection.deviceId ?? null)
                  : null
              }
              selectedPort={
                selection?.tileId === t.id &&
                selection.kind === "port" &&
                selection.deviceId &&
                selection.portName
                  ? { deviceId: selection.deviceId, marker: selection.portName }
                  : null
              }
              // A hold on a port inside draws amber, as on the rack page.
              markReserved
              portLabelSource={portLabelsShown ? faceplatePortLabels : ""}
              portLabelColor={faceplatePortLabelColor}
              onSelect={handleSelect}
              onHover={hoverStore.set}
              onSelectDevice={(tileId, deviceId) =>
                handleSelect({ kind: "device", tileId, deviceId })
              }
              onHoverDevice={hoverCabinetDevice}
              onSelectPort={(tileId, deviceId, marker) =>
                handleSelect({
                  kind: "port",
                  tileId,
                  deviceId,
                  portName: marker.name,
                  portKind: marker.kind,
                  portSide: "front",
                })
              }
              onSelectModelPort={(tileId, deviceId, pk) =>
                handleSelect({
                  kind: "port",
                  tileId,
                  deviceId,
                  portName: pk.port.marker,
                  portKind: pk.port.kind ?? "interface",
                  portSide: "model",
                })
              }
              onHoverPort={hoverCabinetPort}
              leds={roomLeds}
              budget={modelBudget}
              entries={cabinetEntries?.get(t.id)}
              onDeviceMenu={onDeviceMenu}
              onPortMenu={
                canSetStatus
                  ? (_, deviceId, marker, at) =>
                      openPartMenu({
                        ...at,
                        deviceId,
                        marker: marker.name,
                        side: "front",
                      })
                  : undefined
              }
              onLegend={onLegend}
              onFlyTo={(target, position) => {
                flyToRef.current = { target, position }
                setViewSide("front")
              }}
            />
          ))}
          <TrayBaskets
            plan={plan}
            trays={data.trays}
            areas={data.raised_floors}
            walls={data.walls}
            racks={trayRacks}
            showWalls={showWalls}
            showCeiling={showCeiling}
            selectedId={traySel}
            quality={rq}
            onSelect={(id) => {
              setSelection(null)
              edit?.onSelect(null)
              setStructSel(null)
              setCableSel(null)
              setTraySel((cur) => (cur === id ? null : id))
            }}
          />
          {raisedPads.map((rg) => (
            <RaisedFloorMesh
              key={rg.rows[0].id}
              plan={plan}
              region={rg}
              peek={liftedPads.includes(rg)}
              onToggleLift={(ids) =>
                setLiftedIds((prev) => {
                  const next = new Set(prev)
                  const lifted = ids.some((id) => next.has(id))
                  for (const id of ids)
                    if (lifted) next.delete(id)
                    else next.add(id)
                  return next
                })
              }
            />
          ))}
          {showWalls &&
            (scene.data.walls ?? []).map((wl) => (
              <WallMesh
                key={wl.id}
                plan={plan}
                wall={wl}
                mode={shellMode === "xray" ? "ghost" : "solid"}
                selected={structSel?.kind === "wall" && structSel.id === wl.id}
                onPick={(frame) => {
                  setSelection(null)
                  edit?.onSelect(null)
                  setCableSel(null)
                  setTraySel(null)
                  setFocusOn(false)
                  setStructSel({ kind: "wall", id: wl.id })
                  const box = frame ? wallBox(plan, wl) : null
                  if (box) navRef.current?.frame(box.min, box.max)
                }}
              />
            ))}
          {/* Unlinked / non-rack tiles as ghost massing - a typed tile holds
            its ground before any object is linked ("build in advance"). */}
          {scene.data.tiles
            .filter(
              (t) =>
                !t.is_zone &&
                !t.rack &&
                !t.cabinet &&
                !isPlacedDevice(t) &&
                !isMounted(t) &&
                !hiddenTileIds?.has(t.id) &&
                (!isolation || isolation.ids.has(t.id))
            )
            .map((t) => (
              <TileGhostMesh
                key={`ghost-${t.id}`}
                plan={plan}
                tile={t}
                showName={!readableNames}
                selected={
                  selection?.kind === "tile" && selection.tileId === t.id
                }
                ghosted={
                  (focusOn && !!selection && selection.tileId !== t.id) ||
                  !!recedeTileIds?.has(t.id)
                }
                onSelect={(at) => {
                  handleSelect({ kind: "tile", tileId: t.id })
                  if (!edit) onOpenTile?.(t.id, at)
                }}
              />
            ))}
          {/* What the hanging devices hang by. */}
          <MountsLayer
            scene={data}
            tiles={hungTiles}
            showNames={!readableNames}
            selectedId={selection?.tileId ?? null}
            ghosted={(id) =>
              (focusOn && !!selection && selection.tileId !== id) ||
              !!recedeTileIds?.has(id)
            }
            onSelect={(id, at) => {
              handleSelect({ kind: "tile", tileId: id })
              if (!edit) onOpenTile?.(id, at)
            }}
          />
          {/* Devices placed on the floor: their rack-unit box or 3D model. */}
          <FloorDevicesLayer
            scene={data}
            tiles={data.tiles.filter(
              (t) =>
                isPlacedDevice(t) &&
                !hiddenTileIds?.has(t.id) &&
                (!isolation || isolation.ids.has(t.id))
            )}
            checks={(id) => liveState?.tiles[id]?.check ?? null}
            selection={selection}
            focusTileId={focusOn && selection ? selection.tileId : null}
            recedeTileIds={recedeTileIds}
            showNames={!readableNames}
            onSelect={handleSelect}
            onFlyTo={(target, position) => {
              flyToRef.current = { target, position }
              setViewSide("front")
            }}
            onTooDetailed={setTooDetailed}
            onDeviceMenu={onDeviceMenu}
            leds={roomLeds}
            budget={modelBudget}
          />
          <PlanTextDriver bus={textBus} />
          <PlanTextLayer
            bus={textBus}
            items={activeTexts}
            plan={plan}
            readable={readableNames}
            walls={sceneData?.walls}
          />
          {readableNames && (
            <ReadableNames3D
              textBus={textBus}
              plan={plan}
              tiles={namedTiles}
              icons={readableIcons}
              callouts={readableCallouts}
              pinned={() => [selection?.tileId, hoverStore.get()]}
              summaries={summaryStore}
            />
          )}
          {showCables && (
            <CablesLayer
              planId={planId}
              scene={data}
              xray={shellMode === "xray"}
              scale={cableScale}
              look={cableLook}
              selectedId={cableSel}
              skip={stackCables}
              exits={wayExits}
              entries={cabinetEntries}
              inRacks={waysMode !== "hide"}
              dimOthers={wayPicked}
              onSelect={(id, at) => {
                setSelection(null)
                setStructSel(null)
                // Pressed in a tray: the tray cut through there, to reach the
                // cables in the middle of a bundle.
                setTraySel(
                  at && !edit
                    ? trayAt(plan, data.trays, data.raised_floors, at)
                    : null
                )
                setCableSel(id)
                onOpenCable?.(id)
              }}
            />
          )}
          {!showCables && (
            <CableTrace3D
              planId={planId}
              scene={data}
              scale={cableScale}
              exits={waysMode === "hide" ? null : wayExits}
              entries={cabinetEntries}
            />
          )}
          <WayTraceParts plan={data.plan} tiles={data.tiles} />
          <TraceHighlight />
          <StackCables
            stacks={roomStacks}
            mode={showCables ? stacksMode : "hide"}
          />
        </RoomContexts>
      </Stage>
      {readableNames && (
        <SummaryMembers3D
          store={summaryStore}
          tiles={namedTiles}
          nameOf={sceneTileName}
          selected={selection?.tileId}
          onPick={goToTile}
          onZoom={frameTiles}
        />
      )}
      {actions &&
        inPanel &&
        createPortal(<HudActions {...actions} />, panelPlace.el)}
      {!edit &&
        selTile &&
        selection?.kind === "rack" &&
        actions &&
        !inPanel && (
          <RackHud
            tile={selTile}
            liveState={liveState}
            info={racks?.get(selTile.rack!.id)}
            actions={actions}
          />
        )}
      {!edit && selCabinet && actions && !inPanel && (
        <CabinetHud tile={selCabinet} liveState={liveState} actions={actions} />
      )}
      <CabinetHoverHud
        store={hoverStore}
        tiles={shownCabinets}
        liveState={liveState}
        hidden={!!selection || !!cableSel || !!traySel}
      />
      <CabinetDeviceHoverHud
        store={deviceHover}
        cabinetOf={cabinetOf}
        hidden={!!selection || !!cableSel || !!traySel}
      />
      <CabinetPortHoverHud
        store={portHover}
        cabinetOf={cabinetOf}
        hidden={!!selection || !!cableSel || !!traySel}
        showReserved
      />
      {selCabinetPort &&
        selection?.kind === "port" &&
        selection.deviceId &&
        selection.portName && (
          // The room's port card, its flows and all: a port in a cabinet
          // cables, installs and traces as a racked one does.
          <CabinetPortHud
            cabinet={selCabinetPort}
            port={{
              tileId: selection.tileId,
              deviceId: selection.deviceId,
              marker: selection.portName,
              kind: selection.portKind ?? "",
              side: selection.portSide === "model" ? "model" : "front",
            }}
            planId={planId}
            showReserved
            onConnect={(path) => void startConnect(selection, path)}
            onInstall={(bay) =>
              setInstallBay({ deviceId: selection.deviceId!, ...bay })
            }
            onEditPart={(part) =>
              setPartEdit({ deviceId: selection.deviceId!, ...part })
            }
          />
        )}
      {selCabinetDevice && selection?.deviceId && !onOpenDevice && (
        <CabinetDeviceHud
          cabinet={selCabinetDevice}
          deviceId={selection.deviceId}
          pinned
          focus={{ on: focusOn, onToggle: () => setFocusOn((v) => !v) }}
        />
      )}
      {selFloorPort?.device && selection?.kind === "port" && (
        <PortHud
          planId={planId}
          device={selFloorPort.device}
          position={selFloorPort.label || "Floor"}
          selection={selection}
          onConnect={(path) => void startConnect(selection, path)}
        />
      )}
      {selFloor?.device && !onOpenDevice && (
        <DeviceHud
          tile={selFloor}
          dev={selFloor.device}
          focused={focusOn}
          onToggleFocus={() => setFocusOn((v) => !v)}
        />
      )}
      <StackCableCard store={stackScene.links} className="bottom-3 left-3" />
      <TraceCard store={traceStore} className="bottom-3 left-3" />
      {tooDetailed.length > 0 && (
        <div className="pointer-events-none absolute right-3 bottom-3 max-w-72 rounded-lg border border-border bg-popover/95 px-3 py-2 text-[12px] text-popover-foreground shadow-lg backdrop-blur">
          <Badge variant="warning">Model too detailed</Badge>
          <div className="mt-1 text-muted-foreground">
            {tooDetailed.slice(0, 3).join(", ")}
            {tooDetailed.length > 3 ? ` +${tooDetailed.length - 3}` : ""}
          </div>
        </div>
      )}
      {selTile &&
        selDevice &&
        selection?.kind === "device" &&
        !onOpenDevice && (
          <DeviceHud
            tile={selTile}
            dev={selDevice}
            stack={stackOf(roomLeds, selDevice.id)}
            focused={focusOn}
            onToggleFocus={() => setFocusOn((v) => !v)}
          />
        )}
      {selTile?.rack && selection?.kind === "manager" && selection.deviceId && (
        <ManagerHud
          rack={selTile.rack}
          id={selection.deviceId}
          focused={focusOn}
          onToggleFocus={() => setFocusOn((v) => !v)}
          onPickCable={(id) => pickWayRef.current(id)}
        />
      )}
      {/* Isolation pill - hidden racks must read as "isolated", never as
          "my racks vanished". */}
      {isolation && (
        <div
          className={`absolute ${connecting ? "bottom-16" : "bottom-4"} left-1/2 flex -translate-x-1/2 items-center gap-2 rounded-full border border-border bg-popover/95 px-3 py-1.5 text-[12px] text-popover-foreground shadow-lg backdrop-blur`}
        >
          <span>
            Isolated: <span className="font-medium">{isolation.label}</span> ·{" "}
            <span className="num">{isolation.ids.size}</span> tile
            {isolation.ids.size === 1 ? "" : "s"}
          </span>
          <Button
            size="sm"
            variant="ghost"
            className="h-6 px-2"
            onClick={() => setIsolation(null)}
          >
            Show all · Esc
          </Button>
        </div>
      )}
      {selTile && selDevice && selection?.kind === "port" && (
        <PortHud
          planId={planId}
          device={selDevice}
          position={rackPortPosition(selTile, selDevice)}
          selection={selection}
          onConnect={(path) => void startConnect(selection, path)}
          onInstall={(bay) => setInstallBay({ deviceId: selDevice.id, ...bay })}
          onEditPart={(part) =>
            setPartEdit({ deviceId: selDevice.id, ...part })
          }
        />
      )}
      {cableSel && !onOpenCable && (
        <CableHud planId={planId} cableId={cableSel} />
      )}
      <WalkOverlay />
      <ViewMenu view={view} plan onWalk={walkFrom}>
        <PartMarkerMenu menu={partMenu} onClose={() => setPartMenu(null)} />
        {deviceMenus.menus}
      </ViewMenu>
      {traySel && !edit && (
        <TrayHud
          planId={planId}
          tray={data.trays.find((t) => t.id === traySel) ?? null}
          onPickCable={(id) => {
            setCableSel(id)
            onOpenCable?.(id)
          }}
          chosen={cableSel}
          onOpenLanes={onOpenLanes}
          onClose={() => setTraySel(null)}
        />
      )}
      {/* Arming banner while the user picks the far end in 3D. */}
      {connecting && (
        <div className="absolute bottom-4 left-1/2 flex -translate-x-1/2 items-center gap-3 rounded-lg border border-amber-500/40 bg-popover/95 px-3 py-2 text-[12px] text-popover-foreground shadow-lg backdrop-blur">
          <span className="h-2.5 w-2.5 shrink-0 animate-pulse rounded-sm bg-amber-400" />
          <span>
            Click the other port to connect from{" "}
            <span className="font-mono font-semibold">
              {connecting.portLabel}
            </span>
          </span>
          <Button
            size="sm"
            variant="ghost"
            className="h-6 px-2"
            onClick={() => setConnecting(null)}
          >
            Cancel
          </Button>
        </div>
      )}
      {/* Cable creator - seeded with the picked end(s); on save we just close
          and stay in the room view (occupancy + paths re-fetch). */}
      <Dialog open={!!modal} onOpenChange={(o) => !o && setModal(null)}>
        <DialogContent size="xl" className="max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Connect cable</DialogTitle>
          </DialogHeader>
          {modal && (
            <>
              {/* Routing - point-to-point (same-rack patch) or through the
                  plan's ducts, chosen up-front like an installer would. */}
              <div className="grid gap-1.5 rounded-md border border-border p-2.5">
                <span className="text-[10px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
                  Routing
                </span>
                <RadioGroup
                  value={routing}
                  onValueChange={(v) => setRouting(v as typeof routing)}
                >
                  <div className="flex items-center gap-2 text-[13px]">
                    <RadioGroupItem value="p2p" id="cable-routing-p2p" />
                    <label htmlFor="cable-routing-p2p">
                      Point-to-point
                      <span className="text-muted-foreground">
                        {" "}
                        - patch inside the rack / straight run
                      </span>
                    </label>
                  </div>
                  <div className="flex items-center gap-2 text-[13px]">
                    <RadioGroupItem value="trays" id="cable-routing-trays" />
                    <label htmlFor="cable-routing-trays">
                      Through ducts
                      <span className="text-muted-foreground">
                        {" "}
                        - ride the plan's cable trays
                      </span>
                    </label>
                  </div>
                </RadioGroup>
                {routing === "trays" &&
                  (scene.data && scene.data.trays.length > 0 ? (
                    <div className="grid max-h-28 gap-0.5 overflow-y-auto rounded border border-border p-1">
                      {scene.data.trays.map((tr) => (
                        <label
                          key={tr.id}
                          className="flex items-center gap-2 rounded px-1.5 py-1 text-[12px] hover:bg-muted/60"
                        >
                          <Checkbox
                            checked={routeTrayIds.includes(tr.id)}
                            onCheckedChange={(v) =>
                              setRouteTrayIds((cur) =>
                                v
                                  ? [...cur, tr.id]
                                  : cur.filter((x) => x !== tr.id)
                              )
                            }
                          />
                          <span className="min-w-0 flex-1 truncate">
                            {tr.name}
                          </span>
                          <span className="shrink-0 text-[10px] text-muted-foreground">
                            {tr.level}
                          </span>
                        </label>
                      ))}
                    </div>
                  ) : (
                    <p className="text-[11px] text-muted-foreground">
                      No ducts on this plan yet - draw trays in the 2D Cables
                      mode first.
                    </p>
                  ))}
              </div>
              <CableForm
                initialA={modal.initialA}
                initialB={modal.initialB}
                onSaved={(saved) => {
                  setModal(null)
                  // Port markers refresh via CableForm's own face-ports
                  // invalidation; the room's drawn runs are ours to re-ask.
                  const finish = () => {
                    qc.invalidateQueries({
                      queryKey: ["floor-plan-cable-paths", planId],
                    })
                  }
                  if (routing === "trays" && routeTrayIds.length) {
                    void assignTrays(saved.id).then(finish)
                  } else {
                    finish()
                  }
                }}
                onCancel={() => setModal(null)}
              />
            </>
          )}
        </DialogContent>
      </Dialog>
      {/* Module install / part editor for marker clicks - the same dialogs the
          2D faceplate opens (shared writes, toasts, and invalidations), so the
          clicked marker re-reads its occupancy/status on save. */}
      {installBay && (
        <InstallModuleDialog
          deviceId={installBay.deviceId}
          bay={installBay}
          onOpenChange={(o) => {
            if (!o) setInstallBay(null)
          }}
        />
      )}
      {partEdit && partInventory.isSuccess && (
        <InventoryItemDialog
          deviceId={partEdit.deviceId}
          item={partItem}
          initialName={partEdit.name}
          siblings={partInventory.data.results}
          open
          onOpenChange={(o) => {
            if (!o) setPartEdit(null)
          }}
        />
      )}
      {/* The SAME key the 2D faceplate uses, keyed to what the near-tier
          devices actually draw - so it's absent until a photo panel with real
          ports is in view, and then explains only those colours - in the maps'
          legend frame. The overlay toggles live in the route's View popover. */}
      <div className="absolute top-3 right-3 flex flex-col items-end gap-2 group-has-[[data-map-panel]]/plan:right-[21.5rem]">
        <div className="flex items-center gap-2">
          {through.button}
          <CameraModeToggle
            className="bg-popover/95"
            tipSide="bottom"
            walk={walkButton}
          />
        </div>
        <BarIconButton
          label="Fit all"
          shortcut="0"
          tipSide="left"
          className="bg-popover/95 dark:bg-popover/95"
          onClick={() => {
            navRef.current?.fitAll()
          }}
        >
          <Scan />
        </BarIconButton>
        {walking ? (
          <LegendFrame
            open={walkLegendOpen}
            onOpenChange={setWalkLegend}
            className="w-fit"
          >
            <WalkControls />
            {!legendIsEmpty(legend) && (
              <FaceplateLegend observed content={legend} />
            )}
          </LegendFrame>
        ) : (
          !legendIsEmpty(legend) && (
            <LegendFrame storageKey="floorplan:3d-legend" className="w-fit">
              <FaceplateLegend observed content={legend} />
            </LegendFrame>
          )
        )}
      </div>
      {through.hud}
    </div>
  )
}

/**
 * Overlay card for a cable clicked in the cables layer - identity, both ends
 * (device:port, each a jump-off), length, and the run trace.
 */
/**
 * An opened tray: what actually rides through it. Clicking a tray in the room
 * is the natural "show me this duct's contents" gesture, and without this the
 * basket was scenery - you could see runs pass through but never ask which.
 */
function TrayHud({
  planId,
  tray,
  chosen,
  onPickCable,
  onOpenLanes,
  onClose,
}: {
  planId: string
  /** The cable that is chosen in the room. */
  chosen: string | null
  tray: SceneTray | null
  onOpenLanes?: (trayId: string) => void
  onPickCable: (cableId: string) => void
  onClose: () => void
}) {
  const paths = useCablePaths(planId)
  const carried = (paths.data?.cables ?? []).filter((c) =>
    tray ? c.tray_ids.includes(tray.id) : false
  )
  if (!tray) return null
  return (
    <div
      className={cn(
        BESIDE_LEVELS,
        "absolute top-3 w-96 rounded-lg border border-border bg-popover/95 p-3 text-popover-foreground shadow-lg backdrop-blur"
      )}
    >
      <div className="flex items-center gap-2">
        {tray.color && (
          <span
            className="h-2.5 w-2.5 shrink-0 rounded-sm"
            style={{ backgroundColor: tray.color }}
          />
        )}
        <span className="min-w-0 flex-1 text-[13px] font-semibold break-words">
          <Link to="/cable-trays/$id" params={{ id: tray.id }} className="link">
            {tray.name || "Cable tray"}
          </Link>
        </span>
        <span className="shrink-0 rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
          {carried.length} {carried.length === 1 ? "cable" : "cables"}
        </span>
      </div>
      {carried.length > 0 && (
        <div className="mt-2">
          <TrayCut
            tray={tray.id}
            name={tray.name || "Cable tray"}
            chosen={chosen}
            onPress={onPickCable}
          />
        </div>
      )}
      <div className="mt-2 grid max-h-40 gap-0.5 overflow-y-auto text-[12px]">
        {carried.length === 0 ? (
          <span className="text-muted-foreground">
            Nothing routed through this tray yet - a cable follows it once its
            routing names it.
          </span>
        ) : (
          carried.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => onPickCable(c.id)}
              className={cn(
                "flex items-center gap-2 rounded px-1 py-0.5 text-left hover:bg-muted/60",
                c.id === chosen && "bg-muted"
              )}
            >
              {c.color && (
                <span
                  className="h-2 w-2 shrink-0 rounded-full"
                  style={{ backgroundColor: c.color }}
                />
              )}
              <span className="min-w-0 flex-1 font-mono break-words">
                {c.label || c.type || "Cable"}
              </span>
            </button>
          ))
        )}
      </div>
      <div className="mt-2 flex gap-2">
        {onOpenLanes && (
          <Button
            size="sm"
            variant="outline"
            className="h-7 flex-1"
            onClick={() => onOpenLanes(tray.id)}
          >
            Lanes
          </Button>
        )}
        <Button
          size="sm"
          variant="outline"
          className="h-7 flex-1"
          onClick={onClose}
        >
          Close tray
        </Button>
      </div>
    </div>
  )
}

function CableHud({ planId, cableId }: { planId: string; cableId: string }) {
  const cable = useQuery({
    queryKey: ["cable", cableId],
    queryFn: () => api<Cable>(`/api/cables/${cableId}/`),
    staleTime: 30_000,
  })
  const c = cable.data
  // What this run is set to FOLLOW. Without it the room showed a cable
  // ignoring an obvious tray with no way to tell whether that was the routing
  // or a bug - the answer is almost always "it's point-to-point".
  const scene = useScene(planId)
  const paths = useCablePaths(planId)
  const path = paths.data?.cables.find((p) => p.id === cableId)
  const followed = (path?.tray_ids ?? [])
    .map((id) => scene.data?.trays.find((t) => t.id === id))
    .filter((t): t is SceneTray => Boolean(t))
  // An end with no port marker on its device type is drawn at the panel's
  // centre; say so here rather than let the run look mis-routed.
  const anchored =
    scene.data && path ? cableEndsAnchored(scene.data, path) : null
  const unanchored = anchored
    ? !anchored[0] && !anchored[1]
      ? "Both ends have"
      : !anchored[0]
        ? "The A end has"
        : !anchored[1]
          ? "The B end has"
          : null
    : null
  const side = (label: string, terms: Cable["a_terminations"]) => (
    <div className="grid gap-0.5">
      <span className="text-[10px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
        {label}
      </span>
      {terms.length === 0 && (
        <span className="text-muted-foreground">unterminated</span>
      )}
      {terms.map((t) => (
        <Link
          key={t.id}
          to="/devices/$id"
          params={{ id: t.device.id }}
          className="link min-w-0 font-mono break-words text-foreground"
        >
          {t.device.name}
          <span className="text-muted-foreground">:</span>
          {t.name}
        </Link>
      ))}
    </div>
  )
  return (
    <div
      className={cn(
        BESIDE_LEVELS,
        "absolute top-3 w-72 rounded-lg border border-border bg-popover/95 p-3 text-popover-foreground shadow-lg backdrop-blur"
      )}
    >
      {!c ? (
        <Loading className="min-h-16" />
      ) : (
        <>
          <div className="flex items-center gap-2">
            {c.color && (
              <span
                className="h-2.5 w-2.5 shrink-0 rounded-full"
                style={{ backgroundColor: c.color }}
              />
            )}
            <span className="min-w-0 flex-1 font-mono text-[13px] font-semibold break-words">
              {c.label || `Cable #${c.numid ?? ""}`}
            </span>
            {c.type_display && (
              <span className="shrink-0 rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
                {c.type_display}
              </span>
            )}
          </div>
          <div className="mt-2 grid gap-2 text-[12px]">
            {side("A side", c.a_terminations)}
            {side("B side", c.b_terminations)}
            {unanchored && (
              <span className="text-[11px] text-muted-foreground">
                {unanchored} no port marker on the device type, so the run is
                drawn at the panel centre.
              </span>
            )}
            <div className="grid gap-0.5">
              <span className="text-[10px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
                Routing
              </span>
              {followed.length === 0 ? (
                <span className="text-muted-foreground">
                  Point-to-point - follows no tray
                </span>
              ) : (
                <span className="break-words">
                  {followed.map((t) => t.name || "tray").join(" → ")}
                </span>
              )}
            </div>
            {c.length && (
              <span className="num text-[11px] text-muted-foreground">
                {c.length} {c.length_unit}
              </span>
            )}
          </div>
          <div className="mt-2 flex gap-1.5">
            <OpenLink to="/cables/$id" params={{ id: c.id }} className="flex-1">
              Open cable
            </OpenLink>
            <BarButton asChild className="flex-1">
              <Link
                to="/floorplans/$id"
                params={{ id: planId }}
                search={{ viz: "3d" as const, trace: c.id }}
              >
                Trace run
              </Link>
            </BarButton>
          </div>
        </>
      )}
    </div>
  )
}

/** What the cameras' fans look like, for the frame stamp: a moved camera
 * or wall changes it. */
function cameraViewsStamp(views: readonly CameraView[]): string {
  return views
    .map((v) => {
      const p = v.polygon[Math.floor(v.polygon.length / 2)] ?? [0, 0]
      const eye = v.cone?.lens.eye.map((x) => x.toFixed(3)).join() ?? ""
      return `${eye}${v.id}:${v.polygon.length}:${v.color}:${p[0].toFixed(3)},${p[1].toFixed(3)}`
    })
    .join(";")
}

/** The room's shared stores inside the canvas: its cords' ends
 * (cord-ends) and its switch stacks (stack-scene). */
function RoomContexts({
  stacks,
  ways,
  cablesOff,
  children,
}: {
  stacks: StackScene
  ways: CableWaysScene
  cablesOff: boolean
  children: ReactNode
}) {
  return (
    <StackSceneContext.Provider value={stacks}>
      <CablesOffContext.Provider value={cablesOff}>
        <CableStores ways={ways} fade={ways.loops != null}>
          {children}
        </CableStores>
      </CablesOffContext.Provider>
    </StackSceneContext.Provider>
  )
}
