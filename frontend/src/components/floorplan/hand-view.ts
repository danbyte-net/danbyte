import type {
  CameraAim,
  CameraDoc,
  CameraJoint,
  FloorPlanTile,
  FloorPlanWall,
  HandView,
} from "@/lib/api"

import type { ScenePayload, SceneTile } from "../floorplan3d/world"

import { AIM_FIELD, cameraFrame, jointAngle, jointAt } from "./camera-pose"
import type { CameraBody } from "./camera-pose"
import { fovByHand, frameTile, tileFov, viewRoom } from "./camera-view"
import type { ViewOptions } from "./camera-view"
import { mountFrame } from "./mount-frame"
import type { Frame, FrameRoom, FrameTile } from "./mount-frame"
import { dot, turned, unit } from "./vec"
import type { Vec3 } from "./vec"

/**
 * A camera whose view is set by hand looks there: its joints are turned to
 * the middle of that view, as far as they go, so the model and its cone
 * always agree. Nothing of it is stored - the direction and reach on the
 * tile say it. The room gets it through `aimedScene`, before anything is
 * drawn; the device's page through its `floor_pose.view` (api/mounting.py).
 */

/** What the turn needs of a camera, in its device's upright frame with
 * every joint at 0: a model's anchors, or read from the model itself. */
export interface Turnable {
  joints: readonly Pick<
    CameraJoint,
    "name" | "a" | "min" | "max" | "endless" | "rest"
  >[]
  /** The way its lens looks. */
  look: Vec3
}

const RAD = Math.PI / 180

export function turnableOf(doc: CameraDoc | null | undefined): Turnable | null {
  const look = doc?.lenses.find((l) => l.n)?.n
  return doc?.joints.length && look ? { joints: doc.joints, look } : null
}

/** The way over the floor and down that a view set by hand looks: `turn`
 * degrees clockwise of the device's front (-Z), `down` below level. */
export function viewDirection({ turn, down }: HandView): Vec3 {
  const flat = Math.cos(down * RAD)
  return [
    Math.sin(turn * RAD) * flat,
    -Math.sin(down * RAD),
    -Math.cos(turn * RAD) * flat,
  ]
}

/** The aim that brings the lens nearest to looking `to` (in the device's
 * upright frame). The picture's own rotation stays as it is. */
export function aimToward(cam: Turnable, aim: CameraAim, to: Vec3): CameraAim {
  const want = unit(to)
  const range = (name: "pan" | "tilt") => {
    const j = cam.joints.find((x) => x.name === name)
    const [lo, hi] = !j ? [0, 0] : j.endless ? [-180, 180] : [j.min, j.max]
    return { j, lo, hi }
  }
  const pan = range("pan")
  const tilt = range("tilt")
  const look = (p: number, t: number): Vec3 => {
    let v = cam.look
    // The inner turn first: roll, then tilt, then pan.
    for (let i = cam.joints.length - 1; i >= 0; i--) {
      const j = cam.joints[i]
      const deg = j.name === "pan" ? p : j.name === "tilt" ? t : jointAt(j, aim)
      v = turned(v, unit(j.a), deg * RAD)
    }
    return v
  }
  // Of two ways that look as well, the one turned less.
  const miss = (p: number, t: number) =>
    -dot(look(p, t), want) + 1e-7 * (Math.abs(p) + Math.abs(t))
  let best = { p: 0, t: 0, m: Infinity }
  const attempt = (p: number, t: number) => {
    p = Math.max(pan.lo, Math.min(pan.hi, p))
    t = Math.max(tilt.lo, Math.min(tilt.hi, t))
    const m = miss(p, t)
    if (m < best.m) best = { p, t, m }
  }
  const STEP = 15
  for (let p = pan.lo; p < pan.hi + STEP; p += STEP)
    for (let t = tilt.lo; t < tilt.hi + STEP; t += STEP) attempt(p, t)
  for (let s = STEP / 2; s > 0.02; s /= 2)
    for (let again = true; again;) {
      const { p, t, m } = best
      for (const dp of [-s, 0, s])
        for (const dt of [-s, 0, s]) if (dp || dt) attempt(p + dp, t + dt)
      again = best.m < m
    }
  return {
    aim_pan: pan.j ? jointAngle(pan.j, best.p) : aim.aim_pan,
    aim_tilt: tilt.j ? jointAngle(tilt.j, best.t) : aim.aim_tilt,
    aim_roll: aim.aim_roll,
  }
}

/** A direction in the room as the device's frame has it. */
const inFrame = (f: Frame, v: Vec3): Vec3 => [
  dot(v, f.x),
  dot(v, f.y),
  dot(v, f.z),
]

/** The aim of a tile's camera that looks at a view set by hand, or null
 * when nothing was set, it sees all round, or it can't be turned. */
export function handAim(
  scene: ScenePayload,
  tile: SceneTile
): CameraAim | null {
  if (!tile.has_fov || !fovByHand(tile) || tile.fov_ptz) return null
  const dev = tile.device
  if (!dev?.camera) return null
  return aimAtView(scene, tile, tileFov(tile), {
    camera: dev.camera,
    size_mm: dev,
    u_height: dev.u_height,
  })
}

function aimAtView(
  room: FrameRoom,
  tile: FrameTile,
  fov: ReturnType<typeof tileFov>,
  body: CameraBody
): CameraAim | null {
  const cam = turnableOf(body.camera)
  if (!cam) return null
  const height = mountFrame(room, tile)?.at[1] ?? 0
  const middle = (fov.distance * room.plan.cell_mm) / 2000
  const to = viewDirection({
    turn: fov.direction,
    down: Math.atan2(height, middle) / RAD,
  })
  const { frame } = cameraFrame(room, tile, body)
  return aimToward(cam, tile, inFrame(frame, to))
}

/** The same for a tile of the plan being edited: how its camera is turned
 * now, for the inspector. */
export function planHandAim(
  tile: FloorPlanTile,
  walls: readonly FloorPlanWall[],
  opts: ViewOptions
): CameraAim | null {
  const camera = tile.linked?.camera
  if (!camera || !fovByHand(tile) || tile.fov_ptz) return null
  return aimAtView(viewRoom(walls, opts), frameTile(tile), tileFov(tile), {
    camera,
    size_mm: tile.linked?.size_mm,
  })
}

const aimed = new WeakMap<SceneTile, { aim: CameraAim; out: SceneTile }>()

/** The room with every such camera turned to its view. What did not change
 * keeps its object. */
export function aimedScene<T extends ScenePayload | undefined>(scene: T): T {
  if (!scene) return scene
  let any = false
  const tiles = scene.tiles.map((tile) => {
    const aim = handAim(scene, tile)
    if (!aim) return tile
    any = true
    const was = aimed.get(tile)
    if (was && Object.values(AIM_FIELD).every((k) => was.aim[k] === aim[k]))
      return was.out
    const out = { ...tile, ...aim }
    aimed.set(tile, { aim, out })
    return out
  })
  return any ? { ...scene, tiles } : scene
}
