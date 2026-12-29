import * as THREE from "three"

import type { CameraAim } from "@/lib/api"
import { AIM_FIELD, JOINTS } from "@/components/floorplan/camera-pose"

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
    const name = String(data.danbyte_axis ?? "").replace(/^\+/, "")
    const axis = AXES[name.replace(/^-/, "")] as
      [number, number, number] | undefined
    if (!axis) return
    const deg = Number(aim?.[AIM_FIELD[joint]] ?? data.danbyte_rest ?? 0) || 0
    // As the file has it: every turn starts from there.
    data.jointBase ??= o.quaternion.toArray()
    const turn = new THREE.Quaternion().setFromAxisAngle(
      new THREE.Vector3(...axis),
      THREE.MathUtils.degToRad(name.startsWith("-") ? -deg : deg)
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
