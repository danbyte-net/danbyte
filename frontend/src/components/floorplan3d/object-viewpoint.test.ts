import { describe, expect, it } from "vitest"

import { boxViewpoint, objectViewpoint } from "./object-viewpoint"
import { rackFootprintM, rackViewpoint } from "./world"
import type { ScenePayload, SceneTile } from "./world"

const device = (id: string, position: number, extra = {}) => ({
  id,
  name: id,
  position,
  u_height: 1,
  face: "front",
  rack_width: "full",
  is_full_depth: true,
  ...extra,
})

const rackTile = (devices: unknown[]) =>
  ({
    id: "t1",
    x: 2,
    y: 3,
    w: 1,
    h: 2,
    orientation: 0,
    mount: "floor",
    rack: {
      id: "r1",
      name: "R1",
      u_height: 42,
      starting_unit: 1,
      desc_units: false,
      devices,
    },
    cabinet: null,
    device: null,
  }) as unknown as SceneTile

const scene = (tile: SceneTile) =>
  ({
    plan: { cell_mm: 600, grid_width: 20, grid_height: 20, ceiling_mm: 3000 },
    tiles: [tile],
    walls: [],
    trays: [],
    raised_floors: [],
  }) as unknown as ScenePayload

const gap = (a: readonly number[], b: readonly number[]) =>
  Math.hypot(...a.map((v, i) => v - b[i]))

describe("where the room flies to for one object", () => {
  it("stands behind the rack for a power strip hung at its side", () => {
    const pdu = device("pdu", 1, {
      position: null,
      u_height: 0,
      mount: "side_left",
      face: "",
    })
    const t = rackTile([pdu])
    const vp = objectViewpoint(scene(t), t, "pdu")!
    const rack = objectViewpoint(scene(t), t)!
    // The other end than the rack's front, and the strip, not the rack's foot.
    expect(vp.position[2] - vp.target[2]).toBeGreaterThan(1)
    expect(rack.position[2] - rack.target[2]).toBeLessThan(0)
    expect(vp.target[0]).not.toBeCloseTo(rack.target[0], 1)
    expect(vp.target[1]).toBeGreaterThan(0.4)
  })

  it("stands close to a device in its rack, at its own height", () => {
    const t = rackTile([device("low", 2), device("high", 40)])
    const low = objectViewpoint(scene(t), t, "low")!
    const high = objectViewpoint(scene(t), t, "high")!
    const rack = objectViewpoint(scene(t), t)!
    expect(high.target[1]).toBeGreaterThan(low.target[1] + 1.5)
    expect(gap(low.target, low.position)).toBeLessThan(
      gap(rack.target, rack.position) * 0.7
    )
    // Off the face far enough to see all of it.
    expect(gap(low.target, low.position)).toBeGreaterThan(0.7)
  })

  it("shows the whole rack when the device isn't drawn in it", () => {
    const t = rackTile([])
    const vp = objectViewpoint(scene(t), t, "gone")!
    const { height } = rackFootprintM(t.rack!)
    expect(vp).toEqual(rackViewpoint(scene(t).plan, t, height, "front"))
  })

  it("has no viewpoint for a tile without an object", () => {
    const t = { ...rackTile([]), rack: null } as SceneTile
    expect(objectViewpoint(scene(t), t)).toBeNull()
  })

  it("looks at the middle of a box, from outside it", () => {
    const vp = boxViewpoint([0, 0, 0], [10, 2, 4])
    expect(vp.target).toEqual([5, 1, 2])
    expect(vp.position[1]).toBeGreaterThan(2)
    expect(vp.position[2]).toBeGreaterThan(4)
  })
})
