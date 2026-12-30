import * as THREE from "three"

import { cameraPose } from "../floorplan/camera-pose"
import {
  deviceMountFrame,
  lieOf,
  mountBody,
  mountFrame,
  standoffM,
} from "../floorplan/mount-frame"
import type {
  Frame,
  HungDevice,
  MountFrame,
  Size,
} from "../floorplan/mount-frame"

import type { SceneFloorDevice, ScenePayload, SceneTile } from "./world"

export {
  CAMERA_BODY,
  DEFAULT_BODY,
  PLATE_T_M,
  hungModelTargetM,
  isPlainCamera,
  lieOf,
  mountBody,
  standoffM,
} from "../floorplan/mount-frame"

/** A tile's mounting (floorplan/mount-frame.ts) in three.js's vectors. */
export type MountSpot = Omit<
  MountFrame,
  "fixed" | "at" | "out" | "face" | "top"
> &
  Record<"fixed" | "at" | "out" | "face" | "top", THREE.Vector3> & {
    frame: MountFrame
  }

const DOWN = new THREE.Vector3(0, -1, 0)
const v3 = (a: readonly [number, number, number]) => new THREE.Vector3(...a)

/** The mounting of a tile in the room, or null on the floor. */
export function mountSpot(
  scene: Pick<ScenePayload, "plan" | "walls" | "trays" | "raised_floors">,
  tile: SceneTile
): MountSpot | null {
  const frame = mountFrame(scene, tile)
  return frame && spotOf(frame)
}

export function spotOf(frame: MountFrame): MountSpot {
  return {
    ...frame,
    fixed: v3(frame.fixed),
    at: v3(frame.at),
    out: v3(frame.out),
    face: v3(frame.face),
    top: v3(frame.top),
    frame,
  }
}

export const frameMatrix = (f: Frame): THREE.Matrix4 =>
  new THREE.Matrix4().makeBasis(v3(f.x), v3(f.y), v3(f.z)).setPosition(...f.o)

/** The room matrix of a hanging tile's device drawn at `size`. */
export function deviceMountMatrix(
  spot: MountSpot,
  dev: HungDevice | null,
  size: Size
): THREE.Matrix4 {
  return frameMatrix(deviceMountFrame(spot.frame, dev, size))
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

/** Where every hanging tile's cone starts, by tile: at the lens of a model
 * that has one. */
export function cameraEyes(
  scene: ScenePayload
): Map<string, [number, number, number]> {
  const out = new Map<string, [number, number, number]>()
  for (const t of scene.tiles) {
    const spot = mountSpot(scene, t)
    if (!spot) continue
    const dev = t.device
    const lens =
      dev?.camera?.lenses.some((l) => l.p) &&
      cameraPose(scene, t, {
        camera: dev.camera,
        size_mm: dev,
        u_height: dev.u_height,
      }).lenses.at(0)
    out.set(
      t.id,
      lens ? lens.eye : cameraEye(spot, dev ?? null, mountBody(t)).at.toArray()
    )
  }
  return out
}
