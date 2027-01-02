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
  effectiveMount,
  sideStripBoxM,
  tileWorldPose,
} from "./world"
import type { SceneDevice, ScenePayload, SceneTile } from "./world"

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

/** The end of its rack a strip hung at the side is reached from. */
export const stripEnd = (dev: Pick<SceneDevice, "face">): "front" | "rear" =>
  dev.face === "front" ? "front" : "rear"

/** How far outside the rack, and how far to the side its outlets face, one
 * stands to see a hung strip, m. */
const STRIP_OUT_M = 1.3
const STRIP_ASIDE_M = 1.1

/** Before the rack's end the strip hangs in, on the side its outlets face. */
function stripViewpoint(
  plan: ScenePayload["plan"],
  tile: SceneTile,
  dev: SceneDevice
): Viewpoint {
  const { width, depth } = rackFootprintM(tile.rack!)
  const s = sideStripBoxM(tile.rack!, dev, width, depth)
  const tops = s.seat
    ? Object.values(dev.strip_ports ?? {}).map((p) => p[1])
    : []
  const y = s.y + (tops.length ? Math.max(...tops) : s.h) / 2
  const { centre, rotY } = tileWorldPose(plan, tile)
  const at = (x: number, z: number): Viewpoint["target"] => [
    centre[0] + x * Math.cos(rotY) + z * Math.sin(rotY),
    y,
    centre[1] - x * Math.sin(rotY) + z * Math.cos(rotY),
  ]
  const end = stripEnd(dev) === "front" ? -1 : 1
  return {
    target: at(s.x, s.z),
    position: at(
      s.x + (s.seat?.out[0] ?? 0) * STRIP_ASIDE_M,
      end * (depth / 2 + STRIP_OUT_M)
    ),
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
    if (dev.position == null && effectiveMount(tile.rack, dev))
      return stripViewpoint(plan, tile, dev)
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
