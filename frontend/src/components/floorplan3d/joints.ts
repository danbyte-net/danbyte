import * as THREE from "three"

import type { CameraAim, DeviceFloorPose } from "@/lib/api"
import { AIM_FIELD, JOINTS } from "@/components/floorplan/camera-pose"
import { aimToward, viewDirection } from "@/components/floorplan/hand-view"
import type { Turnable } from "@/components/floorplan/hand-view"

import { whileClosed } from "./part-rig"

/**
 * The joints of a camera's model (docs/dcim/model-packs/format.md): its
 * `joint:pan`, `joint:tilt` and `joint:roll` nodes, turned in place about
 * their own axis. Every drawing of a model goes through here - a model just
 * loaded stands at its rest, a placed camera is turned to its aim - so near
 * and far copies, the room and the device page agree. A joint may sit in a
 * part that moves and have such a part in it: the parts are measured again
 * for where the joints now stand (part-rig).
 */

const AXES: Record<string, [number, number, number]> = {
  x: [1, 0, 0],
  y: [0, 1, 0],
  z: [0, 0, 1],
}

/** `tiltsToBottom` (floorplan/mount-frame.ts) read from the model itself;
 * `up` is the model's way up, in its own frame. */
export function modelTiltsToBottom(
  scene: THREE.Object3D,
  up: THREE.Vector3
): boolean {
  let tilt: THREE.Object3D | null = null
  scene.traverse((o) => {
    if (o.userData.gltfName === "joint:tilt") tilt = o
  })
  if (!tilt) return false
  const { danbyte_min: lo, danbyte_max: hi } = (tilt as THREE.Object3D)
    .userData as Record<string, number>
  const root = scene.clone(true)
  turnJoints(root, { aim_pan: 0, aim_tilt: -lo > hi ? lo : hi, aim_roll: 0 })
  root.updateMatrixWorld(true)
  const lens: THREE.Vector3[] = []
  root.traverse((o) => {
    if (/^fov(:|$)/.test(String(o.userData.gltfName)))
      lens.push(new THREE.Vector3(0, 1, 0).transformDirection(o.matrixWorld))
  })
  return lens.length > 0 && lens[0].dot(up) < -0.1
}

/** The joints and lens of a camera's model, standing upright (`rotation`,
 * the fit's) with every joint at 0. */
function turnableModel(
  scene: THREE.Object3D,
  rotation: THREE.Euler
): Turnable | null {
  const root = scene.clone(true)
  turnJoints(root, { aim_pan: 0, aim_tilt: 0, aim_roll: 0 })
  root.updateMatrixWorld(true)
  const upright = (o: THREE.Object3D, v: THREE.Vector3) =>
    v.transformDirection(o.matrixWorld).applyEuler(rotation).toArray()
  const joints: Turnable["joints"][number][] = []
  let look: Turnable["look"] | null = null
  root.traverse((o) => {
    const { gltfName, ...data } = o.userData
    if (typeof gltfName !== "string") return
    if (!look && /^fov(:|$)/.test(gltfName))
      look = upright(o, new THREE.Vector3(0, 1, 0))
    const name = JOINTS.find((j) => gltfName === `joint:${j}`)
    const axis = name && axisOf(data.danbyte_axis)
    if (axis)
      joints.push({
        name,
        a: upright(o, axis),
        min: Number(data.danbyte_min) || 0,
        max: Number(data.danbyte_max) || 0,
        endless: !!data.danbyte_endless,
        rest: Number(data.danbyte_rest) || 0,
      })
  })
  return look && joints.length ? { joints, look } : null
}

/** The aim of a device's model on its own page: as set on the floor plan, or
 * turned to the view set by hand there. `frame` stands the upright device
 * as it hangs; null when it stands on the floor. */
export function poseAim(
  scene: THREE.Object3D,
  rotation: THREE.Euler,
  pose: DeviceFloorPose | null,
  frame: THREE.Matrix4 | null
): CameraAim | null {
  const cam = pose?.view ? turnableModel(scene, rotation) : null
  if (!pose?.view || !cam) return pose
  const to = new THREE.Vector3(...viewDirection(pose.view))
  if (frame) to.transformDirection(frame.clone().invert())
  return aimToward(cam, pose, to.toArray())
}

/** An axis as the file names it (`z`, `-x`), or null. */
function axisOf(raw: unknown): THREE.Vector3 | null {
  const name = String(raw ?? "").replace(/^\+/, "")
  const axis = AXES[name.replace(/^-/, "")] as
    [number, number, number] | undefined
  if (!axis) return null
  return new THREE.Vector3(...axis).multiplyScalar(
    name.startsWith("-") ? -1 : 1
  )
}

/** Turns the joints of `root` to `aim`; without one, to their rest. False
 * when it has none. */
export function turnJoints(
  root: THREE.Object3D,
  aim: CameraAim | null | undefined
): boolean {
  const found: { node: THREE.Object3D; to: THREE.Quaternion }[] = []
  root.traverse((o) => {
    const data = o.userData
    if (typeof data.gltfName !== "string") return
    const joint = JOINTS.find((j) => data.gltfName === `joint:${j}`)
    if (!joint) return
    const axis = axisOf(data.danbyte_axis)
    if (!axis) return
    const deg = Number(aim?.[AIM_FIELD[joint]] ?? data.danbyte_rest ?? 0) || 0
    // As the file has it: every turn starts from there.
    data.jointBase ??= o.quaternion.toArray()
    const turn = new THREE.Quaternion().setFromAxisAngle(
      axis,
      THREE.MathUtils.degToRad(deg)
    )
    found.push({
      node: o,
      to: new THREE.Quaternion().fromArray(data.jointBase).multiply(turn),
    })
  })
  const moved = found.filter((f) => f.node.quaternion.angleTo(f.to) > 1e-5)
  if (moved.length)
    whileClosed(root, () => {
      for (const { node, to } of moved) {
        node.quaternion.copy(to)
        node.updateMatrix()
        node.matrixWorldNeedsUpdate = true
      }
      root.updateMatrixWorld(true)
    })
  return found.length > 0
}
