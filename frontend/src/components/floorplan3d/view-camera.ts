import type { ModelView } from "@/lib/api"
import type { V3 } from "@/lib/model-ports"

/**
 * Where the camera stands for a view with moving parts: a named side, at the
 * distance that shows the box it looks at, or the place an empty in the model
 * says. Pure maths in the viewer's frame: the model stands on the origin,
 * front on −Z, up +Y; left and right are seen from the front.
 */

/** The ways to look, from the thing toward the camera. */
const SIDES: Record<NonNullable<ModelView["camera"]>, V3> = {
  front: [0, 0, -1],
  rear: [0, 0, 1],
  // A hair to the front: the rear is up on screen, and the orbit keeps +Y up.
  top: [0, 1, -0.001],
  left: [1, 0, 0],
  right: [-1, 0, 0],
  "front-high": [0.3, 0.75, -0.8],
  "rear-high": [-0.3, 0.75, 0.8],
}

/** Room round the box, as a share of the distance. */
const MARGIN = 1.15

export interface ViewShot {
  /** What the camera looks at: the open view's box (m). */
  min: V3
  max: V3
  camera: NonNullable<ModelView["camera"]> | { at: V3; along: V3 }
}

const sub = (a: V3, b: V3): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
const dot = (a: V3, b: V3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
const add = (a: V3, b: V3, k: number): V3 => [
  a[0] + b[0] * k,
  a[1] + b[1] * k,
  a[2] + b[2] * k,
]
const unit = (a: V3): V3 => {
  const n = Math.hypot(...a) || 1
  return [a[0] / n, a[1] / n, a[2] / n]
}
const cross = (a: V3, b: V3): V3 => [
  a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2],
  a[0] * b[1] - a[1] * b[0],
]

/** The perspective camera for `shot`: `fov` its vertical angle in degrees,
 * `aspect` the canvas's width over its height. */
export function shotCamera(
  shot: ViewShot,
  fov: number,
  aspect: number
): { position: V3; target: V3 } {
  const { min, max, camera } = shot
  const center: V3 = [
    (min[0] + max[0]) / 2,
    (min[1] + max[1]) / 2,
    (min[2] + max[2]) / 2,
  ]
  if (typeof camera !== "string") {
    // The orbit turns about the point ahead that is nearest to the box.
    const d = Math.max(dot(sub(center, camera.at), camera.along), 0.02)
    return { position: camera.at, target: add(camera.at, camera.along, d) }
  }
  const out = unit(SIDES[camera])
  const right = unit(cross([0, 1, 0], out))
  const up = cross(out, right)
  const tanV = Math.tan((fov * Math.PI) / 360)
  const tanH = tanV * Math.max(aspect, 0.1)
  let dist = 0
  for (const x of [min[0], max[0]])
    for (const y of [min[1], max[1]])
      for (const z of [min[2], max[2]]) {
        const c = sub([x, y, z], center)
        const need = Math.max(
          Math.abs(dot(c, right)) / tanH,
          Math.abs(dot(c, up)) / tanV
        )
        dist = Math.max(dist, need * MARGIN + dot(c, out))
      }
  return { position: add(center, out, Math.max(dist, 0.02)), target: center }
}
