import { hungView } from "./mount-pose"
import {
  cabinetBoxM,
  deviceBoxM,
  deviceViewpoint,
  floorBoxAsRackBox,
  floorDeviceBoxM,
  floorTopM,
  rackFootprintM,
  rackViewpoint,
} from "./world"
import type { ScenePayload, SceneTile } from "./world"

export interface Viewpoint {
  target: [number, number, number]
  position: [number, number, number]
}

/** How far off a 19-inch face is seen over its whole width, m. */
const WHOLE_WIDTH_M = 0.62

/** The same look from at least `dist` away. */
function stepBack(vp: Viewpoint, dist: number): Viewpoint {
  const d = vp.position.map((v, i) => v - vp.target[i])
  const k = Math.max(1, dist / Math.hypot(...d))
  return {
    target: vp.target,
    position: vp.target.map((v, i) => v + d[i] * k) as Viewpoint["position"],
  }
}

/** Where to stand to look at the object of a tile, or at one device in its
 * rack (`deviceId`): in front of its face, as a double-click on it goes.
 * Null for a tile that is none of these. */
export function objectViewpoint(
  scene: ScenePayload,
  tile: SceneTile,
  deviceId?: string | null
): Viewpoint | null {
  const { plan } = scene
  if (tile.rack) {
    const { width, depth, height } = rackFootprintM(tile.rack)
    const dev = deviceId
      ? tile.rack.devices.find((d) => d.id === deviceId)
      : undefined
    if (!dev) return rackViewpoint(plan, tile, height, "front")
    const box = deviceBoxM(tile.rack, dev, width, depth)
    const vp = deviceViewpoint(plan, tile, box)
    const face = Math.abs(box.dz) + box.dd / 2
    return stepBack(vp, face + Math.max(WHOLE_WIDTH_M, box.boxH * 2))
  }
  const hung = hungView(scene, tile)
  if (hung) return hung
  if (tile.cabinet)
    return rackViewpoint(plan, tile, cabinetBoxM(tile.cabinet).height, "front")
  if (!tile.device) return null
  const size = floorDeviceBoxM(tile.device) ?? { w: 0.5, h: 0.5, d: 0.5 }
  return deviceViewpoint(
    plan,
    tile,
    floorBoxAsRackBox(size, floorTopM(scene, tile))
  )
}

/** Where to stand to see a whole box (world metres), from a corner above. */
export function boxViewpoint(
  min: [number, number, number],
  max: [number, number, number]
): Viewpoint {
  const target = min.map((v, i) => (v + max[i]) / 2) as Viewpoint["target"]
  const far = Math.max(max[0] - min[0], max[2] - min[2], 2)
  return {
    target,
    position: [
      target[0] + far * 0.45,
      target[1] + far * 0.75,
      target[2] + far * 1.2,
    ],
  }
}
