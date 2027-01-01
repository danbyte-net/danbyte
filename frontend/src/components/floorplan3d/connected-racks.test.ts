import { describe, expect, it } from "vitest"

import {
  ROW_GAP_M,
  bundleRuns,
  cableOf,
  placeRow,
  rowBox,
  rowRoom,
  rowViewpoint,
  tileX,
} from "./connected-racks"
import type { ConnectedCable, ConnectedRack } from "./connected-racks"
import { soloTile } from "./object-view"
import type { Vec3 } from "./way-geometry"
import type { SceneRack } from "./world"

const rack = (id: string, width = 600, units = 42) =>
  ({
    id,
    name: id,
    u_height: units,
    starting_unit: 1,
    desc_units: false,
    width: 19,
    outer_width_mm: width,
    outer_depth_mm: 1000,
    devices: [],
  }) as SceneRack

const cable = (id: string, to: string, far = 1): ConnectedCable => ({
  cable_id: id,
  numid: 1,
  label: id,
  color: "",
  type: "cat6a",
  outer_diameter_mm: null,
  ends: [
    { end: "B", rack: "own", device: "d", port: "1", kind: "interface" },
    ...Array.from({ length: far }, (_, i) => ({
      end: "A" as const,
      rack: to,
      device: "e",
      port: `${i}`,
      kind: "interface",
    })),
  ],
})

const link = (id: string, cables: ConnectedCable[] = []): ConnectedRack => ({
  id,
  name: id,
  cable_count: cables.length,
  cables,
})

const own = rack("own")
const row = (...racks: SceneRack[]) =>
  placeRow(
    own,
    racks.map((r) => ({
      link: link(r.id, [cable(`c-${r.id}`, r.id)]),
      rack: r,
    }))
  )

describe("placeRow", () => {
  it("leaves the gap between the cable managers beside the racks", () => {
    const wide = (id: string, left_mm: number, right_mm: number) => ({
      ...rack(id),
      reach_mm: { left_mm, right_mm },
    })
    const me = wide("own", 0, 156)
    const racks = [wide("a", 100, 50), wide("b", 0, 20), wide("c", 10, 0)]
    const got = placeRow(
      me,
      racks.map((r) => ({ link: link(r.id), rack: r }))
    )
    const at = got.map((n) => tileX(n.tile))
    // To the right: own's right manager, the gap, the left one of a.
    expect(at[0]).toBeCloseTo(-(0.3 + 0.156 + ROW_GAP_M + 0.1 + 0.3))
    expect(at[1]).toBeCloseTo(0.3 + ROW_GAP_M + 0.02 + 0.3)
    expect(at[2]).toBeCloseTo(at[0] - (0.3 + 0.05 + ROW_GAP_M + 0.01 + 0.3))
    const box = rowBox(me, got)
    expect(box.min[0]).toBeCloseTo(at[2] - 0.3)
    expect(box.max[0]).toBeCloseTo(at[1] + 0.3)
  })

  it("puts them on each side in turn, the first to the right", () => {
    const got = row(rack("a"), rack("b"), rack("c"), rack("d"))
    // From the front, -x is to the right.
    expect(got.map((n) => Math.sign(tileX(n.tile)))).toEqual([-1, 1, -1, 1])
    expect(got.map((n) => n.rank)).toEqual([0, 0, 1, 1])
    expect(got.every((n) => n.tile.orientation === 0)).toBe(true)
  })

  it("leaves the same gap whatever the widths", () => {
    const [a, , c] = row(rack("a", 800), rack("b"), rack("c", 1000))
    expect(-tileX(a.tile)).toBeCloseTo(0.3 + ROW_GAP_M + 0.4)
    expect(tileX(a.tile) - tileX(c.tile)).toBeCloseTo(0.4 + ROW_GAP_M + 0.5)
  })

  it("moves none of them when more racks come", () => {
    const four = ["a", "b", "c", "d"].map((id) => rack(id))
    const more = row(...four, rack("e"), rack("f", 1200))
    expect(more.slice(0, 4)).toEqual(row(...four))
  })
})

describe("rowRoom", () => {
  it("runs the bundles over every rack, the farther rack's higher", () => {
    const { runs } = rowRoom(
      soloTile("own", { rack: own }),
      row(rack("a"), rack("b", 600, 48), rack("c")),
      true
    )
    const [a, b, c] = runs.map((r) => r.y)
    expect(a).toBeGreaterThan(48 * 0.04445)
    expect(b).toBe(a)
    expect(c).toBeGreaterThan(a)
  })

  it("keeps a cable's A and B ends, and has a run to each far port", () => {
    const { runs } = rowRoom(
      soloTile("own", { rack: own }),
      placeRow(own, [
        { link: link("a", [cable("x", "a", 2)]), rack: rack("a") },
      ]),
      true
    )
    expect(runs.map((r) => cableOf(r.path.id))).toEqual(["x", "x"])
    expect(new Set(runs.map((r) => r.path.id)).size).toBe(2)
    expect([runs[0].path.a_tiles, runs[0].path.b_tiles]).toEqual([
      ["a"],
      ["own"],
    ])
  })
})

describe("bundleRuns", () => {
  it("goes up, along and down, each cable at a place of its own", () => {
    const cables = Array.from({ length: 12 }, (_, i) => ({
      a: [[0.01 * i, 2, 0]] as Vec3[],
      b: [[-1.2 - 0.01 * i, 2, 0]] as Vec3[],
      dia: 0.006,
    }))
    const got = bundleRuns(cables, 2.4, 0.2)
    const places = got.map(({ cable: c, points }) => {
      expect(points[0]).toEqual(c.a[0])
      expect(points[points.length - 1]).toEqual(c.b[0])
      const mid = points[2]
      expect(mid[1]).toBeGreaterThanOrEqual(2.4)
      return [mid[1], mid[2]]
    })
    for (const [i, p] of places.entries())
      for (const q of places.slice(i + 1))
        expect(Math.hypot(p[0] - q[0], p[1] - q[1])).toBeGreaterThan(0.0065)
  })
})

describe("rowViewpoint", () => {
  it("looks at the middle of the row, from the rear too", () => {
    const box = rowBox(own, row(rack("a")))
    const mid = (box.min[0] + box.max[0]) / 2
    for (const [view, side] of [
      ["front", -1],
      ["rear", 1],
    ] as const) {
      const vp = rowViewpoint(box, view, 2)
      expect(vp.target[0]).toBeCloseTo(mid)
      expect(Math.sign(vp.position[2])).toBe(side)
    }
  })
})
