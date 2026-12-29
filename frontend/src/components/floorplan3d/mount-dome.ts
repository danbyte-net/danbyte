import * as THREE from "three"
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js"

import { CAMERA_BODY } from "./mount-pose"

const PLATE_M = 0.03

let dome: { solid: THREE.BufferGeometry; edges: THREE.BufferGeometry } | null =
  null

/** The plain body of a mounted camera, centred in its box (`CAMERA_BODY`),
 * front on -Z: a round plate against the mounting and half a ball. */
export function cameraDome() {
  if (dome) return dome
  const back = CAMERA_BODY.d / 2
  const plate = new THREE.CylinderGeometry(
    CAMERA_BODY.w / 2,
    CAMERA_BODY.w / 2,
    PLATE_M,
    32
  )
  plate.rotateX(-Math.PI / 2).translate(0, 0, back - PLATE_M / 2)
  const ball = new THREE.SphereGeometry(
    CAMERA_BODY.d - PLATE_M,
    28,
    12,
    0,
    Math.PI * 2,
    0,
    Math.PI / 2
  )
  ball.rotateX(-Math.PI / 2).translate(0, 0, back - PLATE_M)
  const solid = mergeGeometries([plate, ball])
  dome = { solid, edges: new THREE.EdgesGeometry(solid, 40) }
  return dome
}
