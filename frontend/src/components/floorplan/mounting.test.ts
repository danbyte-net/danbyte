import { describe, expect, it } from "vitest"

import {
  ceilingFromTray,
  deviceHeightMm,
  followTrays,
  mountPatch,
  movedWithTray,
  nearestTray,
} from "./mounting"
import type { MountTray, Mounting } from "./mounting"

const tray = (id: string, points: [number, number][], elevation = 2700) =>
  ({ id, points, level: "overhead", elevation_mm: elevation }) as MountTray
const T1 = tray("t1", [
  [0, 1],
  [10, 1],
])
const PLAN = { ceilingMm: 3000, trays: [T1] }
const GRID = { grid_width: 40, grid_height: 20 }

const tile = (over: Mounting & { x?: number; y?: number } = {}) => ({
  id: "a",
  x: 4,
  y: 1,
  width: 1,
  height: 1,
  mount: "tray" as const,
  mount_tray: "t1",
  mount_side: "under" as const,
  ...over,
})

describe("the height of a hanging device", () => {
  it("is the end of its pole", () => {
    expect(deviceHeightMm({}, PLAN)).toBeNull()
    expect(deviceHeightMm({ mount: "ceiling" }, PLAN)).toBe(3000)
    expect(deviceHeightMm({ mount: "ceiling", mount_drop_mm: 500 }, PLAN)).toBe(
      2500
    )
    expect(deviceHeightMm(tile({ mount_drop_mm: 500 }), PLAN)).toBe(2200)
    expect(
      deviceHeightMm(tile({ mount_side: "left", mount_drop_mm: 500 }), PLAN)
    ).toBe(2700)
    expect(deviceHeightMm({ mount: "wall" }, PLAN)).toBe(2400)
    expect(
      deviceHeightMm({ mount: "wall" }, { ...PLAN, ceilingMm: 2200 })
    ).toBe(2200)
    expect(deviceHeightMm({ mount: "wall", mount_height_mm: 1800 }, PLAN)).toBe(
      1800
    )
  })
})

describe("mountPatch", () => {
  it("keeps the pole between a ceiling and a tray, and no field that does not fit", () => {
    const pole = { mount: "ceiling" as const, mount_drop_mm: 500 }
    expect(mountPatch(pole, "tray", "t1")).toMatchObject({
      mount_drop_mm: 500,
      mount_tray: "t1",
    })
    expect(mountPatch(pole, "wall")).toMatchObject({ mount_drop_mm: null })
    expect(mountPatch(tile({ mount_tilt: 20 }), "floor")).toEqual({
      mount: "floor",
      mount_side: "under",
      mount_height_mm: null,
      mount_drop_mm: null,
      mount_tray: null,
      mount_tilt: 0,
    })
  })
})

describe("along a tray", () => {
  it("finds the nearest tray within reach, never an underfloor one", () => {
    const low = { ...tray("u", [[0, 2], [9, 2]]), level: "underfloor" } // prettier-ignore
    expect(nearestTray([T1, low], [4, 2], 1.5)?.tray.id).toBe("t1")
    expect(nearestTray([T1], [4, 3], 1)).toBeNull()
  })
  it("moves a tile with its tray", () => {
    expect(
      movedWithTray(
        T1.points,
        [
          [0, 1],
          [20, 1],
        ],
        [4, 2]
      )
    ).toEqual([8, 2])
  })
})

describe("followTrays", () => {
  const moved = tray("t1", [
    [0, 4],
    [10, 4],
  ])
  it("moves what hangs on a moved tray, and nothing else", () => {
    const out = followTrays(
      [tile(), { ...tile({ mount: "ceiling" }), id: "b" }],
      PLAN,
      [moved],
      GRID
    )
    expect([...out.keys()]).toEqual(["a"])
    expect(out.get("a")).toMatchObject({ x: 4, y: 4 })
  })
  it("leaves the tiles alone when only the name changed", () => {
    expect(followTrays([tile()], PLAN, [{ ...T1 }], GRID).size).toBe(0)
  })
  it("hangs them at their height when the tray goes", () => {
    const out = followTrays([tile({ mount_drop_mm: 200 })], PLAN, [], GRID)
    expect(out.get("a")).toMatchObject({
      mount: "ceiling",
      mount_tray: null,
      mount_drop_mm: 500,
    })
    expect(ceilingFromTray(tile({ mount_side: "left" }), PLAN)).toMatchObject({
      mount_side: "under",
      mount_drop_mm: 300,
    })
  })
  it("gives them to the piece they are on when the run is cut", () => {
    const first = tray("t1", [
      [0, 1],
      [3, 1],
    ])
    const second = tray("t2", [
      [3, 1],
      [10, 1],
    ])
    const out = followTrays(
      [tile(), { ...tile({ x: 1 }), id: "b" }],
      PLAN,
      [first, second],
      GRID,
      [second]
    )
    expect([...out.keys()]).toEqual(["a"])
    expect(out.get("a")).toMatchObject({ mount_tray: "t2", x: 4, y: 1 })
  })
})
