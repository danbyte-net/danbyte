import type { BuildingMaterialRef } from "@/lib/api"
import type {
  CabinetHole,
  CameraDoc,
  ImagePortMarker,
  ImagePorts,
  ModelBay,
  ModelEmptyMode,
  ModelPortsDoc,
  RackReach,
} from "@/lib/api"
import {
  normalizePortName,
  OPENING_MM,
  PANEL_MM,
  renderTemplateName,
} from "@/lib/faceplate-geometry"

import {
  earPlateM,
  faceplateOffsetM,
  isOwnSize,
  isReversed,
} from "@/lib/rack-mount"
import type { RackMountInfo } from "@/lib/rack-mount"

import type { Mounting } from "../floorplan/mounting"
import { raisedContains } from "../floorplan/raised-floor-shape"
import { nearestSegment } from "../floorplan/structure"
import type { SceneLook } from "./rack-kit-math"
import type { ManagerPart } from "./rack-managers"
import type { ScenePathway, SceneCord, SceneWay } from "./way-geometry"
import {
  planAngleToRotY,
  poseContains,
  poseLocal,
  tilePose,
} from "../floorplan/tile-pose"

/**
 * World-space conventions for the 3D room view.
 *
 * Units are METRES (three.js default), Y is up. The floor plan's grid maps
 * cell coordinates → metres via the plan's `cell_mm`; rack/device dimensions
 * come from the same mm constants the 2D elevation and faceplates use, so a
 * rack renders at exactly the proportions its elevation shows.
 */

// ─── Scene payload (GET /api/floor-plans/{id}/scene/) ────────────────────────

export interface SceneDevice {
  id: string
  name: string
  /** Lowest occupied U - null for side-mounted 0U strips. */
  position: number | null
  /** Stack member number; `{position}` in a marker name renders to it. */
  vc_position?: number | null
  /** Port labels on this device's quads: inherit / on / off. */
  port_labels?: "" | "on" | "off"
  face: "" | "front" | "rear"
  rack_side: "" | "left" | "right"
  /** Zero-U side mounting (vertical PDU strips); ""/absent = racked. */
  mount?: "" | "side_left" | "side_right"
  mount_offset_mm?: number | null
  /** A side-mounted strip's ports as its model has them:
   * `[x, y, z, nx, ny, nz, w, h]`, metres in the model's own frame. */
  strip_ports?: Record<string, number[]>
  /** The kind of each of those that is no outlet or inlet (its network
   * port, a sensor port). */
  strip_kinds?: Record<string, string>
  mount_span_u?: number | null
  u_height: number
  rack_width: "full" | "half"
  is_full_depth: boolean
  /** Ears and the faceplate's offset from the ear plane (api.rack_mount;
   * lib/rack-mount.ts). Optional for older cached payloads. */
  rack_mount?: RackMountInfo
  /** Its measured body size (mm): the device's own, else its type's; null
   * where not recorded. Optional for older cached payloads. Earless gear
   * stands in its units at this size (`shelfSizeM`). */
  width_mm?: number | null
  height_mm?: number | null
  depth_mm?: number | null
  role_color: string
  role_name: string
  device_type: string
  status: { name: string; color: string } | null
  primary_ip: string | null
  serial_number: string
  front_image: string | null
  rear_image: string | null
  has_faceplate: boolean
  /** Photo-anchored port markers (per device type), or null. */
  image_ports: ImagePorts | null
  /** Effective airflow (device override, else type default). Optional so
   * older cached payloads stay type-valid; "" = unknown. */
  airflow?: string
  /** The device's REAL power port / outlet names - what synthetic port quads
   * are laid out from when a component has no photo marker. Optional so older
   * cached payloads stay type-valid. */
  power_ports?: string[]
  power_outlets?: string[]
  /** Phase leg (A/B/C, "" unset) per power port/outlet name - the vertical PDU
   * strip tints each outlet cell by it. Optional for old cached payloads. */
  power_legs?: Record<string, string>
  /** Which redundant feed powers this PDU: "primary" | "redundant" | "". The
   * whole strip tints by it - the A/B story - when no per-outlet leg is set. */
  power_feed_type?: string
  /** The 3D model a racked device draws in its slot (its own, else its
   * type's), null when it has none. Optional for older cached payloads;
   * a floor device's is required (SceneFloorDevice). */
  model?: SceneModel | null
}

export interface SceneRack {
  id: string
  name: string
  u_height: number
  starting_unit: number
  desc_units: boolean
  width: number
  outer_width_mm: number | null
  outer_depth_mm: number | null
  /** How far its cable managers stand past its width, seen from its front
   * (absent in older cached payloads). */
  reach_mm?: RackReach | null
  /** What it is built as (api.rack_look); absent in older cached
   * payloads, which draw the legacy cabinet (rack-kit-math LEGACY_LOOK). */
  look?: SceneLook
  devices: SceneDevice[]
  /** Its shown pathways with their places, and the stored cable ways
   * through it (api.scene_geo; absent in older cached payloads). */
  pathways?: ScenePathway[]
  ways?: SceneWay[]
  /** Its horizontal managers' parts by id; a room's racks share the room's
   * (rack-managers shareManagers). */
  managers?: Record<string, ManagerPart>
  /** The cables between two of its ports (only a rack's own 3D view). */
  cords?: SceneCord[]
}

/** A DIN-rail cabinet on a tile: the room draws its enclosure, closed, at
 * its outer size, with its cable holes. The server fills an unrecorded
 * size - the plate plus 50 mm, 200 mm deep. */
export interface SceneCabinet {
  id: string
  name: string
  outer_width_mm: number
  outer_height_mm: number
  outer_depth_mm: number
  device_count: number
  /** Optional so older cached payloads stay valid. */
  holes?: CabinetHole[]
}

export interface SceneTile {
  id: string
  x: number
  y: number
  w: number
  h: number
  orientation: number
  status: string
  label: string
  kind: "rack" | "cabinet" | "device" | "other"
  color: string
  /** The resolved icon: the device's own or its type's, the tile's type,
   * then the role; "" takes the default by kind. Optional for older
   * cached payloads. */
  icon?: string
  is_zone: boolean
  /** A camera: its type or role has a field of view. Optional for older
   * cached payloads. */
  has_fov?: boolean
  rack: SceneRack | null
  /** The linked cabinet. Optional so older cached payloads stay valid. */
  cabinet?: SceneCabinet | null
  /** The linked device's name - labels device tiles like the 2D canvas does
   * (tile label wins, then this). */
  device_name?: string
  /** Linked to an object the reader may not view: a plain box named
   * Hidden, no rack or cabinet. */
  hidden?: boolean
  /** The tile type's / role's name - labels unlinked planning tiles. */
  type_name?: string
  /** Zone tiles of a perforated type draw as grate floor in 3D. Optional so
   * older cached payloads stay type-valid. */
  perforated?: boolean
  /** The linked device when it stands straight on the floor (not in a rack
   * or cabinet) and the reader may view it: drawn as its rack-unit box or
   * its uploaded 3D model. Optional for older cached payloads. */
  device?: SceneFloorDevice | null
  /** A riser, and the risers it reaches on other floors the reader may
   * view (by hand, or at the same place of an aligned floor plan). */
  riser?: boolean
  riser_to?: { id: string; floor_plan: string }[]
  /** How it hangs (floorplan/mounting.ts, mount-pose.ts); absent or
   * "floor" stands. */
  mount?: Mounting["mount"]
  mount_height_mm?: number | null
  mount_drop_mm?: number | null
  mount_tray?: string | null
  mount_side?: Mounting["mount_side"]
  mount_tilt?: number
  /** The aim of its joints (camera-pose.ts); null is the model's rest. */
  aim_pan?: number | null
  aim_tilt?: number | null
  aim_roll?: number | null
  /** A view set by hand (hand-view.ts). */
  fov_deg?: number | null
  fov_distance?: number | null
  fov_direction?: number | null
  fov_ptz?: boolean
  /** Worked out by the server from the mounting; null on the floor. */
  height_above_floor_mm?: number | null
}

/** A tile's name as the room writes it: its label, else what it links
 * to, else its type. */
export function sceneTileName(t: SceneTile): string {
  return (
    t.label ||
    t.rack?.name ||
    t.cabinet?.name ||
    t.device_name ||
    t.type_name ||
    ""
  )
}

/** An uploaded 3D model as the room draws it (api.model_3d.effective). */
export interface SceneModel {
  url: string
  /** The far-distance copy, drawn from afar; null = none. */
  far_url?: string | null
  /** Whose model it is: the device's own, or its type's. */
  source: "device" | "type"
  fit: "auto" | "native"
  up: "y" | "z"
  front: "+z" | "-z" | "+x" | "-x"
  /** Danbyte generated it from the type's components (#544). */
  generated?: boolean
  /** The device's module bays when the model names bays: what to pose at
   * each `bay:` node (lib/model-assembly). */
  bays?: ModelBay[]
  empty_mode?: ModelEmptyMode
}

/** A device placed on the floor: the racked shape plus the type's body
 * size and the model drawn for it. */
export interface SceneFloorDevice extends SceneDevice {
  width_mm: number | null
  height_mm: number | null
  depth_mm: number | null
  model: SceneModel | null
  /** The ports mapped onto that model (lib/model-ports). Optional for
   * older cached payloads. */
  model_ports?: ModelPortsDoc | null
  /** Its lenses and joints (api.cameras); null when it has none. */
  camera?: CameraDoc | null
}

export interface SceneTray {
  id: string
  name: string
  kind: string
  color: string
  level: "overhead" | "underfloor" | "floor"
  elevation_mm: number | null
  points: [number, number][]
  /** The cables in it the reader may view. */
  cable_count: number
  /** The others, which it names nothing of. */
  hidden_cable_count?: number
  /** Inside, where recorded. */
  width_mm?: number | null
  side_height_mm?: number | null
  /** With lanes: they and its cables from the left side and up from the
   * floor, seen from the end its run starts at. */
  laid?: {
    /** Drawn against the way its run goes. */
    reversed: boolean
    lanes: {
      id: string
      name: string
      x_mm: number
      width_mm: number
      divider: boolean
      too_full: boolean
    }[]
    places: Record<string, [number, number]>
    bundles: [number, number, number][]
  } | null
}

export interface SceneRaisedFloor {
  id: string
  /** The whole cells it covers. */
  x: number
  y: number
  w: number
  h: number
  /** A polygon outline in cell units; absent or empty: the rectangle. */
  points?: [number, number][]
  plenum_mm: number
  label: string
  color: string
}

/** A scene raised floor in the editor's shape (width/height), for the
 * shared outline helpers. */
export function sceneRaised(a: SceneRaisedFloor) {
  return {
    ...a,
    width: a.w,
    height: a.h,
  }
}

export interface SceneWallOpening {
  seg: number
  from: number
  to: number
  height_mm: number | null
}

export interface SceneWall {
  id: string
  label: string
  points: [number, number][]
  /** null = full height (the plan's ceiling). */
  height_mm: number | null
  /** Its own or its material's; null = WALL_THICKNESS_M. */
  thickness_mm?: number | null
  /** Its own, else the plan's. */
  material?: BuildingMaterialRef | null
  color: string
  openings: SceneWallOpening[]
  /** An outer wall: the building's slab follows these. */
  exterior?: boolean
}

export interface ScenePayload {
  plan: {
    id: string
    name: string
    grid_width: number
    grid_height: number
    cell_mm: number
    ceiling_mm: number
    ceiling_material?: BuildingMaterialRef | null
    ceiling_color?: string
    ceiling_thickness_mm?: number | null
    background_image: string | null
    background_opacity: number
    /** The floor layer is shown (false: the room draws no picture or CAD
     * drawing on its floor). */
    background_shown?: boolean
    /** The base map, on the ground level (or a floor that is no level)
     * only; null elsewhere. */
    base_map?: string | null
    map_opacity?: number
    /** The base map's kind: "map" (street, muted with the background) or
     * "sat" (satellite, never muted). */
    basemap?: string | null
    /** Building levels: the floor's elevation (set, else computed on an
     * aligned floor plan; null otherwise), slab and align offset. */
    elevation_mm?: number | null
    slab_mm?: number
    align_dx?: number
    align_dy?: number
    align_rot?: number
  }
  /** The parts its racks' horizontal cable managers are, each once. */
  managers?: Record<string, ManagerPart>
  tiles: SceneTile[]
  trays: SceneTray[]
  /** Raised-floor rectangles; optional so older cached payloads stay valid. */
  raised_floors?: SceneRaisedFloor[]
  /** Wall polylines with door openings; optional for the same reason. */
  walls?: SceneWall[]
  as_of: string
}

// ─── Physical constants (metres) ─────────────────────────────────────────────

/** Rack plinth/base under U1 - visual, matches typical cabinet bases. */
export const RACK_BASE_M = 0.1

/** A kit-built rack's reference fit (api.rack_kits.kit_fit), or null: a
 * rack without a kit, or one imported before Danbyte read it. */
export function rackKitFit(rack: Pick<SceneRack, "look">) {
  return rack.look?.kit?.fit ?? null
}

/** Height of unit 1's bottom above the floor (m): the kit's, so gear
 * stands on its posts, else RACK_BASE_M. */
export function rackBaseM(rack: Pick<SceneRack, "look">): number {
  const fit = rackKitFit(rack)
  return fit ? mm(fit.u1_mm) : RACK_BASE_M
}

/** The frame above the top unit (m): the kit's, else RACK_CAP_M. */
export function rackCapM(rack: Pick<SceneRack, "look">): number {
  const fit = rackKitFit(rack)
  return fit ? mm(fit.cap_mm) : RACK_CAP_M
}
/** Frame added around the rail opening when outer width isn't recorded. */
export const RACK_FRAME_MM = 150
/** Render default when a rack has no recorded outer depth. */
export const RACK_DEPTH_DEFAULT_M = 1.0
/** Tray cross-section. Drawn as a wire basket (tray-basket.ts), so the runs
 * it carries are VISIBLE inside it. (v1 was one solid box, which swallowed
 * every cable riding through it.) */
export const TRAY_W_M = 0.2
export const TRAY_H_M = 0.08
/** The basket floor's thickness: cables ride on top of it. */
export const TRAY_RAIL_T_M = 0.008
/** Derived tray elevation offsets (mm) when elevation_mm is blank.
 * UNDERFLOOR_MM is the FALLBACK plenum - a raised-floor area under the run
 * overrides it (api/pathfinding.py's DEFAULT_PLENUM_MM is the same 300). */
export const OVERHEAD_DROP_MM = 300
export const UNDERFLOOR_MM = -300

/**
 * Draw order for the room's see-through pieces. three.js sorts transparent
 * objects by depth every frame, so overlapping ghosts and cabinet glass
 * reshuffled as the camera moved - the flicker that shows up when flipping
 * between solid, cutaway and x-ray. A fixed order makes the stack
 * deterministic: ghosts first, glass over them.
 */
export const TRANSPARENT_ORDER = { ghost: 1, glass: 2 } as const

export const mm = (v: number) => v / 1000

/** One grid cell in metres. */
export const cellM = (plan: Pick<ScenePayload["plan"], "cell_mm">) =>
  mm(plan.cell_mm)

/** Grid cell coords (cells) → world metres. X east, Z south (grid y). */
export function cellToWorld(
  plan: Pick<ScenePayload["plan"], "cell_mm">,
  x: number,
  y: number
): [number, number] {
  const c = cellM(plan)
  return [x * c, y * c]
}

/**
 * Where a tile stands in the room - the 3D twin of the 2D canvas's tile
 * transform (floorplan/tile-pose.ts), so the two can never disagree.
 *
 * - `footprint`: the stored rectangle (m), drawn axis-aligned and turned by
 *   `residualRotY` - for symmetric boxes (zones, planning ghosts).
 * - `local`: the size facing 0° (width along the front, depth front to back),
 *   turned by `rotY` (the whole facing) - for anything with a front.
 *
 * Both turn about the tile's centre, as the canvas does.
 */
export function tileWorldPose(
  plan: Pick<ScenePayload["plan"], "cell_mm">,
  tile: Pick<SceneTile, "x" | "y" | "w" | "h" | "orientation">
): {
  centre: [number, number]
  footprint: { w: number; d: number }
  local: { w: number; d: number }
  rotY: number
  residualRotY: number
} {
  const p = tilePose(tile)
  const c = cellM(plan)
  return {
    centre: cellToWorld(plan, p.cx, p.cy),
    footprint: { w: p.w * c, d: p.h * c },
    local: { w: p.local.w * c, d: p.local.h * c },
    rotY: planAngleToRotY(p.orientation),
    residualRotY: planAngleToRotY(p.residual),
  }
}

type TileRect = Pick<SceneTile, "x" | "y" | "w" | "h" | "orientation">

/** Whether a tile stands in a zone: their rectangles overlap on a plan
 * where neither is turned; else the tile's centre lies on the zone as drawn
 * (a turned aisle's bounding box would swallow the neighbouring rows). */
export function tileStandsIn(t: TileRect, zone: TileRect): boolean {
  const tp = tilePose(t)
  const zp = tilePose(zone)
  if (!tp.residual && !zp.residual)
    return (
      t.x < zone.x + zone.w &&
      zone.x < t.x + t.w &&
      t.y < zone.y + zone.h &&
      zone.y < t.y + t.h
    )
  return poseContains(zp, [tp.cx, tp.cy])
}

/** Which of the anchor's two lines a tile stands on: the same row (`sameY`,
 * along the anchor's stored width) or column (`sameX`). On a turned free
 * plan the lines run along the anchor's own turned axes. */
export function rowAxes(
  anchor: TileRect
): (t: TileRect) => { sameX: boolean; sameY: boolean } {
  const ap = tilePose(anchor)
  return (t) => {
    const tp = tilePose(t)
    if (!ap.residual && !tp.residual)
      return { sameX: t.x === anchor.x, sameY: t.y === anchor.y }
    const [lx, ly] = poseLocal(ap, [tp.cx, tp.cy])
    const tol = 0.25
    return { sameX: Math.abs(lx) < tol, sameY: Math.abs(ly) < tol }
  }
}

/** The plenum depth (mm, positive) under a tray run: the deepest raised-floor
 * area any of its points sits in, else the 300 fallback - the twin of
 * api/pathfinding.py's underfloor_plenum_mm, so 3D depth and route-length
 * drops can't disagree. */
export function underfloorMM(
  areas: SceneRaisedFloor[] | undefined,
  points: [number, number][]
): number {
  let best = 0
  for (const [px, py] of points) {
    for (const a of areas ?? []) {
      if (a.plenum_mm > best && raisedContains(sceneRaised(a), [px, py]))
        best = a.plenum_mm
    }
  }
  return best || -UNDERFLOOR_MM
}

/** A tray's width and height between its side wires' middles (m). Its floor
 * lies half a usual section under its elevation at any height, so that joined
 * trays share one floor. */
export function trayBoxM(
  tray: Pick<SceneTray, "width_mm" | "side_height_mm" | "laid">
): { w: number; h: number } {
  const own = (size: number | null | undefined, usual: number) =>
    size || tray.laid ? mm(size || usual * 1000) + TRAY_RAIL_T_M : usual
  return {
    w: own(tray.width_mm, TRAY_W_M),
    h: own(tray.side_height_mm, TRAY_H_M),
  }
}

/** A tray's resolved elevation (m) from its level when not set explicitly.
 * Omit `areas` and underfloor derives the historical −300. */
export function trayElevationM(
  plan: Pick<ScenePayload["plan"], "ceiling_mm">,
  tray: Pick<SceneTray, "elevation_mm" | "level" | "points">,
  areas?: SceneRaisedFloor[]
): number {
  if (tray.elevation_mm != null) return mm(tray.elevation_mm)
  if (tray.level === "underfloor") return -mm(underfloorMM(areas, tray.points))
  if (tray.level === "floor") return 0
  return mm(plan.ceiling_mm - OVERHEAD_DROP_MM)
}

/** How far from a tray's middle, and under and over its floor, a cable
 * still lies in it (m). */
const IN_TRAY_M = { side: 0.4, under: 0.1, over: 0.45 }

/** The tray that the point lies in, the nearest of them, or null. */
export function trayAt(
  plan: Pick<ScenePayload["plan"], "ceiling_mm" | "cell_mm">,
  trays: readonly SceneTray[],
  areas: SceneRaisedFloor[] | undefined,
  [x, y, z]: readonly [number, number, number]
): string | null {
  const cell = mm(plan.cell_mm)
  let best: { id: string; off: number } | null = null
  for (const t of trays) {
    const up = y - trayElevationM(plan, t, areas)
    if (up < -IN_TRAY_M.under || up > IN_TRAY_M.over) continue
    const near = nearestSegment(t.points, [x / cell, z / cell])
    if (!near) continue
    const off = near.dist * cell
    const side = t.width_mm ? mm(t.width_mm) / 2 + 0.05 : IN_TRAY_M.side
    if (off <= side && (!best || off < best.off)) best = { id: t.id, off }
  }
  return best?.id ?? null
}

/** Top panel thickness. Shared with the rack shell so the cabinet's height
 * and the cap that closes it can never disagree. */
export const RACK_CAP_M = 0.03

/** Cabinet outer footprint (m) - recorded, or derived like the docs promise. */
/** The rail opening (19" = 483 mm) in metres - where the gear's edge is,
 * which is where a lead is dressed, not the cabinet's outer wall. */
export function rackOpeningM(rack: SceneRack): number {
  return mm(OPENING_MM[rack.width] ?? PANEL_MM.opening)
}

export function rackFootprintM(rack: SceneRack): {
  width: number
  depth: number
  height: number
} {
  const opening = OPENING_MM[rack.width] ?? PANEL_MM.opening
  const width = mm(rack.outer_width_mm ?? opening + RACK_FRAME_MM)
  const depth =
    rack.outer_depth_mm != null ? mm(rack.outer_depth_mm) : RACK_DEPTH_DEFAULT_M
  // The cap sits ABOVE the rail space, not in it. Without this term the U
  // space filled the whole cabinet and the 30 mm top panel was drawn inside
  // the highest U - burying two thirds of whatever was installed there. A real
  // 42U cabinet is taller than 42U of rail, for exactly this reason.
  const height =
    mm(rack.u_height * PANEL_MM.uPitch) + rackBaseM(rack) + rackCapM(rack)
  return { width, depth, height }
}

/** A cabinet's enclosure in metres: as wide as its outer width across the
 * tile's front, as deep as its outer depth front to back, standing its outer
 * height. Sizes the server left out fall back the way it fills them - the
 * box never collapses to nothing. */
export function cabinetBoxM(cabinet: SceneCabinet): {
  width: number
  depth: number
  height: number
} {
  const size = (v: number | null | undefined, fallback: number) =>
    mm(v != null && v > 0 ? v : fallback)
  return {
    width: size(cabinet.outer_width_mm, 600),
    depth: size(cabinet.outer_depth_mm, 200),
    height: size(cabinet.outer_height_mm, 800),
  }
}

/** The twelve edges of a box standing on the floor (y 0…h), centred on x
 * and z, as 24 points - pairs for a segments line, which is how a cabinet's
 * outline is drawn. */
export function boxEdgesM(
  width: number,
  height: number,
  depth: number
): [number, number, number][] {
  const x = width / 2
  const z = depth / 2
  const corners: [number, number][] = [
    [-x, -z],
    [x, -z],
    [x, z],
    [-x, z],
  ]
  const out: [number, number, number][] = []
  corners.forEach(([cx, cz], i) => {
    const [nx, nz] = corners[(i + 1) % 4]
    out.push([cx, 0, cz], [nx, 0, nz]) // floor ring
    out.push([cx, height, cz], [nx, height, nz]) // top ring
    out.push([cx, 0, cz], [cx, height, cz]) // upright
  })
  return out
}

/** 0U gear racked at a position is non-rack-format (a desktop appliance on a
 * shelf, not a 19″ unit). Zero height would render a degenerate plane, so it
 * draws as a smaller centred box: sub-1U tall, well under rack width/depth -
 * honest about "sits in the rack" vs "fills the rack". */
export const APPLIANCE_H_U = 0.8
export const APPLIANCE_W_FRAC = 0.4
export const APPLIANCE_D_FRAC = 0.35

/**
 * A device's vertical placement inside its rack: bottom Y (m above the rack
 * base plate) + its height (m). Mirrors the 2D elevation's unit math exactly:
 * `position` is the device's lowest-numbered unit; with default (ascending)
 * numbering units count bottom-up, with `desc_units` they count top-down.
 */
export function deviceYM(
  rack: SceneRack,
  dev: SceneDevice
): { y: number; h: number } {
  const pitch = mm(PANEL_MM.uPitch)
  // Side-mounted strips never reach this math (they render via
  // sideStripBoxM); the fallback keeps the function total for TypeScript.
  const position = dev.position ?? rack.starting_unit
  // A 0U appliance still occupies its position's slot (the 2D elevation's
  // Math.max(1, …) clamp), it just renders shorter than the slot.
  const units = Math.max(dev.u_height, 1)
  const slotFromBottom = rack.desc_units
    ? rack.u_height - (position - rack.starting_unit) - units
    : position - rack.starting_unit
  return {
    y: rackBaseM(rack) + slotFromBottom * pitch,
    h: (dev.u_height > 0 ? dev.u_height : APPLIANCE_H_U) * pitch,
  }
}

/** How far in from the front and rear planes the rails sit, as a share
 * of the depth - where racked gear stood before rack Looks. */
export const RAIL_INSET_FRAC = 0.45

/**
 * The rack's mounting rail planes (z, m; the front plane on −Z): the front
 * rail as far in as ever, the rear one `rail_depth_mm` behind it (else as
 * far in from the rear). A 2-post frame has one rail, mid-depth. A rack
 * without a Look (an older cached scene) is the legacy cabinet. A rack
 * built from a kit has its front rail where the kit's posts stand
 * (`fit.rail_inset_mm` behind the front), a 2-post its only one there.
 * Posts that were moved stand `rail_front_mm` behind the rack's front.
 */
export function rackRailPlanesM(
  depthM: number,
  look:
    | (Pick<SceneLook, "frame" | "rail_depth_mm" | "rail_front_mm"> & {
        kit?: SceneLook["kit"]
      })
    | null
    | undefined
): { front: number; rear: number } {
  const half = depthM / 2
  const fit = look?.kit?.fit
  const inset = fit
    ? Math.min(mm(fit.rail_inset_mm), half)
    : half - depthM * RAIL_INSET_FRAC
  const own = look?.rail_front_mm
  const twoPost = look?.frame === "2-post"
  const front =
    own != null
      ? -half + Math.min(mm(own), depthM)
      : twoPost && !fit
        ? 0
        : -half + inset
  if (twoPost) return { front, rear: front }
  if (look?.rail_depth_mm != null)
    return { front, rear: Math.min(half, front + mm(look.rail_depth_mm)) }
  return { front, rear: Math.max(front, half - inset) }
}

/**
 * Where a racked device's front stands (z, m, rack frame): `aheadM` in
 * front of its rail - the front rail, or for rear-mounted gear (turned
 * round) the rear rail, ahead then meaning toward the rear (+Z).
 */
export function rackFrontZM(
  rack: Pick<SceneRack, "look">,
  dev: Pick<SceneDevice, "face">,
  rackDepthM: number,
  aheadM: number
): number {
  const rails = rackRailPlanesM(rackDepthM, rack.look)
  return dev.face === "rear" ? rails.rear + aheadM : rails.front - aheadM
}

/**
 * The real body of earless gear standing in rack units - a desktop router
 * or firewall on a shelf - from its recorded size (m): each of `w`, `h`,
 * `d` where recorded, no wider than the rail opening, no taller than its
 * units, no deeper than the rack - and of a case held by loose brackets.
 * Null for gear with ears (it spans the
 * rack face), a 0U appliance, or without a recorded width or height: that
 * gear fills its slot as before. Drawn at this size, centred across the
 * rack, standing on its lowest unit.
 */
export function shelfSizeM(
  rack: Pick<SceneRack, "width">,
  dev: Pick<
    SceneDevice,
    "u_height" | "rack_mount" | "width_mm" | "height_mm" | "depth_mm"
  >,
  rackDepthM?: number
): { w?: number; h?: number; d?: number } | null {
  if (dev.u_height <= 0 || !isOwnSize(dev.rack_mount)) return null
  if (!dev.width_mm && !dev.height_mm) return null
  const openM = mm(OPENING_MM[rack.width] ?? PANEL_MM.opening)
  const slotH = mm(dev.u_height * PANEL_MM.uPitch)
  const out: { w?: number; h?: number; d?: number } = {}
  if (dev.width_mm) out.w = Math.min(mm(dev.width_mm), openM)
  if (dev.height_mm) out.h = Math.min(mm(dev.height_mm), slotH)
  if (dev.depth_mm)
    out.d =
      rackDepthM != null
        ? Math.min(mm(dev.depth_mm), rackDepthM)
        : mm(dev.depth_mm)
  return out
}

/**
 * A racked device's box geometry, local to its rack group - THE single source
 * for the 3D device box (DeviceMesh renders from it; the cables layer anchors
 * runs to it). All values in metres.
 */
export function deviceBoxM(
  rack: SceneRack,
  dev: SceneDevice,
  // Gear is sized to the rail opening, not the cabinet, so the outer width is
  // no longer read here - kept in the signature so every caller stays
  // uniform (rack, dev, width, depth).
  _rackWidthM: number,
  rackDepthM: number
): {
  y: number
  h: number
  dx: number
  dz: number
  dw: number
  dd: number
  boxH: number
  mountedRear: boolean
} {
  const { y, h: slotH } = deviceYM(rack, dev)
  const appliance = dev.u_height <= 0
  // Gear is sized to the 19" RAIL OPENING (a fixed 450 mm), NOT the cabinet
  // width. That is what makes a wider cabinet show zero-U side bays: the extra
  // outer width beyond the opening is empty channel where PDUs and cabling
  // live, exactly as a real rack elevation reads. Sizing devices to the
  // cabinet made them grow with it and swallow the bay every time.
  const openM = mm(OPENING_MM[rack.width] ?? PANEL_MM.opening)
  const slotW = appliance
    ? openM * APPLIANCE_W_FRAC
    : dev.rack_width === "half"
      ? openM * 0.48
      : openM * 0.98
  const dx =
    dev.rack_side === "left"
      ? -openM * 0.25
      : dev.rack_side === "right"
        ? openM * 0.25
        : 0
  // Earless gear with a recorded size: that size, on its lowest unit.
  const shelf = shelfSizeM(rack, dev, rackDepthM)
  const dw = shelf?.w ?? slotW
  const h = shelf?.h ?? slotH
  const dd =
    shelf?.d ??
    (appliance
      ? rackDepthM * APPLIANCE_D_FRAC
      : dev.is_full_depth
        ? rackDepthM * 0.9
        : rackDepthM * 0.45)
  // Its faceplate stands on the rail plane, out by its ears' offset and
  // the ears' plate (lib/rack-mount; an earless device's faceplate is on
  // the rail). A reversed device is turned round in its U: its rear face
  // stands there, its faceplate toward the other aisle - `mountedRear`
  // says which way its own front looks (+Z), the rail it is on is `face`.
  const onRear = dev.face === "rear"
  const mountedRear = onRear !== isReversed(dev.rack_mount)
  const front = rackFrontZM(
    rack,
    dev,
    rackDepthM,
    faceplateOffsetM(dev.rack_mount) + earPlateM(dev.rack_mount)
  )
  const dz = onRear ? front - dd / 2 : front + dd / 2
  return {
    y,
    h,
    dx,
    dz,
    dw,
    dd,
    boxH: shelf?.h ?? h * 0.94,
    mountedRear,
  }
}

/**
 * A photo-port marker's position local to the RACK group (metres) - the same
 * spot DeviceMesh draws the quad: on the exposed face plane, a hair off the
 * box. Feed through the rack's world transform for a scene position.
 */
export function portLocalM(
  box: ReturnType<typeof deviceBoxM>,
  m: { x: number; y: number },
  /** Which of the device's own panels the marker is on (image_ports front vs
   * rear). Defaults to the front panel - the faceplate. Which SIDE of the
   * rack that panel faces depends on the mounting: a front-mounted server's
   * rear panel faces the hot aisle (+Z), but a REAR-mounted box is turned
   * around, so its rear panel faces the cold aisle (−Z). Keying the ±Z pick
   * off the panel alone put every rear-mounted device's ports on the wrong
   * side of the cabinet.
   */
  onRear = false
): [number, number, number] {
  const mx = (m.x - 0.5) * box.dw
  const my = (0.5 - m.y) * box.boxH
  // Rack-space side this panel faces: +Z (rear aisle) when panel and mounting
  // disagree, −Z when they agree - truth table of the two flips.
  const plusZ = onRear !== box.mountedRear
  // The −Z face is drawn via a π turn about Y (mirrors X); +Z is unturned.
  return plusZ
    ? [box.dx + mx, box.y + box.h / 2 + my, box.dz + box.dd / 2 + 0.004]
    : [box.dx - mx, box.y + box.h / 2 + my, box.dz - box.dd / 2 - 0.004]
}

// ─── Synthetic port markers ──────────────────────────────────────────────────

/** Row placement for synthesized quads, in the marker's fraction coordinates
 * (x right, y down from the panel's top-left; centres). */
const SYNTH_ROW_Y = 0.8
const SYNTH_H = 0.28
const SYNTH_MARGIN = 0.04
const SYNTH_MAX_W = 0.06

/** Numeric-aware, locale-stable ordering: "PSU 2" before "PSU 10". */
const byPortName = (a: string, b: string) =>
  a.localeCompare(b, "en", { numeric: true, sensitivity: "base" }) ||
  a.localeCompare(b, "en")

/**
 * Deterministic markers for power components that have NO photo marker: a
 * small row of quads along the bottom edge of the device's REAR panel (where
 * inlets physically live), ordered by name - power ports first, then outlets.
 *
 * Marker-shaped on purpose. DeviceMesh renders these through the exact same
 * quad path as photo markers, and the cable layer anchors runs through the
 * same `portLocalM` - ONE layout, so what you can click and where a cable
 * lands can never disagree. Before this, a power port whose name matched no
 * photo marker anchored its cable in the middle of the face and could not be
 * clicked to start a connection at all.
 *
 * Ports already covered by a photo marker (matched via the shared
 * `normalizePortName`, template names rendered first) are skipped, so gear
 * with a marked-up rear photo keeps exactly its photographed anchors.
 */
export function syntheticPortMarkers(dev: SceneDevice): ImagePortMarker[] {
  const ports = dev.power_ports ?? []
  const outlets = dev.power_outlets ?? []
  if (ports.length + outlets.length === 0) return []
  const claimed = new Set<string>()
  for (const panel of ["front", "rear"] as const)
    for (const mk of dev.image_ports?.[panel] ?? [])
      claimed.add(normalizePortName(renderTemplateName(mk.name, null)))
  const unmarked = (names: string[], kind: string) =>
    names
      .filter((n) => !claimed.has(normalizePortName(n)))
      .sort(byPortName)
      .map((name) => ({ name, kind }))
  const entries = [
    ...unmarked(ports, "power-port"),
    ...unmarked(outlets, "power-outlet"),
  ]
  const n = entries.length
  if (n === 0) return []
  const slot = (1 - 2 * SYNTH_MARGIN) / n
  const w = Math.min(SYNTH_MAX_W, slot * 0.8)
  return entries.map((e, i) => ({
    ...e,
    x: SYNTH_MARGIN + slot * (i + 0.5),
    y: SYNTH_ROW_Y,
    w,
    h: SYNTH_H,
  }))
}

// ─── Airflow glyphs ──────────────────────────────────────────────────────────

export interface AirflowGlyph {
  kind: "intake" | "exhaust"
  /** Cone centre, local to the rack group (m). */
  pos: [number, number, number]
  /** Unit flow direction the cone points along. */
  dir: [number, number, number]
  /** Multiplier on the unit cone, sized to the DEVICE. Fixed-size cones were
   * 50 mm across on a 42 mm-tall 1U box - bigger than the gear they annotated,
   * and up close they sat over the faceplate and hid the ports. */
  scale: number
}

/** Cone size as a fraction of the device's box height, and the floor/ceiling
 * that keeps a 0U strip's cue visible and a 10U chassis's cue sane. */
const GLYPH_H_FRAC = 0.2
const GLYPH_MIN_M = 0.012
const GLYPH_MAX_M = 0.024

/** Unit-cone height the scale multiplies (keep in step with the geometry in
 * airflow-glyphs.tsx, which builds a cone of exactly this height). */
export const GLYPH_UNIT_H_M = 0.06

/** Cone height for a device box - the scale factor is this over the unit. */
export function airflowGlyphSizeM(boxH: number): number {
  return Math.min(GLYPH_MAX_M, Math.max(GLYPH_MIN_M, boxH * GLYPH_H_FRAC))
}

/**
 * Where a device's airflow cones go, in rack-local space. A direction CUE,
 * not CFD: 2–3 cones per face, all pointing along the flow.
 *
 * Conventions (rack-local): the front plane is at `dz − dd/2` (faces −Z),
 * the rear at `dz + dd/2` (faces +Z). "front-to-rear" flow therefore points
 * +Z: intake cones sit on the front plane, exhaust cones on the rear, both
 * pointing +Z. Side flows run along ±X ("left" = −X side as drawn, which is
 * the device's left as seen from the aisle facing its front). "passive",
 * "mixed-without-a-face" and unknown draw nothing; "mixed" draws one intake
 * and one exhaust side by side on the exposed face.
 */
export function airflowGlyphPlacements(
  airflow: string | undefined,
  box: ReturnType<typeof deviceBoxM>
): AirflowGlyph[] {
  if (!airflow || airflow === "passive") return []
  // Ride the TOP EDGE of the unit, not its middle. Centred on the face these
  // sat straight on the port field - head-on a cone reads as a fat disc, and a
  // rack of them made faceplates unreadable (reported twice). An airflow cue
  // annotates a unit; it must never be the thing you see instead of it.
  const midY = box.y + box.h - airflowGlyphSizeM(box.boxH) * 0.6
  // Cone size - and therefore its standoff - follow the device, so the cue
  // never outgrows the gear or lands on top of the faceplate's ports.
  const size = airflowGlyphSizeM(box.boxH)
  const scale = size / GLYPH_UNIT_H_M
  const off = size * 0.9
  const frontZ = box.dz - box.dd / 2 - off
  const rearZ = box.dz + box.dd / 2 + off
  // 3 across the width for wide gear, 2 for half-width - spread, not centred.
  const n = box.dw > 0.3 ? 3 : 2
  const xs = Array.from(
    { length: n },
    (_, i) => box.dx + ((i + 1) / (n + 1) - 0.5) * box.dw
  )
  const out: AirflowGlyph[] = []
  const row = (
    kind: AirflowGlyph["kind"],
    z: number,
    dir: [number, number, number]
  ) => {
    for (const x of xs) out.push({ kind, pos: [x, midY, z], dir, scale })
  }
  switch (airflow) {
    case "front-to-rear":
      row("intake", frontZ, [0, 0, 1])
      row("exhaust", rearZ, [0, 0, 1])
      break
    case "rear-to-front":
      row("intake", rearZ, [0, 0, -1])
      row("exhaust", frontZ, [0, 0, -1])
      break
    case "left-to-right":
    case "right-to-left": {
      const sign = airflow === "left-to-right" ? 1 : -1
      const inX = box.dx - (sign * box.dw) / 2 - sign * off
      const outX = box.dx + (sign * box.dw) / 2 + sign * off
      for (const z of [box.dz - box.dd / 4, box.dz + box.dd / 4]) {
        out.push({
          kind: "intake",
          pos: [inX, midY, z],
          dir: [sign, 0, 0],
          scale,
        })
        out.push({
          kind: "exhaust",
          pos: [outX, midY, z],
          dir: [sign, 0, 0],
          scale,
        })
      }
      break
    }
    case "mixed": {
      // One of each, side by side on the exposed face, pointing in and out.
      const z = box.mountedRear ? rearZ : frontZ
      const outward = box.mountedRear ? 1 : -1
      out.push({
        kind: "intake",
        pos: [box.dx - box.dw / 4, midY, z],
        dir: [0, 0, -outward],
        scale,
      })
      out.push({
        kind: "exhaust",
        pos: [box.dx + box.dw / 4, midY, z],
        dir: [0, 0, outward],
        scale,
      })
      break
    }
    default:
      return []
  }
  return out
}

// ─── Walls ───────────────────────────────────────────────────────────────────

/** A wall's thickness (m) when it has none of its own. */
export const WALL_THICKNESS_M = 0.1
/** An opening with no height renders a standard door. */
export const DOOR_DEFAULT_MM = 2100

export interface WallBox {
  /** Segment endpoints in CELL units (the caller converts to metres). */
  x0: number
  z0: number
  x1: number
  z1: number
  /** Vertical extent in metres. */
  y0: number
  y1: number
}

/**
 * Decompose one wall segment run into solid boxes: full-height spans between
 * openings, plus a lintel over each opening (door height → wall top). Pure -
 * cell units in the plane, metres vertically - so the geometry that shapes
 * every room is unit-tested instead of eyeballed.
 */
export function wallSegmentsWithOpenings(
  points: [number, number][],
  openings: SceneWallOpening[],
  wallHeightM: number
): WallBox[] {
  const out: WallBox[] = []
  for (let seg = 0; seg < points.length - 1; seg++) {
    const [ax, az] = points[seg]
    const [bx, bz] = points[seg + 1]
    const len = Math.hypot(bx - ax, bz - az)
    if (len < 1e-9) continue
    const ux = (bx - ax) / len
    const uz = (bz - az) / len
    const at = (t: number): [number, number] => [ax + ux * t, az + uz * t]

    const spans = openings
      .filter((o) => o.seg === seg)
      .map((o) => ({
        from: Math.max(0, Math.min(o.from, len)),
        to: Math.max(0, Math.min(o.to, len)),
        doorM: mm(o.height_mm ?? DOOR_DEFAULT_MM),
      }))
      .filter((o) => o.to > o.from)
      .sort((a, b) => a.from - b.from)

    let cursor = 0
    for (const o of spans) {
      if (o.from > cursor) {
        const [x0, z0] = at(cursor)
        const [x1, z1] = at(o.from)
        out.push({ x0, z0, x1, z1, y0: 0, y1: wallHeightM })
      }
      // Lintel above the door gap - omitted when the door reaches the top.
      const doorTop = Math.min(o.doorM, wallHeightM)
      if (doorTop < wallHeightM - 1e-9) {
        const [x0, z0] = at(o.from)
        const [x1, z1] = at(o.to)
        out.push({ x0, z0, x1, z1, y0: doorTop, y1: wallHeightM })
      }
      cursor = Math.max(cursor, o.to)
    }
    if (cursor < len - 1e-9) {
      const [x0, z0] = at(cursor)
      const [x1, z1] = at(len)
      out.push({ x0, z0, x1, z1, y0: 0, y1: wallHeightM })
    }
  }
  return out
}

/**
 * Camera viewpoint that frames one face of a rack: orbit target at chest
 * height on the cabinet, eye backed off along the face normal. The SAME math
 * drives the double-click fly-to (front) and the HUD's front↔rear flip, so
 * the two can never frame differently. Pure tuples - unit-testable.
 */
export function rackViewpoint(
  plan: ScenePayload["plan"],
  tile: SceneTile,
  heightM: number,
  side: "front" | "rear"
): { target: [number, number, number]; position: [number, number, number] } {
  const {
    centre: [cx, cz],
    rotY,
  } = tileWorldPose(plan, tile)
  // Local −Z is the rack's front; +Z its rear. Rotate about Y by rotY.
  const sign = side === "front" ? -1 : 1
  const dist = Math.max(heightM * 1.3, 2.2)
  const dx = sign * Math.sin(rotY) * dist
  const dz = sign * Math.cos(rotY) * dist
  return {
    target: [cx, heightM * 0.55, cz],
    position: [cx + dx, heightM * 0.62, cz + dz],
  }
}

/** The least a device fly-to stands off the faceplate, m - what a 1U gets
 * on a 1 m rack. */
export const FACE_STANDOFF_M = 0.1

/**
 * Where to stand to read ONE device's face - the double-click framing, and
 * the device-scale twin of {@link rackViewpoint}.
 *
 * Same rack-local convention (front is −Z), but the target is the device's
 * own centre height and the standoff is driven by how tall the device is, so
 * a 1U switch fills the frame instead of being a sliver in a rack-sized shot.
 * `mountedRear` gear is framed from the rear aisle without the caller having
 * to know which side it lives on.
 */
export function deviceViewpoint(
  plan: ScenePayload["plan"],
  tile: SceneTile,
  box: Pick<
    ReturnType<typeof deviceBoxM>,
    "y" | "h" | "dx" | "dz" | "dd" | "boxH"
  > & {
    mountedRear: boolean
  }
): { target: [number, number, number]; position: [number, number, number] } {
  const {
    centre: [cx, cz],
    rotY,
  } = tileWorldPose(plan, tile)
  const sign = box.mountedRear ? 1 : -1
  // Close enough to read port labels, far enough that a 10U chassis fits -
  // measured from the rack's centre line, as tuned on 1 m racks, where a 1U
  // face stands 0.45 m out. A deeper rack moves the face out past that
  // reach, so never stand closer than FACE_STANDOFF_M to it.
  const face = Math.abs(box.dz + (box.mountedRear ? box.dd / 2 : -box.dd / 2))
  const dist = Math.max(
    Math.min(2.4, Math.max(0.55, box.boxH * 9)),
    face + FACE_STANDOFF_M
  )
  const eyeY = box.y + box.h / 2
  // The device's own X offset (half-width gear) rotated into world space.
  const ox = box.dx * Math.cos(rotY)
  const oz = -box.dx * Math.sin(rotY)
  return {
    target: [cx + ox, eyeY, cz + oz],
    position: [
      cx + ox + sign * Math.sin(rotY) * dist,
      eyeY,
      cz + oz + sign * Math.cos(rotY) * dist,
    ],
  }
}

/** The door/passage gaps of a wall in plan view: one span per valid opening,
 * clamped exactly like wallSegmentsWithOpenings - so the 2D canvas's gaps and
 * the 3D boxes can never disagree about where a doorway sits. */
export function wallDoorSpans(
  points: [number, number][],
  openings: SceneWallOpening[]
): { x0: number; z0: number; x1: number; z1: number }[] {
  const out: { x0: number; z0: number; x1: number; z1: number }[] = []
  for (let seg = 0; seg < points.length - 1; seg++) {
    const [ax, az] = points[seg]
    const [bx, bz] = points[seg + 1]
    const len = Math.hypot(bx - ax, bz - az)
    if (len < 1e-9) continue
    const ux = (bx - ax) / len
    const uz = (bz - az) / len
    for (const o of openings) {
      if (o.seg !== seg) continue
      const from = Math.max(0, Math.min(o.from, len))
      const to = Math.max(0, Math.min(o.to, len))
      if (to <= from) continue
      out.push({
        x0: ax + ux * from,
        z0: az + uz * from,
        x1: ax + ux * to,
        z1: az + uz * to,
      })
    }
  }
  return out
}

// ─── Zero-U side strips ──────────────────────────────────────────────────────

/** Strip cross-section, and the clearance it keeps off the side panel. */
export const STRIP_W_M = 0.05
export const STRIP_D_M = 0.11
const STRIP_CLEARANCE_M = 0.008
/** Air between the rail opening and the strip's inner face. */
const STRIP_GAP_M = 0.012

/**
 * The clear width, per side, between the mounting rails and the cabinet's
 * side panel - the **zero-U space** a vertical PDU actually lives in.
 *
 * This is why 750 mm and 800 mm cabinets exist: the 19″ rail opening is a
 * fixed 450 mm, so every millimetre of extra cabinet width becomes zero-U
 * channel. A plain 600 mm cabinet has almost none, which is exactly why you
 * can't hang a PDU in one - and the render should say so rather than
 * pretend.
 */
/** How much of a cabinet's contents the room draws at a given range. */
export type Tier = "detail" | "mid" | "far"

/** Metres (surface distance, not centre) at which each tier takes over, with
 * hysteresis so orbiting on a boundary can't strobe. */
const TIER_IN = { detail: 10, mid: 26 }
const TIER_OUT = { detail: 13, mid: 30 }

/**
 * Pick a cabinet's detail tier from its distance to the eye.
 *
 * Two tiers were not enough for a full hall. `detail` (a mesh, an outline, a
 * photo plane and port quads per device) has to stay within a few metres or a
 * hundred full cabinets is five figures of draw calls; but promoting straight
 * from there to an empty frame left the room looking derelict from the door.
 * `mid` fills that gap with one instanced draw call per cabinet - you see the
 * gear, you just can't read it.
 */
export function tierFor(distM: number, current: Tier): Tier {
  const detail = current === "detail" ? TIER_OUT.detail : TIER_IN.detail
  if (distM < detail) return "detail"
  const mid = current === "far" ? TIER_IN.mid : TIER_OUT.mid
  return distM < mid ? "mid" : "far"
}

/**
 * Does a cabinet at `centre` stand between the eye and the point being looked
 * at? True when its centre lies close to the camera→target segment and
 * strictly between the two ends. Drives auto-ghosting: a rack that blocks the
 * view of the selected rack fades instead of filling the screen.
 */
export function occludesSightLine(
  cam: [number, number, number],
  target: [number, number, number],
  centre: [number, number, number],
  radiusM: number
): boolean {
  const dx = target[0] - cam[0]
  const dy = target[1] - cam[1]
  const dz = target[2] - cam[2]
  const len2 = dx * dx + dy * dy + dz * dz
  if (len2 < 1e-6) return false
  const t =
    ((centre[0] - cam[0]) * dx +
      (centre[1] - cam[1]) * dy +
      (centre[2] - cam[2]) * dz) /
    len2
  // Strictly between: not the target itself (t≈1) and not behind the eye.
  if (t <= 0.02 || t >= 0.94) return false
  const px = cam[0] + t * dx - centre[0]
  const py = cam[1] + t * dy - centre[1]
  const pz = cam[2] + t * dz - centre[2]
  return px * px + py * py + pz * pz < radiusM * radiusM
}

export function zeroUChannelM(rack: SceneRack): number {
  const opening = mm(OPENING_MM[rack.width] ?? PANEL_MM.opening)
  const { width } = rackFootprintM(rack)
  // Frame/panel steel eats a little of each side before the clear channel.
  return Math.max(0, (width - opening) / 2 - 0.012)
}

/** Whether this cabinet has room for a strip in its channel at all. */
export function fitsInChannel(rack: SceneRack): boolean {
  return zeroUChannelM(rack) >= STRIP_W_M + STRIP_CLEARANCE_M
}

/**
 * The rail a 0U device in a rack hangs on in 3D: its `mount`, else - a 0U
 * device with no unit and no side recorded - left and right in turn, by
 * name among such devices in the rack (the first left, the second right…),
 * so it stands in its rack instead of nowhere. "" for racked gear.
 */
export function effectiveMount(
  rack: Pick<SceneRack, "devices">,
  dev: Pick<SceneDevice, "id" | "name" | "mount" | "position" | "u_height">
): "" | "side_left" | "side_right" {
  if (dev.mount) return dev.mount
  if (dev.position != null || dev.u_height > 0) return ""
  const loose = rack.devices
    .filter((d) => !d.mount && d.position == null && d.u_height <= 0)
    .sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id))
  const i = loose.findIndex((d) => d.id === dev.id)
  if (i < 0) return ""
  return i % 2 === 0 ? "side_left" : "side_right"
}

/** A rack kit's 0U channel seated in a rack (rack group frame, m): the
 * channel's lower end (x, z - the strip's back), the way its devices face
 * (`out`, level, unit length), and the kit part's name. */
export interface KitChannelSeat {
  name: string
  x: number
  y: number
  z: number
  out: [number, number]
}

/**
 * Where a side-mounted 0U device sits on its rack's kit (the export spec
 * §14 `channel:0u:<left|right>:<front|rear>` empties, api.rack_kits): the
 * channel on the side the rack draws `mount` on without a kit (left −x)
 * and in its `face`'s end (blank: the rear one, else the front), moved
 * from the kit's reference cabinet to this rack as a kit part that is not
 * stretched - keeping its distance to the nearer side and the nearer end.
 * Null without a kit, or a channel there.
 */
export function kitChannelSeat(
  look: SceneLook | null | undefined,
  dev: Pick<SceneDevice, "mount" | "face">,
  rackWidthM: number,
  rackDepthM: number
): KitChannelSeat | null {
  const kit = look?.kit
  if (!kit || !dev.mount) return null
  const wRef = mm(kit.widths_mm?.[0] ?? rackWidthM * 1000)
  const dRef = mm(kit.depths_mm?.[0] ?? rackDepthM * 1000)
  const sign = dev.mount === "side_left" ? -1 : 1
  const ends =
    dev.face === "front"
      ? ["front"]
      : dev.face === "rear"
        ? ["rear"]
        : ["rear", "front"]
  for (const end of ends) {
    for (const [name, part] of Object.entries(kit.parts)) {
      const m = /^channel:0u:(left|right):(front|rear)$/.exec(name)
      if (!m || m[2] !== end || !part.at) continue
      // glTF (front +Z at z 0) to the rack frame: x and z turned round.
      const rx = -part.at[0]
      if (Math.sign(rx) !== sign) continue
      const fromFront = -part.at[2]
      const x =
        rx > 0
          ? rackWidthM / 2 - (wRef / 2 - rx)
          : -rackWidthM / 2 + (wRef / 2 + rx)
      const z =
        fromFront <= dRef / 2
          ? -rackDepthM / 2 + fromFront
          : rackDepthM / 2 - (dRef - fromFront)
      const ox = -(part.out?.[0] ?? -sign)
      const oz = -(part.out?.[1] ?? 0)
      const len = Math.hypot(ox, oz) || 1
      return { name, x, y: part.at[1], z, out: [ox / len, oz / len] }
    }
  }
  return null
}

/**
 * Where a side-mounted 0U strip (a vertical PDU) sits, local to its rack
 * group.
 *
 * INSIDE the cabinet, in the zero-U channel between the rail and the side
 * panel - which is where one physically bolts. (v1 hung it off the outside
 * of the panel, so PDUs floated in the aisle beside their rack and collided
 * with the neighbouring cabinet in a bayed row.) A cabinet too narrow for a
 * channel gets the strip tucked as far out as it goes, overlapping the rail
 * line: honest about the squeeze rather than teleporting it outdoors.
 *
 * Spans `mount_span_u` (default ~¾ of the rack) above its offset, never
 * poking past the rack's top. `face` picks the channel end. Pure -
 * unit-tested.
 */
export function sideStripBoxM(
  rack: SceneRack,
  dev: SceneDevice,
  rackWidthM: number,
  rackDepthM: number
): {
  x: number
  y: number
  h: number
  z: number
  /** On its kit's 0U channel (`kitChannelSeat`), else today's place. */
  seat: KitChannelSeat | null
} {
  const pitch = mm(PANEL_MM.uPitch)
  const spanU = Math.min(
    dev.mount_span_u ?? Math.round(rack.u_height * 0.75),
    rack.u_height
  )
  const h = spanU * pitch
  const base = rackBaseM(rack)
  const rackTop = base + rack.u_height * pitch
  const y = Math.min(
    base + mm(dev.mount_offset_mm ?? 0),
    Math.max(base, rackTop - h)
  )
  const mount = effectiveMount(rack, dev)
  // A kit rack seats it on its 0U channel: its back on the channel (the
  // kit's `pdu:bracket` behind it), the box running in from there the way
  // the channel faces.
  const seat = kitChannelSeat(
    rack.look,
    { mount, face: dev.face },
    rackWidthM,
    rackDepthM
  )
  if (seat) {
    const off = STRIP_W_M / 2
    return {
      x: seat.x + seat.out[0] * off,
      y,
      h,
      z: seat.z + seat.out[1] * off,
      seat,
    }
  }
  const sign = mount === "side_left" ? -1 : 1
  // A kit-built open frame without channels: bolted to the outer side of
  // a post - the rear one on a 4-post (a front `face`: the front one).
  const fit = rackKitFit(rack)
  const frame = rack.look?.frame
  if (fit?.post_outer_mm && (frame === "2-post" || frame === "4-post")) {
    const rails = rackRailPlanesM(rackDepthM, rack.look)
    const shift = (rackOpeningM(rack) - mm(PANEL_MM.opening)) / 2
    const pd = mm(fit.post_depth_mm ?? 40)
    const rear = frame === "4-post" && dev.face !== "front"
    return {
      x:
        sign *
        (mm(fit.post_outer_mm) + shift + STRIP_GAP_M / 4 + STRIP_W_M / 2),
      y,
      h,
      z: rear ? rails.rear - pd / 2 : rails.front + pd / 2,
      seat: null,
    }
  }
  // `face` names the CHANNEL the strip bolts into: rear sits back in the
  // cabinet (where a vertical PDU actually lives), front sits forward.
  // Blank stays mid-depth - we genuinely don't know which channel it's in.
  // A kit-built cabinet without channels: between its front and rear
  // posts, clear of both.
  const z = fit
    ? (() => {
        const rails = rackRailPlanesM(rackDepthM, rack.look)
        return (rails.front + rails.rear) / 2
      })()
    : dev.face === "rear"
      ? rackDepthM * 0.32
      : dev.face === "front"
        ? -rackDepthM * 0.28
        : rackDepthM * 0.2
  // The strip stands just OUTSIDE the rail opening, shoulder to shoulder
  // with the gear - where a real vertical PDU bolts. It used to hug the far
  // side panel instead, which in a wide cabinet left a dead gap between rails
  // and PDU and read as "floating at the edge". Clamped inside the cabinet so
  // narrow cabinets keep it in their own footprint.
  const openHalf = mm(OPENING_MM[rack.width] ?? PANEL_MM.opening) / 2
  const beside = openHalf + STRIP_GAP_M + STRIP_W_M / 2
  const panelMax = rackWidthM / 2 - STRIP_CLEARANCE_M - STRIP_W_M / 2
  const x = sign * Math.max(STRIP_W_M / 2, Math.min(beside, panelMax))
  return { x, y, h, z, seat: null }
}

/** Outlet spacing down a vertical strip (m) - about a real C13 pitch, so 24
 * outlets cover roughly the strip's outlet field. */
export const STRIP_PORT_PITCH_M = 0.05
/** Port quad side (m) on the strip's end face. */
export const STRIP_PORT_QUAD_M = 0.03

/**
 * Where one port of a side-mounted 0U strip sits, local to the RACK group -
 * on the strip's exposed END face (rear-facing for a rear-channel strip), the
 * side an operator in that aisle actually sees.
 *
 * Outlets are named with a trailing index (`C13-01`…), so an indexed name
 * spreads down from the strip's top at a real C13 pitch, clamped inside it;
 * a non-indexed name (the inlet) sits at the strip's foot, where the supply
 * cord physically enters. A strip on a kit's channel whose model names the
 * outlet (`strip_ports`) has it where the model does instead. `out` is the ±Z the face looks along - the stub
 * direction for cables, the quad turn for the render.
 *
 * ONE function on purpose: SideStripMesh draws its clickable quads here and
 * the cable layer anchors runs here, so a power cord and the outlet it lands
 * on can never disagree. Before this the strip drew NO port quads at all and
 * the cable layer invented its own positions on the strip's side face.
 */
export function stripPortLocalM(
  strip: {
    x: number
    y: number
    h: number
    z: number
    seat?: KitChannelSeat | null
  },
  dev: SceneDevice,
  portName: string
): {
  x: number
  y: number
  z: number
  out: 1 | -1
  /** The way the outlet faces (level, unit): a seated strip's channel's,
   * else along z (`out`). */
  dir: [number, number]
  /** Its opening as the model has it (m). */
  size?: [number, number]
} {
  const idx = Number(/(\d+)\s*$/.exec(portName)?.[1] ?? 0)
  const top = strip.y + strip.h
  const y =
    idx > 0
      ? Math.max(
          strip.y + STRIP_PORT_QUAD_M / 2,
          top - (idx - 0.5) * STRIP_PORT_PITCH_M
        )
      : strip.y + STRIP_PORT_QUAD_M * 1.5
  // `face` names the channel the strip bolts into; its ports look out the
  // matching end. Blank (unknown channel) keeps the rear-facing default.
  const out = dev.face === "front" ? -1 : 1
  // On a kit channel the strip's outlets face the way the channel does (its
  // model's front, spec §14): the quads sit on that face, over the model's
  // outlets, not on a box face behind it.
  const seat = strip.seat
  const own = seat ? dev.strip_ports?.[portName] : undefined
  if (seat && own) {
    // Where its model has it, turned as the model is: front (+Z) to the
    // channel's `out`.
    const [sin, cos] = seat.out
    const turn = (px: number, pz: number) => [
      px * cos + pz * sin,
      pz * cos - px * sin,
    ]
    const [nx, nz] = turn(own[3], own[5])
    const level = Math.hypot(nx, nz)
    // An inlet in the end of the strip faces up or down: its cord leaves the
    // way the outlets face.
    const dir: [number, number] =
      level > 0.5 ? [nx / level, nz / level] : [sin, cos]
    const [px, pz] = turn(own[0], own[2])
    return {
      x: seat.x + px + dir[0] * 0.002,
      y: strip.y + own[1],
      z: seat.z + pz + dir[1] * 0.002,
      out,
      dir,
      size: own[6] > 0 && own[7] > 0 ? [own[6], own[7]] : undefined,
    }
  }
  if (seat) {
    const [dx, dz] = seat.out
    const off =
      Math.abs(dx) * (STRIP_W_M / 2) + Math.abs(dz) * (STRIP_D_M / 2) + 0.002
    return {
      x: strip.x + dx * off,
      y,
      z: strip.z + dz * off,
      out,
      dir: [dx, dz],
    }
  }
  return {
    x: strip.x,
    y,
    z: strip.z + out * (STRIP_D_M / 2 + 0.002),
    out,
    dir: [0, out],
  }
}

// ─── Cable-run geometry (P8) ─────────────────────────────────────────────────

type V3 = [number, number, number]

/**
 * Replace every interior corner of a polyline with a rounded bend: pull back
 * up to `radius` along both edges and sample a quadratic Bézier through the
 * corner. No installer bends a cable at 90° - and neither should the room.
 * Endpoints are preserved exactly (a run still starts ON its port quad);
 * collinear vertices pass through untouched. Pure and unit-tested.
 */
/** Consecutive points closer together than a tenth of a millimetre, dropped;
 * the first and last are port anchors and always survive.
 *
 * Two fillets on a short segment both clamp to half of it and therefore end
 * and start at the same point - a port at the rack's edge hops 2 cm to its
 * channel, and that is exactly what happens. A repeated point has no
 * tangent, so the spline the tube sweeps kinks there and its frame flips:
 * the cable draws a barb. Straight segments tolerated it, which is why it
 * only appeared once tubes followed a curve. */
function dropCoincident(points: V3[], eps = 1e-4): V3[] {
  if (points.length < 3) return points
  const far = (a: V3, b: V3) =>
    Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) >= eps
  const out: V3[] = [points[0]]
  for (let i = 1; i < points.length - 1; i++) {
    if (far(points[i], out[out.length - 1])) out.push(points[i])
  }
  const end = points[points.length - 1]
  if (out.length > 1 && !far(end, out[out.length - 1])) out.pop()
  out.push(end)
  return out
}

export function filletPath(points: V3[], radius = 0.1, steps = 4): V3[] {
  if (points.length < 3) return points
  const out: V3[] = [points[0]]
  for (let i = 1; i < points.length - 1; i++) {
    const [ax, ay, az] = points[i - 1]
    const [bx, by, bz] = points[i]
    const [cx, cy, cz] = points[i + 1]
    const inV: V3 = [bx - ax, by - ay, bz - az]
    const outV: V3 = [cx - bx, cy - by, cz - bz]
    const inLen = Math.hypot(...inV)
    const outLen = Math.hypot(...outV)
    if (inLen < 1e-9 || outLen < 1e-9) continue
    // Collinear (or nearly): keep the vertex as-is.
    const dot =
      (inV[0] * outV[0] + inV[1] * outV[1] + inV[2] * outV[2]) /
      (inLen * outLen)
    if (dot > 0.999) {
      out.push(points[i])
      continue
    }
    const t = Math.min(radius, inLen / 2, outLen / 2)
    const p1: V3 = [
      bx - (inV[0] / inLen) * t,
      by - (inV[1] / inLen) * t,
      bz - (inV[2] / inLen) * t,
    ]
    const p2: V3 = [
      bx + (outV[0] / outLen) * t,
      by + (outV[1] / outLen) * t,
      bz + (outV[2] / outLen) * t,
    ]
    // Quadratic Bézier p1 → (corner) → p2.
    for (let s = 0; s <= steps; s++) {
      const u = s / steps
      const w0 = (1 - u) * (1 - u)
      const w1 = 2 * (1 - u) * u
      const w2 = u * u
      out.push([
        w0 * p1[0] + w1 * bx + w2 * p2[0],
        w0 * p1[1] + w1 * by + w2 * p2[1],
        w0 * p1[2] + w1 * bz + w2 * p2[2],
      ])
    }
  }
  out.push(points[points.length - 1])
  return dropCoincident(out)
}

/**
 * Offset a 2D polyline sideways by `offset` (metres, +left of travel), with
 * averaged normals at the joints - how ten cables in one tray become ten
 * PARALLEL runs instead of one overdrawn line.
 */
export function offsetPolyline(
  points: [number, number][],
  offset: number
): [number, number][] {
  if (points.length < 2 || offset === 0) return points.map((p) => [p[0], p[1]])
  const normals: [number, number][] = []
  for (let i = 0; i < points.length - 1; i++) {
    const dx = points[i + 1][0] - points[i][0]
    const dz = points[i + 1][1] - points[i][1]
    const len = Math.hypot(dx, dz) || 1
    normals.push([-dz / len, dx / len])
  }
  return points.map((p, i) => {
    const n0 = normals[Math.max(0, i - 1)]
    const n1 = normals[Math.min(normals.length - 1, i)]
    let nx = n0[0] + n1[0]
    let nz = n0[1] + n1[1]
    const len = Math.hypot(nx, nz)
    if (len < 1e-9) {
      nx = n1[0]
      nz = n1[1]
    } else {
      nx /= len
      nz /= len
    }
    return [p[0] + nx * offset, p[1] + nz * offset]
  })
}

/** Lanes across a tray and a little vertical stagger. Seven lanes at 26 mm
 * span 156 mm - inside a 200 mm basket's clear width, so no run rides the
 * rail or hangs over the edge. */
export const CABLE_LANES = 7
export const CABLE_LANE_SPACING_M = 0.026

/**
 * A cable's deterministic tray lane: same cable, same lane, every frame and
 * every reload - no flicker, no reshuffling. `across` spreads runs over the
 * tray width, `lift` staggers heights so crossing lanes don't z-fight.
 */
export function cableLane(cableId: string): { across: number; lift: number } {
  // djb2 - tiny, stable, good enough spread for a handful of lanes.
  let h = 5381
  for (let i = 0; i < cableId.length; i++)
    h = ((h << 5) + h + cableId.charCodeAt(i)) >>> 0
  const lane = h % CABLE_LANES
  const across = (lane - (CABLE_LANES - 1) / 2) * CABLE_LANE_SPACING_M
  const lift = ((h >>> 3) % 3) * 0.01
  return { across, lift }
}

/**
 * The height a run rides at when it follows a tray: resting on the basket's
 * FLOOR (plus its lane stagger), not on the tray's centre datum.
 *
 * `trayElevationM` returns the tray's datum - the middle of the old solid
 * box - so riding there put every cable *inside* the tin and invisible.
 * The basket's floor is half a section below the datum; a hair above it is
 * where cable actually lies.
 */
export function trayRideY(trayY: number, lift = 0): number {
  return trayY - TRAY_H_M / 2 + TRAY_RAIL_T_M + 0.006 + lift
}

/** The tallest cabinet top in the room (m) - a rack's or a DIN-rail
 * cabinet's - what a tray-less run must clear. */
export function tallestRackTopM(scene: ScenePayload): number {
  let top = 0
  for (const t of scene.tiles) {
    if (t.rack) top = Math.max(top, rackFootprintM(t.rack).height)
    else if (t.cabinet) top = Math.max(top, cabinetBoxM(t.cabinet).height)
  }
  return top
}

/**
 * Ride height for a run that follows NO tray - over the cabinets, under the
 * ceiling.
 *
 * The old constant was two thirds of the ceiling: 1.98 m in a 3 m room, which
 * is BELOW the top of a 42U cabinet (~1.97 m plus its cap). Every
 * point-to-point run therefore flew at cabinet height and sliced diagonally
 * through every rack between its ends. Clearing the tallest cabinet keeps the
 * abstract "no duct assigned" read without driving cable through steel.
 */
export function freeAirRideY(scene: ScenePayload, lift = 0): number {
  const ceiling = mm(scene.plan.ceiling_mm)
  const overRacks = tallestRackTopM(scene) + 0.3
  const headroom = Math.max(0.15, ceiling - 0.12)
  return Math.min(headroom, Math.max(ceiling * 0.66, overRacks) + lift)
}

/**
 * Cable jacket radius (m): of its outer diameter (mm) when that is known,
 * else by kind - power reads fatter than fibre.
 *
 * These are deliberately a shade over life size (a real Cat6 is ~3 mm radius)
 * so a run still reads from across the hall, but the first pass doubled that
 * again and every patch lead came out looking like garden hose up close.
 */
export function cableRadiusM(
  type: string | null | undefined,
  outer?: number | null
): number {
  if (outer && outer > 0) return outer / 2000
  const t = (type ?? "").toLowerCase()
  if (t.includes("power")) return 0.007
  if (/smf|mmf|fib|os[12]|om[1-5]|aoc/.test(t)) return 0.003
  return 0.0045
}

/** True when this browser can do WebGL at all (feature gate for the view). */
export function webglSupported(): boolean {
  try {
    const canvas = document.createElement("canvas")
    return !!(canvas.getContext("webgl2") ?? canvas.getContext("webgl"))
  } catch {
    return false
  }
}

// ─── Devices placed on the floor ─────────────────────────────────────────────

/** A 19" panel, and one rack unit (mm). */
export const RACK_PANEL_MM = 482.6
export const RACK_UNIT_MM = 44.45
/** A raised floor's finished top (raised-floor-mesh's slab top). */
export const RAISED_FLOOR_TOP_M = 0.013

/**
 * A floor-placed rack-unit device's box (m): as wide as a 19" panel (half
 * that for half-width gear) unless the type records its width, its units
 * tall, and the type's depth - else the depth a rack gives it (90% of the
 * default rack depth full-depth, 45% otherwise). A device whose width,
 * height and depth are all measured (its own, else its type's) is a box of
 * exactly that size, rack units or not. Null for other 0U gear, which keeps
 * its flat tile.
 */
export function floorDeviceBoxM(
  dev: Pick<
    SceneFloorDevice,
    | "u_height"
    | "rack_width"
    | "is_full_depth"
    | "width_mm"
    | "depth_mm"
    | "height_mm"
  >
): { w: number; h: number; d: number } | null {
  if (dev.width_mm && dev.height_mm && dev.depth_mm)
    return { w: mm(dev.width_mm), h: mm(dev.height_mm), d: mm(dev.depth_mm) }
  if (!(dev.u_height > 0)) return null
  const w = dev.width_mm
    ? mm(dev.width_mm)
    : mm(RACK_PANEL_MM) * (dev.rack_width === "half" ? 0.5 : 1)
  const h = mm(dev.u_height * RACK_UNIT_MM)
  const d = dev.depth_mm
    ? mm(dev.depth_mm)
    : RACK_DEPTH_DEFAULT_M * (dev.is_full_depth ? 0.9 : 0.45)
  return { w, h, d }
}

/** The floor's height under a tile: a raised floor's top where its centre
 * stands on one, else the slab. */
export function floorTopM(scene: ScenePayload, tile: SceneTile): number {
  const cx = tile.x + tile.w / 2
  const cy = tile.y + tile.h / 2
  const on = (scene.raised_floors ?? []).some((a) =>
    raisedContains(sceneRaised(a), [cx, cy])
  )
  return on ? RAISED_FLOOR_TOP_M : 0
}

/** A floor-placed device's box local to its tile, in the shape
 * `deviceBoxM` gives a racked one - so `portLocalM` and `deviceViewpoint`
 * read it unchanged: centred on the tile, standing on the floor, front
 * panel facing local −Z. */
export function floorBoxAsRackBox(
  box: { w: number; h: number; d: number },
  floorY: number
): ReturnType<typeof deviceBoxM> {
  return {
    y: floorY,
    h: box.h,
    dx: 0,
    dz: 0,
    dw: box.w,
    dd: box.d,
    boxH: box.h,
    mountedRear: false,
  }
}

/**
 * The turn that stands a model upright with its front on the tile's front
 * (local −Z, as a rack's): Z-up models tip −90° about X first, then a turn
 * about Y brings the named front axis round to −Z.
 */
export function modelRotation(
  up: SceneModel["up"],
  front: SceneModel["front"]
): [number, number, number] {
  const rx = up === "z" ? -Math.PI / 2 : 0
  const ry =
    front === "+z"
      ? Math.PI
      : front === "+x"
        ? Math.PI / 2
        : front === "-x"
          ? -Math.PI / 2
          : 0
  return [rx, ry, 0]
}

/** The size a model is fitted to (m), each axis only where it is known:
 * the type's recorded width/height/depth, else the rack-unit box. */
export function modelTargetM(
  dev: Pick<SceneFloorDevice, "width_mm" | "height_mm" | "depth_mm">,
  /** The tile's footprint in its own frame (m): the fallback target. */
  footprint?: { w: number; d: number } | null
): { w?: number; h?: number; d?: number } | null {
  if (dev.width_mm || dev.height_mm || dev.depth_mm) {
    return {
      w: dev.width_mm ? mm(dev.width_mm) : undefined,
      h: dev.height_mm ? mm(dev.height_mm) : undefined,
      d: dev.depth_mm ? mm(dev.depth_mm) : undefined,
    }
  }
  // No measured size: fill the tile it stands on. Never the rack-unit box,
  // which would squeeze a printer or an access point into 44 mm.
  return footprint ? { w: footprint.w, d: footprint.d } : null
}

/**
 * The uniform scale for a model whose upright bounding box is `size`
 * (x = width, y = height, z = depth, model units): "native" keeps its own
 * size in metres; "auto" fits it inside the target by the tightest known
 * axis (uniform, so nothing is squashed). No target: its own size.
 */
export function modelScale(
  size: [number, number, number],
  target: { w?: number; h?: number; d?: number } | null,
  fit: SceneModel["fit"]
): number {
  if (fit === "native" || !target) return 1
  const ratios: number[] = []
  const add = (want: number | undefined, have: number) => {
    if (want && have > 1e-9) ratios.push(want / have)
  }
  add(target.w, size[0])
  add(target.h, size[1])
  add(target.d, size[2])
  return ratios.length ? Math.min(...ratios) : 1
}
