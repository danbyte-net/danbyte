import { describe, expect, it } from "vitest"

import type { FloorPlanFloor } from "@/lib/api"

import {
  EXPLODE_M,
  gridBox,
  levelsBounds,
  lowestFloor,
  placeLevels,
  slabOutline,
} from "./building-math"
import type { SceneWall } from "./world"

const floor = (
  id: string,
  elevation: number,
  extra: Partial<FloorPlanFloor> = {}
): FloorPlanFloor => ({
  id,
  numid: null,
  name: id,
  floor_order: 0,
  location_id: null,
  kind: "plan",
  elevation,
  grid_width: 20,
  grid_height: 10,
  cell_mm: 500,
  ...extra,
})

const floors = [floor("b1", -3300), floor("g", 0), floor("1", 3300)]

const wall = (points: [number, number][], exterior = true): SceneWall => ({
  id: String(Math.random()),
  label: "",
  points,
  height_mm: null,
  color: "",
  openings: [],
  exterior,
})

describe("placeLevels", () => {
  it("puts levels at their elevations around the active one", () => {
    const lv = placeLevels(floors, "g", "all")
    expect(lv.map((l) => l.look)).toEqual(["solid", "active", "ghost"])
    expect(lv.map((l) => l.y)).toEqual([-3.3, 0, 3.3])
  })

  it("hides above in Up to and everything else in Only", () => {
    expect(placeLevels(floors, "g", "upto").map((l) => l.look)).toEqual([
      "solid",
      "active",
      "hidden",
    ])
    expect(placeLevels(floors, "g", "only").map((l) => l.look)).toEqual([
      "hidden",
      "active",
      "hidden",
    ])
  })

  it("explodes and offsets", () => {
    const lv = placeLevels(
      [floors[0], floors[1], floor("1", 3300, { align_dx: 2, align_rot: 90 })],
      "g",
      "all",
      0.5
    )
    expect(lv[2].y).toBeCloseTo(3.3 + 0.5 * EXPLODE_M)
    expect(lv[0].y).toBeCloseTo(-3.3 - 0.5 * EXPLODE_M)
    expect(lv[2].rotY).toBeCloseTo(-Math.PI / 2)
    // (0, 0) of the turned level: the grid's centre (10, 5) is the pivot.
    expect(lv[2].x).toBeCloseTo((10 + 5 + 2) * 0.5)
    expect(lv[2].z).toBeCloseTo((5 - 10) * 0.5)
  })
})

describe("levelsBounds - what the camera frames", () => {
  const cells = { minX: 4, minY: 2, maxX: 8, maxY: 6 }

  it("is the building on the levels on show, not the grid", () => {
    const b = levelsBounds(placeLevels(floors, "g", "upto"), () => cells)!
    expect(b.min.map((v) => +v.toFixed(3))).toEqual([2, -3.6, 1])
    expect(b.max.map((v) => +v.toFixed(3))).toEqual([4, 3, 3])
  })

  it("frames one level alone, and counts a level not loaded by height", () => {
    const only = levelsBounds(placeLevels(floors, "g", "only"), () => cells)!
    expect([only.min[1], only.max[1]]).toEqual([-0.3, 3])
    const all = levelsBounds(placeLevels(floors, "g", "all"), (f) =>
      f.id === "g" ? cells : null
    )!
    expect(all.max[1]).toBeCloseTo(6.3)
    expect(all.max[0]).toBeCloseTo(4)
    expect(levelsBounds(placeLevels(floors, "g", "all"), () => null)).toBeNull()
  })

  it("takes in a level of another size and place", () => {
    const lv = placeLevels(
      [floors[1], floor("1", 3300, { grid_width: 60, align_dx: 4 })],
      "g",
      "all"
    )
    const b = levelsBounds(lv, gridBox)!
    expect(b.min[0]).toBeCloseTo(0)
    expect(b.max[0]).toBeCloseTo(32)
  })
})

describe("lowestFloor - how far down the camera may go", () => {
  it("is the lowest level drawn, as far as it is spread", () => {
    const upto = placeLevels(floors, "1", "upto")
    expect(lowestFloor(upto)).toBeCloseTo(-6.6)
    expect(lowestFloor(upto, 0.5)).toBeCloseTo(-6.6 - EXPLODE_M)
    expect(lowestFloor(placeLevels(floors, "1", "only"))).toBe(0)
    expect(lowestFloor([])).toBe(0)
  })
})

describe("slabOutline", () => {
  const grid = { grid_width: 20, grid_height: 10 }
  it("takes one closed exterior wall as drawn", () => {
    const ring: [number, number][] = [
      [0, 0],
      [10, 0],
      [10, 5],
      [5, 5],
      [5, 10],
      [0, 10],
      [0, 0],
    ]
    expect(slabOutline([wall(ring)], grid)).toEqual(ring.slice(0, -1))
  })
  it("hulls several exterior walls, else the grid box", () => {
    const sides = [
      wall([
        [1, 1],
        [9, 1],
      ]),
      wall([
        [9, 1],
        [9, 8],
      ]),
      wall([
        [1, 8],
        [1, 1],
      ]),
    ]
    expect(slabOutline(sides, grid)).toHaveLength(4)
    expect(
      slabOutline(
        [
          wall(
            [
              [0, 0],
              [4, 4],
            ],
            false
          ),
        ],
        grid
      )
    ).toEqual([
      [0, 0],
      [20, 0],
      [20, 10],
      [0, 10],
    ])
  })
})
