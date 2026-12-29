import * as THREE from "three"

import { deviceHeightMm, isMounted, nearestOn } from "../floorplan/mounting"

import {
  TRAY_H_M,
  trayBoxM,
  WALL_THICKNESS_M,
  cellM,
  floorDeviceBoxM,
  mm,
  modelTargetM,
  sceneRaised,
  tileWorldPose,
  trayElevationM,
} from "./world"
import type { SceneFloorDevice, ScenePayload, SceneTile } from "./world"

/**
 * Where a hanging device is in the room (docs/architecture/floor-plans.md,
 * "Mounted devices").
 *
 * A device turns about the middle of its mounting face. `face` is the way
 * its visible side looks and `top` where its top points, both in the room:
 * on a wall or a tray's side the face looks out and the top up; under a
 * ceiling or a tray the face looks down and the top points where the tile's
 * front does. The tilt then turns the whole device about its mounting.
 */
export interface MountSpot {
  kind: "wall" | "ceiling" | "tray-under" | "tray-side"
  /** On the ceiling, the wall or the tray, where the hardware is fixed. */
  fixed: THREE.Vector3
  /** The middle of the device's mounting face: the end of the pole. */
  at: THREE.Vector3
  /** Straight out of what it is fixed to. */
  out: THREE.Vector3
  face: THREE.Vector3
  top: THREE.Vector3
  /** The pole's length (m), 0 without one. */
  pole: number
  /** The whole device turned at its mounting (rad). */
  tilt: number
}

interface Size {
  w: number
  h: number
  d: number
}

/** The clip plate's thickness under or beside a tray (m). */
export const PLATE_T_M = 0.004
/** How far past a tile's own edge a wall may be and still carry it (m). */
const WALL_REACH_M = 0.4
/** The body of a hanging device with no model and no recorded size (m),
 * upright, its back on the mounting. */
export const DEFAULT_BODY: Size = { w: 0.15, h: 0.15, d: 0.08 }
/** The same for a camera, drawn as a small dome (mount-dome.ts). */
export const CAMERA_BODY: Size = { w: 0.12, h: 0.12, d: 0.08 }

const DOWN = new THREE.Vector3(0, -1, 0)
const UP = new THREE.Vector3(0, 1, 0)

/** Which side of an upright device lies against its mounting. `back`: the
 * front looks out (a wall unit, a camera, an access point modelled
 * standing). `base`: it was modelled lying, its visible side up. `top`: a
 * rack unit hangs the right way up by its lid. */
export type Lie = "back" | "base" | "top"

export function lieOf(
  dev: Pick<SceneFloorDevice, "u_height"> | null,
  size: Size,
  kind: MountSpot["kind"]
): Lie {
  if (size.h >= 0.6 * Math.min(size.w, size.d)) return "back"
  if (!dev || !(dev.u_height > 0)) return "base"
  return kind === "ceiling" || kind === "tray-under" ? "top" : "back"
}

/** How far a tilted device's mounting face stands off what it hangs on, so
 * that no edge of it goes in (m). */
export function standoffM(spot: Pick<MountSpot, "tilt">, size: Size, lie: Lie) {
  return ((lie === "back" ? size.h : size.d) / 2) * Math.sin(spot.tilt)
}

/** The wall a tile hangs on: the nearest within reach, one its front looks
 * away from winning over another as near. `null`: no wall there. */
function wallAt(
  scene: Pick<ScenePayload, "plan" | "walls">,
  centre: [number, number],
  front: [number, number],
  halfDepth: number
): { at: [number, number]; normal: [number, number] } | null {
  const c = cellM(scene.plan)
  let best: {
    score: number
    at: [number, number]
    normal: [number, number]
  } | null = null
  for (const wall of scene.walls ?? []) {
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
export function mountSpot(
  scene: Pick<ScenePayload, "plan" | "walls" | "trays" | "raised_floors">,
  tile: SceneTile
): MountSpot | null {
  if (!isMounted(tile)) return null
  const { plan } = scene
  const pose = tileWorldPose(plan, tile)
  const front: [number, number] = [-Math.sin(pose.rotY), -Math.cos(pose.rotY)]
  const ahead = new THREE.Vector3(front[0], 0, front[1])
  const trays = scene.trays ?? []
  const areas = scene.raised_floors ?? []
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

  let kind: MountSpot["kind"]
  let fixed: THREE.Vector3
  let out: THREE.Vector3
  let at: THREE.Vector3
  let pole = 0
  let plate = 0
  if (tile.mount === "wall") {
    kind = "wall"
    const wall = wallAt(scene, pose.centre, front, pose.local.d / 2)
    const p = wall?.at ?? pose.centre
    fixed = new THREE.Vector3(p[0], y, p[1])
    out = wall
      ? new THREE.Vector3(wall.normal[0], 0, wall.normal[1])
      : ahead.clone()
    at = fixed.clone()
  } else {
    let [x, z] = pose.centre
    let top = mm(plan.ceiling_mm)
    kind = "ceiling"
    let side: THREE.Vector3 | null = null
    if (tray) {
      const hit = nearestOn(tray.points, [x / c, z / c])
      top = trayElevationM(plan, tray, areas)
      plate = PLATE_T_M
      kind = "tray-under"
      if (hit) {
        ;[x, z] = [hit.at[0] * c, hit.at[1] * c]
        if (tile.mount_side === "left" || tile.mount_side === "right") {
          const [a, b] = [tray.points[hit.seg], tray.points[hit.seg + 1]]
          const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1
          // Left as seen along the run, on a plan whose y points down.
          const s = tile.mount_side === "left" ? 1 : -1
          side = new THREE.Vector3(
            (s * (b[1] - a[1])) / len,
            0,
            (-s * (b[0] - a[0])) / len
          )
        }
      }
    }
    if (side) {
      kind = "tray-side"
      out = side
      fixed = new THREE.Vector3(x, top, z).addScaledVector(
        side,
        tray ? trayBoxM(tray).w / 2 : 0
      )
      at = fixed.clone()
    } else {
      out = DOWN.clone()
      fixed = new THREE.Vector3(x, tray ? top - TRAY_H_M / 2 : top, z)
      pole = Math.max(0, mm(tile.mount_drop_mm ?? 0))
      at = fixed.clone()
      at.y = pole ? Math.max(0, fixed.y - pole) : fixed.y
    }
    if (!pole) at.addScaledVector(out, plate)
  }
  const flat = kind === "ceiling" || kind === "tray-under"
  const face0 = out.clone()
  const top0 = flat ? ahead : UP.clone()
  // A device looking down tilts up towards its front; one looking out
  // tilts down.
  const cos = Math.cos(tilt)
  const sin = Math.sin(tilt)
  const face = flat
    ? face0.clone().multiplyScalar(cos).addScaledVector(top0, sin)
    : face0.clone().multiplyScalar(cos).addScaledVector(DOWN, sin)
  const top = flat
    ? top0.clone().multiplyScalar(cos).addScaledVector(face0, -sin)
    : top0.clone().multiplyScalar(cos).addScaledVector(face0, sin)
  return { kind, fixed, at, out, face, top, pole, tilt }
}

/** From the device's upright frame - centred, standing on y = 0, front on
 * -Z, as the floor draws it - to its place in the room. */
export function mountMatrix(
  spot: Pick<MountSpot, "at" | "face" | "top">,
  size: Size,
  lie: Lie
): THREE.Matrix4 {
  const right = new THREE.Vector3().crossVectors(spot.top, spot.face)
  const flip = right.clone().negate()
  // The images of the upright X, Y and Z axes, and the mounting face's
  // middle in the upright frame.
  const [x, y, z, mid] =
    lie === "back"
      ? [
          flip,
          spot.top,
          spot.face.clone().negate(),
          [0, size.h / 2, size.d / 2],
        ]
      : lie === "base"
        ? [right, spot.face, spot.top.clone().negate(), [0, 0, 0]]
        : [
            flip,
            spot.face.clone().negate(),
            spot.top.clone().negate(),
            [0, size.h, 0],
          ]
  const m = new THREE.Matrix4().makeBasis(x, y, z)
  const off = new THREE.Vector3(...mid).applyMatrix4(m)
  return m.setPosition(spot.at.clone().sub(off))
}

/** The room matrix of a hanging tile's device drawn at `size`. */
export function deviceMountMatrix(
  spot: MountSpot,
  dev: Pick<SceneFloorDevice, "u_height"> | null,
  size: Size
): THREE.Matrix4 {
  const lie = lieOf(dev, size, spot.kind)
  const at = spot.at
    .clone()
    .addScaledVector(spot.out, standoffM(spot, size, lie))
  return mountMatrix({ at, face: spot.face, top: spot.top }, size, lie)
}

/** Where a device's camera is and which way it looks: from the middle of
 * the visible side of the device at the end of its pole. The one place a
 * cone's start comes from; a model that names its lens can answer here. */
export function cameraEye(
  spot: MountSpot,
  dev: Pick<SceneFloorDevice, "u_height"> | null,
  size: Size
): { at: THREE.Vector3; dir: THREE.Vector3 } {
  const lie = lieOf(dev, size, spot.kind)
  return {
    at: spot.at
      .clone()
      .addScaledVector(spot.out, standoffM(spot, size, lie))
      .addScaledVector(spot.face, lie === "back" ? size.d : size.h),
    dir: spot.face.clone(),
  }
}

const measured = (d: SceneFloorDevice) =>
  !!(d.width_mm || d.height_mm || d.depth_mm)

/** Whether a hanging tile draws the plain camera: one whose device has no
 * recorded size. Rack units say nothing about a camera's size. */
export const isPlainCamera = (
  tile: Pick<SceneTile, "device" | "has_fov">
): boolean => !!tile.has_fov && !(tile.device && measured(tile.device))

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
  dev: Pick<SceneFloorDevice, "width_mm" | "height_mm" | "depth_mm">,
  native: readonly [number, number, number]
): ReturnType<typeof modelTargetM> {
  const own = modelTargetM(dev)
  const largest = Math.max(...native)
  if (own || (largest > 0.02 && largest < 2)) return own
  return { w: 0.2, h: 0.2, d: 0.2 }
}

/** Where to stand to look at a hanging device: out along its face, on its
 * front side and below it when it looks down. */
export function mountViewpoint(
  spot: MountSpot,
  size: Size
): { target: THREE.Vector3; position: THREE.Vector3 } {
  const reach = Math.max(1.1, Math.max(size.w, size.h, size.d) * 5)
  const flat = spot.kind === "ceiling" || spot.kind === "tray-under"
  const dir = flat
    ? spot.top.clone().setY(0).normalize().addScaledVector(DOWN, 0.7)
    : spot.out.clone().addScaledVector(DOWN, 0.15)
  const position = spot.at.clone().addScaledVector(dir.normalize(), reach)
  position.y = Math.max(0.2, position.y)
  return { target: spot.at.clone(), position }
}

/** Where a hanging device's name floats: under one that looks down, over
 * one that looks out. */
export function mountLabelAt(spot: MountSpot, size: Size): THREE.Vector3 {
  const flat = spot.kind === "ceiling" || spot.kind === "tray-under"
  const at = spot.at.clone()
  if (flat) at.y -= Math.min(size.w, size.h, size.d) + 0.14
  else {
    at.y += Math.max(size.h, size.d) / 2 + 0.14
    at.addScaledVector(spot.out, size.d / 2)
  }
  return at
}

/** The view of a hanging tile, as the room flies to it; null for one that
 * stands. */
export function hungView(
  scene: ScenePayload,
  tile: SceneTile
): {
  target: [number, number, number]
  position: [number, number, number]
} | null {
  const spot = mountSpot(scene, tile)
  if (!spot) return null
  const to = mountViewpoint(spot, mountBody(tile))
  return { target: to.target.toArray(), position: to.position.toArray() }
}

/** Where every hanging tile's cone starts, by tile. */
export function cameraEyes(
  scene: ScenePayload
): Map<string, [number, number, number]> {
  const out = new Map<string, [number, number, number]>()
  for (const t of scene.tiles) {
    const spot = mountSpot(scene, t)
    if (spot)
      out.set(
        t.id,
        cameraEye(spot, t.device ?? null, mountBody(t)).at.toArray()
      )
  }
  return out
}
