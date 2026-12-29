import type { CameraAim, CameraDoc, CameraJoint } from "@/lib/api"

import {
  mm,
  modelScale,
  modelTargetM,
  tileWorldPose,
} from "../floorplan3d/world"

import {
  deviceMountFrame,
  frameDir,
  framePoint,
  hungModelTargetM,
  lieOf,
  mountBody,
  mountFrame,
} from "./mount-frame"
import type { Frame, FrameRoom, FrameTile, Size } from "./mount-frame"
import { add, sub, turned, unit } from "./vec"
import type { Vec3 } from "./vec"

/**
 * Where a camera's lenses are in the room and which way they look
 * (docs/architecture/floor-plans.md, "Cameras"): the device as it is
 * mounted, its joints turned to the aim, then the lens its model names. The
 * plan and the 3D room both read `lensPoses`.
 */

export const JOINTS = ["pan", "tilt", "roll"] as const
export type JointName = (typeof JOINTS)[number]
export const AIM_FIELD = {
  pan: "aim_pan",
  tilt: "aim_tilt",
  roll: "aim_roll",
} as const satisfies Record<JointName, keyof CameraAim>

const RAD = Math.PI / 180

/** An angle a joint can take, to a tenth of a degree: wrapped when it turns
 * endlessly, else kept within its limits. */
export function jointAngle(
  j: Pick<CameraJoint, "min" | "max" | "endless">,
  deg: number
): number {
  const v = j.endless
    ? ((((deg + 180) % 360) + 360) % 360) - 180
    : Math.max(j.min, Math.min(j.max, deg))
  return Math.round(v * 10) / 10
}

/** Where a joint is: its aim, else its rest. */
export const jointAt = (
  j: Pick<CameraJoint, "name" | "rest">,
  aim: CameraAim
): number => aim[AIM_FIELD[j.name]] ?? j.rest

/** The degrees every joint of a camera is at. */
export function aimOf(
  doc: Pick<CameraDoc, "joints"> | null | undefined,
  aim: CameraAim
): Partial<Record<JointName, number>> {
  return Object.fromEntries(
    (doc?.joints ?? []).map((j) => [j.name, jointAt(j, aim)])
  )
}

export interface LensPose {
  name: string
  /** In the room, metres. */
  eye: Vec3
  look: Vec3
  up: Vec3
  /** Degrees across and up/down. */
  h: number
  v: number
}

/** A joint as it stands in the room: what its handle turns about. */
export interface JointPose {
  joint: CameraJoint
  at: Vec3
  axis: Vec3
  deg: number
}

export interface CameraPose {
  lenses: LensPose[]
  joints: JointPose[]
}

/** A device's size and shape as far as its lens needs them. */
export interface CameraBody {
  camera: CameraDoc
  size_mm?: {
    width_mm?: number | null
    height_mm?: number | null
    depth_mm?: number | null
  } | null
  u_height?: number
}

/** The device's drawn size (m), as the room draws it. */
export function cameraSize(
  body: CameraBody,
  footprint: { w: number; d: number },
  hangs: boolean
): Size {
  const dev = {
    width_mm: body.size_mm?.width_mm ?? null,
    height_mm: body.size_mm?.height_mm ?? null,
    depth_mm: body.size_mm?.depth_mm ?? null,
  }
  const b = body.camera.bounds
  if (b) {
    const fit = body.camera.fit ?? "auto"
    const k = modelScale(
      b,
      hangs ? hungModelTargetM(dev, b) : modelTargetM(dev, footprint),
      fit
    )
    return { w: b[0] * k, h: b[1] * k, d: b[2] * k }
  }
  const plain = mountBody({ has_fov: true })
  return {
    w: dev.width_mm ? mm(dev.width_mm) : plain.w,
    h: dev.height_mm ? mm(dev.height_mm) : plain.h,
    d: dev.depth_mm ? mm(dev.depth_mm) : plain.d,
  }
}

/** The lenses and joints in a device's own upright frame (m), its joints
 * turned to `aim`. */
export function localCamera(
  doc: CameraDoc,
  aim: CameraAim,
  size: Size
): CameraPose {
  const place = (p: Vec3): Vec3 => [
    (p[0] - 0.5) * size.w,
    p[1] * size.h,
    (p[2] - 0.5) * size.d,
  ]
  // Each joint is inside the one before it: the inner turn comes first.
  const turns = doc.joints.map((joint) => ({
    joint,
    at: place(joint.p),
    axis: unit(joint.a),
    deg: jointAt(joint, aim),
  }))
  const joints = turns.map((t, i) => {
    let { at, axis } = t
    for (let k = i - 1; k >= 0; k--) {
      const o = turns[k]
      at = add(turned(sub(at, o.at), o.axis, o.deg * RAD), o.at)
      axis = turned(axis, o.axis, o.deg * RAD)
    }
    return { ...t, at, axis }
  })
  const lenses = doc.lenses.map((l) => {
    let eye: Vec3 = l.p ? place(l.p) : [0, size.h / 2, -size.d / 2]
    let look: Vec3 = l.n ?? [0, 0, -1]
    let up: Vec3 = l.u ?? [0, 1, 0]
    if (l.p)
      for (let k = turns.length - 1; k >= 0; k--) {
        const { at, axis, deg } = turns[k]
        eye = add(turned(sub(eye, at), axis, deg * RAD), at)
        look = turned(look, axis, deg * RAD)
        up = turned(up, axis, deg * RAD)
      }
    return { name: l.name, eye, look, up, h: l.h, v: l.v }
  })
  return { lenses, joints }
}

/** The frame of a device standing on the floor in the middle of its tile. */
function floorFrame(room: FrameRoom, tile: FrameTile): Frame {
  const { centre, rotY } = tileWorldPose(room.plan, tile)
  const [c, s] = [Math.cos(rotY), Math.sin(rotY)]
  return {
    x: [c, 0, -s],
    y: [0, 1, 0],
    z: [s, 0, c],
    o: [centre[0], 0, centre[1]],
  }
}

/** A placed camera's device in the room: its upright frame and drawn size. */
export function cameraFrame(
  room: FrameRoom,
  tile: FrameTile,
  body: CameraBody
) {
  const spot = mountFrame(room, tile)
  const { local } = tileWorldPose(room.plan, tile)
  const size = cameraSize(body, local, !!spot)
  const frame = spot
    ? deviceMountFrame(
        spot,
        { u_height: body.u_height ?? 0, camera: body.camera },
        size
      )
    : floorFrame(room, tile)
  return { spot, size, frame }
}

/** A placed camera's lenses and joints in the room. */
export function cameraPose(
  room: FrameRoom,
  tile: FrameTile,
  body: CameraBody
): CameraPose {
  const { spot, size, frame } = cameraFrame(room, tile, body)
  const at = localCamera(body.camera, tile, size)
  const lying =
    !!spot &&
    lieOf({ u_height: body.u_height ?? 0 }, size, spot.kind) !== "back"
  return {
    joints: at.joints.map((j) => ({
      ...j,
      at: framePoint(frame, j.at),
      axis: frameDir(frame, j.axis),
    })),
    lenses: at.lenses.map((l, i) => {
      // A lens the model does not place looks out of the visible side.
      if (lying && !body.camera.lenses[i].p)
        return {
          ...l,
          eye: add(spot.at, spot.face, size.h),
          look: spot.face,
          up: spot.top,
        }
      return {
        ...l,
        eye: framePoint(frame, l.eye),
        look: frameDir(frame, l.look),
        up: frameDir(frame, l.up),
      }
    }),
  }
}
