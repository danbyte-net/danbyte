import type { CameraAim, CameraDoc } from "@/lib/api"

import {
  TRAY_H_M,
  WALL_THICKNESS_M,
  cellM,
  floorDeviceBoxM,
  mm,
  modelTargetM,
  sceneRaised,
  tileWorldPose,
  trayBoxM,
  trayElevationM,
} from "../floorplan3d/world"
import type {
  SceneFloorDevice,
  ScenePayload,
  SceneRaisedFloor,
  SceneTile,
  SceneTray,
  SceneWall,
} from "../floorplan3d/world"

import { deviceHeightMm, isMounted, nearestOn } from "./mounting"
import type { Mounting } from "./mounting"
import { add, cross, scale, turned, unit } from "./vec"
import type { Vec3 } from "./vec"

/**
 * Where a hanging device is in the room (docs/architecture/floor-plans.md,
 * "Mounted devices"), without three.js: the plan's cones and the 3D room
 * (floorplan3d/mount-pose.ts) read the same arithmetic. Metres; x east, y
 * up, z south.
 *
 * A device turns about the middle of its mounting face. `face` is the way
 * its visible side looks and `top` where its top points, both in the room:
 * on a wall or a tray's side the face looks out and the top up; under a
 * ceiling or a tray the face looks down and the top points where the tile's
 * front does. The tilt then turns the whole device about its mounting.
 */
export interface MountFrame {
  kind: "wall" | "ceiling" | "tray-under" | "tray-side"
  /** On the ceiling, the wall or the tray, where the hardware is fixed. */
  fixed: Vec3
  /** The middle of the device's mounting face: the end of the pole. */
  at: Vec3
  /** Straight out of what it is fixed to. */
  out: Vec3
  face: Vec3
  top: Vec3
  /** The pole's length (m), 0 without one. */
  pole: number
  /** The whole device turned at its mounting (rad). */
  tilt: number
}

export interface Size {
  w: number
  h: number
  d: number
}

/** What a mounting is worked out against: the saved room, or the draft. */
export interface FrameRoom {
  plan: Pick<ScenePayload["plan"], "cell_mm" | "ceiling_mm">
  walls?: readonly Pick<SceneWall, "points" | "thickness_mm">[]
  trays?: readonly Pick<
    SceneTray,
    | "id"
    | "points"
    | "level"
    | "elevation_mm"
    | "width_mm"
    | "side_height_mm"
    | "laid"
  >[]
  raised_floors?: SceneRaisedFloor[]
}

export type FrameTile = Pick<SceneTile, "x" | "y" | "w" | "h" | "orientation"> &
  Mounting &
  CameraAim

/** The clip plate's thickness under or beside a tray (m). */
export const PLATE_T_M = 0.004
/** How far past a tile's own edge a wall may be and still carry it (m). */
const WALL_REACH_M = 0.4
/** The body of a hanging device with no model and no recorded size (m),
 * upright, its back on the mounting. */
export const DEFAULT_BODY: Size = { w: 0.15, h: 0.15, d: 0.08 }
/** The same for a camera, drawn as a small dome (mount-dome.ts). */
export const CAMERA_BODY: Size = { w: 0.12, h: 0.12, d: 0.08 }

const DOWN: Vec3 = [0, -1, 0]
const UP: Vec3 = [0, 1, 0]

/** Which side of an upright device lies against its mounting. `back`: the
 * front looks out (a wall unit, a camera, an access point modelled
 * standing). `base`: it was modelled lying, its visible side up. `top`: a
 * rack unit hangs the right way up by its lid. */
export type Lie = "back" | "base" | "top"

export function lieOf(
  dev: Pick<SceneFloorDevice, "u_height"> | null,
  size: Size,
  kind: MountFrame["kind"]
): Lie {
  if (size.h >= 0.6 * Math.min(size.w, size.d)) return "back"
  if (!dev || !(dev.u_height > 0)) return "base"
  return kind === "ceiling" || kind === "tray-under" ? "top" : "back"
}

/** How far a tilted device's mounting face stands off what it hangs on, so
 * that no edge of it goes in (m). */
export function standoffM(
  spot: Pick<MountFrame, "tilt">,
  size: Size,
  lie: Lie
) {
  return ((lie === "back" ? size.h : size.d) / 2) * Math.sin(spot.tilt)
}

/** The wall a tile hangs on: the nearest within reach, one its front looks
 * away from winning over another as near. `null`: no wall there. */
function wallAt(
  room: FrameRoom,
  centre: [number, number],
  front: [number, number],
  halfDepth: number
): { at: [number, number]; normal: [number, number] } | null {
  const c = cellM(room.plan)
  let best: {
    score: number
    at: [number, number]
    normal: [number, number]
  } | null = null
  for (const wall of room.walls ?? []) {
    const half =
      (wall.thickness_mm ? mm(wall.thickness_mm) : WALL_THICKNESS_M) / 2
    const pts = wall.points.map(([x, z]) => [x * c, z * c] as [number, number])
    const hit = nearestOn(pts, centre)
    if (!hit || hit.d > half + halfDepth + WALL_REACH_M) continue
    const [a, b] = [pts[hit.seg], pts[hit.seg + 1]]
    const len = Math.hypot(b[0] - a[0], b[1] - a[1])
    if (len < 1e-9) continue
    let n: [number, number] = [-(b[1] - a[1]) / len, (b[0] - a[0]) / len]
    const side = (centre[0] - hit.at[0]) * n[0] + (centre[1] - hit.at[1]) * n[1]
    // On the side the tile is; inside the wall, on the side it looks to.
    const s = Math.abs(side) > half ? side : front[0] * n[0] + front[1] * n[1]
    if (s < 0) n = [-n[0], -n[1]]
    const score = hit.d - 0.25 * (front[0] * n[0] + front[1] * n[1])
    if (best && best.score <= score) continue
    best = {
      score,
      at: [hit.at[0] + n[0] * half, hit.at[1] + n[1] * half],
      normal: n,
    }
  }
  return best
}

/** The mounting of a tile in the room, or null on the floor. */
export function mountFrame(
  room: FrameRoom,
  tile: FrameTile
): MountFrame | null {
  if (!isMounted(tile)) return null
  const { plan } = room
  const pose = tileWorldPose(plan, tile)
  const front: [number, number] = [-Math.sin(pose.rotY), -Math.cos(pose.rotY)]
  const ahead: Vec3 = [front[0], 0, front[1]]
  const trays = room.trays ?? []
  const areas = room.raised_floors ?? []
  const y = mm(
    deviceHeightMm(tile, {
      ceilingMm: plan.ceiling_mm,
      trays,
      areas: areas.map(sceneRaised),
    }) ?? 0
  )
  const tray =
    tile.mount === "tray" ? trays.find((t) => t.id === tile.mount_tray) : null
  const c = cellM(plan)
  const tilt = ((tile.mount_tilt ?? 0) * Math.PI) / 180

  let kind: MountFrame["kind"]
  let fixed: Vec3
  let out: Vec3
  let at: Vec3
  let pole = 0
  let plate = 0
  if (tile.mount === "wall") {
    kind = "wall"
    const wall = wallAt(room, pose.centre, front, pose.local.d / 2)
    const p = wall?.at ?? pose.centre
    fixed = [p[0], y, p[1]]
    out = wall ? [wall.normal[0], 0, wall.normal[1]] : ahead
    at = fixed
  } else {
    let [x, z] = pose.centre
    let ceiling = mm(plan.ceiling_mm)
    kind = "ceiling"
    let side: Vec3 | null = null
    if (tray) {
      const hit = nearestOn(tray.points, [x / c, z / c])
      ceiling = trayElevationM(plan, tray, areas)
      plate = PLATE_T_M
      kind = "tray-under"
      if (hit) {
        ;[x, z] = [hit.at[0] * c, hit.at[1] * c]
        if (tile.mount_side === "left" || tile.mount_side === "right") {
          const [a, b] = [tray.points[hit.seg], tray.points[hit.seg + 1]]
          const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1
          // Left as seen along the run, on a plan whose y points down.
          const s = tile.mount_side === "left" ? 1 : -1
          side = [(s * (b[1] - a[1])) / len, 0, (-s * (b[0] - a[0])) / len]
        }
      }
    }
    if (side) {
      kind = "tray-side"
      out = side
      fixed = add([x, ceiling, z], side, tray ? trayBoxM(tray).w / 2 : 0)
      at = fixed
    } else {
      out = DOWN
      fixed = [x, tray ? ceiling - TRAY_H_M / 2 : ceiling, z]
      pole = Math.max(0, mm(tile.mount_drop_mm ?? 0))
      at = pole ? [x, Math.max(0, fixed[1] - pole), z] : fixed
    }
    if (!pole) at = add(at, out, plate)
  }
  const flat = kind === "ceiling" || kind === "tray-under"
  const top0 = flat ? ahead : UP
  const { face, top } = turnedOut(out, top0, flat, tilt)
  return { kind, fixed, at, out, face, top, pole, tilt }
}

/** The face and top of a device fixed to something that looks `out`, turned
 * by its tilt (rad). One looking down (`flat`) tilts up towards its front;
 * one looking out tilts down. */
export function turnedOut(
  out: Vec3,
  top: Vec3,
  flat: boolean,
  tilt: number
): { face: Vec3; top: Vec3 } {
  const cos = Math.cos(tilt)
  const sin = Math.sin(tilt)
  return {
    face: add(scale(out, cos), flat ? top : DOWN, sin),
    top: add(scale(top, cos), out, flat ? -sin : sin),
  }
}

/** The upright frame's axes and its origin, in the room. */
export interface Frame {
  x: Vec3
  y: Vec3
  z: Vec3
  o: Vec3
}

export const frameDir = (f: Frame, v: Vec3): Vec3 =>
  add(add(scale(f.x, v[0]), f.y, v[1]), f.z, v[2])
export const framePoint = (f: Frame, p: Vec3): Vec3 => add(frameDir(f, p), f.o)

/** From a device's upright frame - centred, standing on y = 0, front on
 * -Z, as the floor draws it - to its place in the room. */
export function mountBasis(
  spot: Pick<MountFrame, "at" | "face" | "top">,
  size: Size,
  lie: Lie
): Frame {
  const right = cross(spot.top, spot.face)
  const flip = scale(right, -1)
  // The images of the upright X, Y and Z axes, and the mounting face's
  // middle in the upright frame.
  const [x, y, z, mid]: [Vec3, Vec3, Vec3, Vec3] =
    lie === "back"
      ? [flip, spot.top, scale(spot.face, -1), [0, size.h / 2, size.d / 2]]
      : lie === "base"
        ? [right, spot.face, scale(spot.top, -1), [0, 0, 0]]
        : [flip, scale(spot.face, -1), scale(spot.top, -1), [0, size.h, 0]]
  const f: Frame = { x, y, z, o: [0, 0, 0] }
  return { ...f, o: add(spot.at, frameDir(f, mid), -1) }
}

/** Whether a camera's lens tilts towards the bottom of its housing, as a
 * dome's does: on a wall it then looks down into the room. */
export function tiltsToBottom(doc: CameraDoc | null | undefined): boolean {
  const tilt = doc?.joints.find((j) => j.name === "tilt")
  const lens = doc?.lenses.find((l) => l.n)
  if (!tilt || !lens?.n) return false
  const far = -tilt.min > tilt.max ? tilt.min : tilt.max
  return turned(lens.n, unit(tilt.a), (far * Math.PI) / 180)[1] < -0.1
}

/** What the turn of a hanging device depends on. */
export type HungDevice = Pick<SceneFloorDevice, "u_height" | "camera"> & {
  /** `tiltsToBottom`, where the model itself was asked. */
  toBottom?: boolean
}

/** The frame in the room of a hanging tile's device drawn at `size`. A
 * camera that looks down is fixed the way round that tilts its lens to the
 * tile's front. */
export function deviceMountFrame(
  spot: MountFrame,
  dev: HungDevice | null,
  size: Size
): Frame {
  const lie = lieOf(dev, size, spot.kind)
  const at = add(spot.at, spot.out, standoffM(spot, size, lie))
  const flat = spot.kind === "ceiling" || spot.kind === "tray-under"
  const round = flat && (dev?.toBottom ?? tiltsToBottom(dev?.camera))
  const top = round ? scale(spot.top, -1) : spot.top
  return mountBasis({ at, face: spot.face, top }, size, lie)
}

type Sized = Pick<SceneFloorDevice, "width_mm" | "height_mm" | "depth_mm">

const measured = (d: Sized) => !!(d.width_mm || d.height_mm || d.depth_mm)

/** Whether a hanging tile draws the plain camera: one whose device has no
 * recorded size. Rack units say nothing about a camera's size. */
export const isPlainCamera = (tile: {
  device?: Sized | null
  has_fov?: boolean
}): boolean => !!tile.has_fov && !(tile.device && measured(tile.device))

/** The body a hanging tile draws before (or without) a model: its device's
 * own size - what is not recorded of it taken from the plain body - else
 * the plain body. Never the tile's size. */
export function mountBody(tile: Pick<SceneTile, "device" | "has_fov">): Size {
  if (isPlainCamera(tile)) return CAMERA_BODY
  const dev = tile.device
  if (!dev) return DEFAULT_BODY
  const box = floorDeviceBoxM(dev)
  if (box || !measured(dev)) return box ?? DEFAULT_BODY
  return {
    w: dev.width_mm ? mm(dev.width_mm) : DEFAULT_BODY.w,
    h: dev.height_mm ? mm(dev.height_mm) : DEFAULT_BODY.h,
    d: dev.depth_mm ? mm(dev.depth_mm) : DEFAULT_BODY.d,
  }
}

/** What a hanging device's model is fitted to: its recorded size, else
 * nothing - the model's own size. The tile it is on says nothing about it.
 * A model that would then be a speck or fill the room (`native`, its
 * upright size, not in metres) is drawn 200 mm wide. */
export function hungModelTargetM(
  dev: Sized,
  native: readonly [number, number, number]
): ReturnType<typeof modelTargetM> {
  const own = modelTargetM(dev)
  const largest = Math.max(...native)
  if (own || (largest > 0.02 && largest < 2)) return own
  return { w: 0.2, h: 0.2, d: 0.2 }
}
