import { describe, expect, it } from "vitest"

import { facesToLay, layFaces } from "./way-lay"
import type { WayToLay } from "./way-lay"
import type { ManagerPart } from "./rack-managers"
import type { ScenePathway, SceneWay, Vec3 } from "./way-geometry"
import type { SceneRack } from "./world"

const finger: ManagerPart = {
  name: "CM-2U-FINGER",
  u_height: 2,
  model_url: null,
  run: { at: [0, -25, 44.5], s: [435, 50, 83.5] },
  passes: ([1, -1] as const).flatMap((side) =>
    Array.from({ length: 15 }, (_, i) => ({
      name: `pass:${side}:${i}`,
      kind: "finger" as const,
      at: [-194.6 + i * 27.8, -41.5, side > 0 ? 87 : 2] as Vec3,
      s: [11.5, 44.6, 1.5] as Vec3,
      out: [0, 0, side] as Vec3,
      open: "front" as const,
    }))
  ),
}
const pathway = {
  key: "row:1",
  kind: "horizontal",
  face: "front",
  u_from: 10,
  u_to: 11,
  part: "a",
  device: null,
} as unknown as ScenePathway
const rack: SceneRack = {
  id: "r1",
  name: "R1",
  u_height: 42,
  starting_unit: 1,
  desc_units: false,
  width: 19,
  outer_width_mm: 600,
  outer_depth_mm: 1000,
  devices: [],
  pathways: [pathway],
  managers: { a: finger },
}
const way = (id: string): SceneWay =>
  ({
    id,
    cable_id: id,
    exit: "port",
    hops: [{ key: "row:1", kind: "horizontal" }],
  }) as unknown as SceneWay

const frame = { depthM: 1, heightM: 2.1, baseM: 0.1, topUnitM: 2 }
const toLay = (ways: WayToLay[], over: Partial<SceneRack> = {}) =>
  facesToLay({
    rack: { ...rack, ...over },
    ...frame,
    doorM: null,
    pathways: new Map([["row:1", pathway]]),
    ways,
  })

const end = (p: Vec3, z = -1) => ({
  p,
  stub: [p[0], p[1], p[2] + z * 0.05] as Vec3,
  plugM: 0,
})
const one = (over: Partial<WayToLay> = {}): WayToLay => ({
  way: way("w"),
  // Ports 3 cm over and 4 cm under the manager, on the rail's plane.
  start: end([0, 0.1 + 11 * 0.04445 + 0.03, -0.42]),
  far: end([0, 0.1 + 9 * 0.04445 - 0.04, -0.42]),
  run: { points: [], exit: null, spans: [] },
  radius: 0.00305,
  bend: 0.025,
  ...over,
})

describe("facesToLay", () => {
  it("lays a way through its manager and keeps its ports", () => {
    const w = one()
    const got = layFaces(toLay([w])).get("w")!
    expect(got.outside).toBe(false)
    const first = got.points[0]
    const last = got.points[got.points.length - 1]
    for (const i of [0, 1, 2]) {
      expect(first[i]).toBeCloseTo(w.start.p[i], 6)
      expect(last[i]).toBeCloseTo(w.far!.p[i], 6)
    }
  })

  it("leaves alone what it can't lay", () => {
    // No openings known, a way without a manager, ports on both faces.
    expect(toLay([one()], { managers: {} })).toEqual([])
    const none = { ...way("w"), hops: [] } as unknown as SceneWay
    expect(toLay([one({ way: none })])).toEqual([])
    expect(toLay([one({ far: end([0, 0.4, 0.4], 1) })])).toEqual([])
  })
})
