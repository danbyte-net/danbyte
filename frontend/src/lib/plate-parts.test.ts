import { describe, expect, it } from "vitest"

import type { CabinetDuct, CabinetSizes } from "@/lib/api"
import {
  ductErrors,
  ductNeighbours,
  holeErrors,
  holeRect,
  moveHoleTo,
  newDuct,
  placeDuct,
  turnDuct,
} from "./plate-parts"
import type { DuctGeometry, HoleGeometry } from "./plate-parts"

// The same cases as api/tests_cabinet_ducts.py and api/tests_cabinet_holes.py,
// so the editor and the server say the same.

const SIZES: CabinetSizes = {
  inner_width_mm: 500,
  inner_height_mm: 600,
  outer_width_mm: 600,
  outer_height_mm: 700,
  outer_depth_mm: 210,
}
const duct = (
  label: string,
  x_mm: number,
  y_mm: number,
  length_mm: number,
  extra: Partial<DuctGeometry> = {}
): DuctGeometry => ({
  label,
  orientation: "horizontal",
  x_mm,
  y_mm,
  length_mm,
  width_mm: 40,
  depth_mm: 60,
  slotted: true,
  lid: true,
  ...extra,
})
const upright = { orientation: "vertical" } as const
const R1 = {
  label: "R1",
  profile: "ts35" as const,
  x_mm: 50,
  y_mm: 200,
  length_mm: 400,
}
const hole = (
  label: string,
  side: HoleGeometry["side"],
  along_mm: number,
  across_mm: number,
  extra: Partial<HoleGeometry> = {}
): HoleGeometry => ({
  label,
  side,
  shape: "round",
  along_mm,
  across_mm,
  width_mm: 25,
  height_mm: null,
  ...extra,
})
const rect = (width_mm: number, height_mm: number) =>
  ({ shape: "rectangular", width_mm, height_mm }) as const

describe("ducts", () => {
  it("answers as the server does", () => {
    expect(
      ductErrors(
        [
          duct("A", 50, 0, 460),
          duct("B", 0, 570, 100),
          duct("C", 470, 0, 100, upright),
          duct("D", 0, 10, 595, upright),
          duct("E", 300, 300, 100, { depth_mm: 220 }),
          duct("E", 300, 400, 100),
        ],
        SIZES
      )
    ).toEqual([
      { length_mm: ["Runs past the plate's right edge (500 mm)."] },
      { y_mm: ["Runs past the plate's bottom edge (600 mm)."] },
      { x_mm: ["Runs past the plate's right edge (500 mm)."] },
      { length_mm: ["Runs past the plate's bottom edge (600 mm)."] },
      { depth_mm: ["Deeper than the cabinet (210 mm)."] },
      { label: ["Another duct has this label."] },
    ])
  })

  it("lets ducts cross and touch a rail, and lie over neither", () => {
    const ok = [duct("A", 0, 142.5, 500), duct("B", 0, 0, 600, upright)]
    expect(ductErrors(ok, SIZES, [R1])).toEqual([{}, {}])
    expect(
      ductErrors([...ok, duct("D", 100, 160, 50)], SIZES, [R1])[2]
    ).toEqual({ y_mm: ["Overlaps duct A.", "Lies over rail R1."] })
  })

  it("adds a duct where there is room, narrower where it must be", () => {
    // R1's band is 182.5-217.5: over it against the top, then under it.
    const first = newDuct([], SIZES, [R1])
    expect([first.y_mm, first.width_mm, first.length_mm]).toEqual([0, 40, 500])
    const low = { ...SIZES, inner_height_mm: 247 }
    const tight = { ...R1, y_mm: 200 - 182.5 }
    const second = newDuct([], { ...low, inner_height_mm: 65 }, [tight])
    expect([second.y_mm, second.width_mm]).toEqual([35, 30])
  })

  it("turns a full-width duct into a full-height one", () => {
    expect(turnDuct(duct("A", 0, 300, 500), SIZES)).toEqual({
      orientation: "vertical",
      x_mm: 0,
      y_mm: 0,
      length_mm: 600,
    })
  })

  it("pulls a dragged duct against an edge near it", () => {
    const rail = { x: 50, y: 182.5, w: 400, h: 35 }
    const d = duct("A", 0, 100, 500)
    expect(placeDuct(d, 3, 140, SIZES, [rail], 5)).toEqual({
      x_mm: 0,
      y_mm: 142.5,
    })
    expect(placeDuct(d, 3, 140, SIZES, [rail], 0)).toEqual({
      x_mm: 0,
      y_mm: 140,
    })
  })

  it("keeps a device out of a duct beside its rail", () => {
    const type = { width_mm: 90, height_mm: 100, din_rail_mm: null }
    const d: CabinetDuct = { id: "d", ...duct("A", 150, 0, 160, upright) }
    expect(ductNeighbours([d], R1, type)).toEqual([
      { name: "duct A", span: [100, 140] },
    ])
    expect(ductNeighbours([d], R1, { ...type, height_mm: 70 })).toEqual([])
  })
})

describe("holes", () => {
  it("answers as the server does", () => {
    expect(
      holeErrors(
        [
          hole("A", "top", 595, 100),
          hole("B", "left", 695, 100),
          hole("C", "bottom", 300, 205),
          hole("D", "rear", 300, 5),
          hole("E", "right", 300, 100, { shape: "rectangular" }),
          hole("E", "right", 500, 100),
        ],
        SIZES
      )
    ).toEqual([
      { along_mm: ["Runs past the edge of the side (600 mm)."] },
      { along_mm: ["Runs past the edge of the side (700 mm)."] },
      { across_mm: ["Runs past the edge of the side (210 mm)."] },
      { across_mm: ["Runs past the edge of the side."] },
      { height_mm: ["A rectangular hole needs a height."] },
      { label: ["Another hole has this label."] },
    ])
  })

  it("keeps the holes of one side apart, circles as circles", () => {
    const big = { width_mm: 50 }
    const a = hole("A", "top", 100, 50, big)
    const near = [
      hole("B", "top", 140, 90, big),
      hole("C", "top", 240, 90, rect(100, 50)),
      hole("D", "top", 310, 135, big),
      hole("E", "bottom", 100, 50, big),
    ]
    expect(holeErrors([a, ...near], SIZES)).toEqual([{}, {}, {}, {}, {}])
    for (const b of [
      hole("B", "top", 130, 80, big),
      hole("B", "top", 130, 50, rect(20, 20)),
    ])
      expect(holeErrors([a, b], SIZES)[1]).toEqual({
        along_mm: ["Overlaps hole A."],
      })
  })

  it("draws a hole in the edge of the box, and at the rear in place", () => {
    // The box is 50 mm wider than the plate on every side.
    expect(holeRect(hole("A", "top", 300, 100), SIZES, 10)).toEqual({
      x: 237.5,
      y: -50,
      w: 25,
      h: 10,
      round: false,
    })
    expect(holeRect(hole("A", "right", 300, 100), SIZES, 10)).toEqual({
      x: 540,
      y: 237.5,
      w: 10,
      h: 25,
      round: false,
    })
    expect(holeRect(hole("A", "rear", 300, 650), SIZES, 10)).toEqual({
      x: 237.5,
      y: 587.5,
      w: 25,
      h: 25,
      round: true,
    })
  })

  it("keeps a hole inside the side it is moved to", () => {
    const to = moveHoleTo(hole("A", "left", 690, 100), "top", SIZES)
    expect(to).toEqual({ side: "top", along_mm: 587.5, across_mm: 100 })
  })
})
