import * as THREE from "three"

import type { ModelView } from "@/lib/api"

import { keepClips } from "./part-rig"

/**
 * A small model with parts that move, for the tests: a box with a lid that
 * slides to the rear (+Z here is the front, as a model is authored) and a
 * cage behind the front that turns up about its rear edge, with a bay, a
 * port and a light in it.
 */

const HALF = Math.PI / 2

function node(
  name: string,
  parent: THREE.Object3D,
  at: [number, number, number] = [0, 0, 0],
  turn: [number, number, number] = [0, 0, 0]
): THREE.Object3D {
  const o = new THREE.Object3D()
  o.name = name.replace(/[:.\s]/g, "_")
  o.userData.gltfName = name
  o.position.set(...at)
  o.rotation.set(...turn)
  parent.add(o)
  return o
}

function box(parent: THREE.Object3D, size: [number, number, number]) {
  const m = new THREE.Mesh(
    new THREE.BoxGeometry(...size),
    new THREE.MeshStandardMaterial()
  )
  parent.add(m)
  return m
}

export const CAGE_AXIS = [0, 0.01, -0.4] as const

export function movingModel(): THREE.Group {
  const root = new THREE.Group()
  const shell = node("Shell", root, [0, 0.04, -0.35])
  box(shell, [0.44, 0.08, 0.7])
  const front = node("bay:Drive 0", root, [0, 0.03, 0])
  box(node("empty:Drive 0", root, [0, 0.03, 0]), [0.1, 0.02, 0.001])
  front.updateMatrix()

  const lid = node("part:Lid", root, [0, 0.08, -0.35])
  box(lid, [0.44, 0.002, 0.5])
  // Local +Y along -Z: a positive slide goes to the rear.
  node("axis", lid, [0, 0, 0], [-HALF, 0, 0])

  const cage = node("part:Mid Bay", root, [...CAGE_AXIS])
  box(cage, [0.4, 0.06, 0.12]).position.set(0, 0.03, 0.06)
  // Local +Y along -X: a positive turn lifts the front of the cage.
  node("axis.001", cage, [0, 0, 0], [0, 0, HALF])
  node("bay:Drive 12", cage, [0.05, 0.02, 0.12])
  box(node("empty:Drive 12", cage, [0.05, 0.02, 0.12]), [0.1, 0.02, 0.002])
  // Local +Y (the way out of a port) along +Z.
  node("port:Mid", cage, [-0.1, 0.02, 0.12], [HALF, 0, 0])
  box(node("led:MID", cage, [-0.1, 0.05, 0.12]), [0.005, 0.005, 0.001])

  node("view:eye", root, [0, 0.7, -1.2], [-HALF * 1.6, 0, 0])
  keepClips(root, [openClip(lid, cage)])
  root.updateMatrixWorld(true)
  return root
}

/** What Blender exports for "Open": keys from 1/24 s, the lid back and the
 * cage up, 1 s long. */
function openClip(lid: THREE.Object3D, cage: THREE.Object3D) {
  const times = [1 / 24, 13 / 24, 25 / 24]
  const up = new THREE.Quaternion().setFromAxisAngle(
    new THREE.Vector3(-1, 0, 0),
    THREE.MathUtils.degToRad(28)
  )
  const still = new THREE.Quaternion()
  return new THREE.AnimationClip("Open", 25 / 24, [
    new THREE.VectorKeyframeTrack(`${lid.name}.position`, times, [
      ...[0, 0.08, -0.35],
      ...[0, 0.08, -0.6],
      ...[0, 0.08, -0.6],
    ]),
    new THREE.QuaternionKeyframeTrack(`${cage.name}.quaternion`, times, [
      ...still.toArray(),
      ...still.toArray(),
      ...up.toArray(),
    ]),
  ])
}

/** The same view, its parts moved by the animation. */
export const PLAYED: ModelView = {
  id: "played",
  name: "Mid bay",
  camera: "front-high",
  look_at: "Mid Bay",
  play: "Open",
}

export const MID_BAY: ModelView = {
  id: "mid-bay",
  name: "Mid bay",
  camera: "front-high",
  look_at: "Mid Bay",
  move: [
    { part: "Lid", slide: 250, hide: true },
    { part: "Mid Bay", turn: 28, step: 2 },
  ],
}

export const LID: ModelView = {
  id: "lid",
  name: "Lid",
  move: [{ part: "Lid", slide: 250 }],
}
