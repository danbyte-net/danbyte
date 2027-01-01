import { describe, expect, it } from "vitest"

import type { FloorPlan, FloorPlanTile } from "@/lib/api"

import { findCollision } from "./canvas-geometry"
import {
  atRealSize,
  fitToSizeRect,
  overlapsOfTile,
  planRow,
  rackNoun,
  rackOverlaps,
  rowTiles,
  reachStrips,
  snapSelection,
  snapToRack,
} from "./real-size"
import { moveSelection, rotateSelection } from "./selection"

const grid = {
  layout_mode: "grid",
  cell_mm: 600,
  grid_width: 20,
  grid_height: 12,
} as FloorPlan

const rack = (
  id: string,
  x: number,
  width: number | null,
  patch: Partial<FloorPlanTile> = {}
): FloorPlanTile =>
  ({
    id,
    x,
    y: 4,
    width: 1,
    height: 2,
    orientation: 0,
    label: "",
    tile_type: null,
    role_type: null,
    link_kind: "rack",
    linked: {
      kind: "rack",
      id: `o-${id}`,
      name: `R-${id}`,
      route: "",
      size_mm: width
        ? { width_mm: width, height_mm: null, depth_mm: 1000 }
        : null,
    },
    ...patch,
  }) as FloorPlanTile

const row = [
  rack("a", 5, 600),
  rack("b", 6, 800),
  rack("c", 7, 800),
  rack("d", 8, null),
]

describe("racks at their real size", () => {
  it("fits a tile about its middle, turned with it", () => {
    expect(fitToSizeRect(row[1], grid)).toEqual({
      x: 5.834,
      y: 4.167,
      width: 1.333,
      height: 1.667,
    })
    const turned = rack("t", 5, 800, { orientation: 90, width: 2, height: 1 })
    expect(fitToSizeRect(turned, grid)).toMatchObject({
      width: 1.667,
      height: 1.333,
    })
    expect(fitToSizeRect(row[3], grid)).toBeNull()
    const fitted = { ...row[1], ...fitToSizeRect(row[1], grid) }
    expect(atRealSize(fitted, grid)).toBe(true)
    expect(fitToSizeRect(fitted, grid)).toBeNull()
  })

  it("names what overlaps, and leaves out what it can't know", () => {
    const found = rackOverlaps(row, grid)
    expect(found).toEqual([
      { a: "a", b: "b", mm: 100 },
      { a: "b", b: "c", mm: 200 },
    ])
    expect(overlapsOfTile("b", found, row)).toEqual([
      { id: "c", name: "R-c", mm: 200 },
      { id: "a", name: "R-a", mm: 100 },
    ])
    const hidden = rack("h", 7, null, {
      linked: { kind: "rack", id: null, name: "Hidden", hidden: true } as never,
    })
    expect(rackOverlaps([row[1], hidden], grid)).toEqual([])
    expect(rackNoun(row)).toBe("racks")
  })

  it("finds the row of one, or takes the ones selected", () => {
    expect(rowTiles(["c"], [...row, rack("z", 14, 600)], grid)).toEqual([
      "a",
      "b",
      "c",
      "d",
    ])
    expect(rowTiles(["a", "c"], row, grid)).toEqual(["a", "c"])
    expect(rowTiles(["z"], [rack("z", 14, 600)], grid)).toEqual([])
  })

  it("is not applied onto another tile of a grid plan", () => {
    const crah = {
      ...rack("x", 9, null),
      linked: null,
      link_kind: "",
      label: "CRAH-1",
    } as FloorPlanTile
    const ids = row.map((t) => t.id)
    const got = planRow(ids, [...row, crah], [], grid, "start", 0)!
    expect(got.way).toEqual([{ kind: "tile", id: "x", tile: "d" }])
    expect(got.blocked).toBe("tile")
    expect(
      planRow(
        ids,
        [...row, crah],
        [],
        { ...grid, layout_mode: "free" },
        "start",
        0
      )!.blocked
    ).toBeNull()
    expect(planRow(ids, [...row, crah], [], grid, "end", 0)!.blocked).toBeNull()
    expect(
      planRow(
        ["a", "q"],
        [row[0], rack("q", 9, 600, { orientation: 180 })],
        [],
        grid,
        "start",
        0
      )!.blocked
    ).toBe("turned")
  })

  it("clicks onto the side of its neighbour, fronts in line", () => {
    const at = rack("n", 5, 800, { y: 4.333, width: 1.333, height: 1.667 })
    const me = rack("m", 0, 600, { height: 1.667 })
    expect(snapToRack(me, { x: 6.1, y: 4.1 }, [at], 0.5, grid)).toMatchObject({
      x: 6.333,
      y: 4.333,
      line: 6.333,
    })
    expect(snapToRack(me, { x: 4.2, y: 4.6 }, [at], 0.5, grid)).toMatchObject({
      x: 4,
      y: 4.333,
    })
    expect(snapToRack(me, { x: 8, y: 4.1 }, [at], 0.5, grid)).toBeNull()
    expect(
      snapToRack(
        { ...me, orientation: 180 },
        { x: 6.1, y: 4.1 },
        [at],
        0.5,
        grid
      )
    ).toBeNull()
  })

  it("lets two that overlap part, and never dig in", () => {
    const a = rack("a", 5, 800, { width: 1.333 })
    const b = rack("b", 6, 800, { width: 1.333 })
    expect(findCollision([a, b], { ...b, x: 6.1 }, "b", b)).toBeNull()
    expect(findCollision([a, b], { ...b, x: 5.9 }, "b", b)?.id).toBe("a")
    const ids = new Set(["b"])
    expect(moveSelection([a, b], ids, 1, 0, grid)?.get("b")?.x).toBe(7)
    expect(moveSelection([a, b], ids, -0.5, 0, grid)).toBeNull()
  })

  it("turns with its selection, which stays on its cells", () => {
    const real = rack("a", 5.333, 800, { width: 1.333, height: 1.667 })
    const desk = rack("b", 7, null)
    const got = rotateSelection([real, desk], new Set(["a", "b"]), grid)!
    expect(Number.isInteger(got.get("b")!.x)).toBe(true)
    expect(Number.isInteger(got.get("b")!.y)).toBe(true)
    expect(got.get("a")).toMatchObject({ width: 1.667, height: 1.333 })
  })
})

/** An open rack: 600 mm wide, a cable manager past it on each side. */
const open = (
  id: string,
  x: number,
  left = 156,
  right = 156,
  patch: Partial<FloorPlanTile> = {}
) => {
  const t = rack(id, x, 600, { height: 1.667, ...patch })
  return {
    ...t,
    linked: { ...t.linked!, reach_mm: { left_mm: left, right_mm: right } },
  }
}

describe("cable managers past a rack", () => {
  it("counts them in what overlaps, and not where they are inside", () => {
    const [a, b] = [open("a", 5), open("b", 6)]
    expect(rackOverlaps([a, b], grid)).toEqual([{ a: "a", b: "b", mm: 312 }])
    // Facing up the plan, a rack's left is on the right.
    const shared = open("b", 6, 156, 0)
    expect(rackOverlaps([a, shared], grid)[0].mm).toBe(156)
    expect(rackOverlaps([open("a", 5, 0, 156), shared], grid)).toEqual([])
    const hidden = { ...b, linked: { ...b.linked, hidden: true as const } }
    expect(rackOverlaps([a, hidden], grid)).toEqual([])
  })

  it("draws a strip on the side that has one", () => {
    expect(reachStrips(open("a", 5, 156, 0), grid)).toEqual([
      { x: 6, y: 4, width: 0.26, height: 1.667 },
    ])
    const right = open("a", 5, 156, 0, {
      orientation: 90,
      width: 1.667,
      height: 1,
    })
    expect(reachStrips(right, grid)).toEqual([
      { x: 5, y: 5, width: 1.667, height: 0.26 },
    ])
    // A tile drawn wider than its rack covers part of it.
    const wide = reachStrips(open("a", 5, 156, 0, { width: 1.2 }), grid)
    expect(wide[0].width).toBeCloseTo(0.16)
    expect(reachStrips(rack("c", 5, 600), grid)).toEqual([])
  })

  it("snaps with room for both, also when dropped on that room", () => {
    const at = { y: 4, line: 6.26 }
    const [a, b] = [open("a", 5), open("b", 0)]
    const near = { x: 6.4, y: 4.1 }
    expect(snapToRack(b, near, [a], 0.5, grid)).toMatchObject({
      x: 6.52,
      ...at,
    })
    const on = { x: 6, y: 4 }
    expect(snapToRack(b, on, [a], 0.5, grid)).toBeNull()
    expect(snapToRack(b, on, [a], 0.5, grid, true)).toMatchObject({
      x: 6.52,
      ...at,
    })
    expect(
      snapToRack(rack("c", 0, 600), on, [a], 0.5, grid, true)
    ).toMatchObject({ x: 6.26 })
  })

  it("snaps several dragged together as it does one", () => {
    const tiles = [open("a", 5), open("b", 10), open("c", 11.52)]
    const ids = new Set(["b", "c"])
    const to = snapSelection(ids, tiles, { dx: -3.3, dy: 0.2 }, 0.5, grid)
    expect(to).toEqual({ dx: -3.48, dy: 0 })
    expect(snapSelection(ids, tiles, { dx: 0, dy: 0 }, 0.5, grid)).toBeNull()
  })
})
