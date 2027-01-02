import { describe, expect, it } from "vitest"

import type { FloorPlanFloor } from "@/lib/api"

import { CELL } from "./canvas-geometry"
import { buildingBox, carryView } from "./building-frame"
import type { CellBox } from "./building-frame"

const ring = (x: number, y: number, w: number, h: number) =>
  [
    [x, y],
    [x + w, y],
    [x + w, y + h],
    [x, y + h],
    [x, y],
  ] as [number, number][]
const at = (x: number, y: number): CellBox => ({
  minX: x,
  minY: y,
  maxX: x + 1,
  maxY: y + 1,
})
const box = (
  walls: [number, number][][],
  objects: CellBox[] = [],
  cellMm = 600
) => {
  const b = buildingBox({
    walls: walls.map((points) => ({ points })),
    objects,
    cellMm,
  })
  return b && [b.minX, b.minY, b.maxX, b.maxY]
}

describe("buildingBox - what a building's view opens on", () => {
  const tower = ring(700, 600, 30, 20)
  const neighbour = ring(300, 900, 90, 80)
  const inside = [at(702, 602), at(710, 610), at(711, 610), at(720, 612)]

  it("is the walls of an empty floor, and nothing of one without", () => {
    expect(box([tower])).toEqual([700, 600, 730, 620])
    expect(box([])).toBeNull()
  })

  it("is the objects where no wall is drawn", () => {
    expect(box([], inside)).toEqual([702, 602, 721, 613])
  })

  it("leaves out a neighbour without objects and a lone one far off", () => {
    expect(
      box([tower, neighbour], [...inside, at(705, 603), at(850, 972)])
    ).toEqual([700, 600, 730, 620])
  })

  it("keeps two halls that both hold a fair share", () => {
    const hall = ring(800, 600, 30, 20)
    expect(box([tower, hall], [...inside, at(801, 601)])).toEqual([
      700, 600, 830, 620,
    ])
  })

  it("keeps objects outside the walls when there are many", () => {
    expect(box([tower], [...inside, at(690, 600), at(690, 610)])).toEqual([
      690, 600, 730, 620,
    ])
  })

  it("joins walls that lie together, in millimetres", () => {
    const annexe = ring(734, 600, 10, 10)
    expect(box([tower, annexe], inside)).toEqual([700, 600, 744, 620])
    expect(box([tower, annexe], inside, 2000)).toEqual([700, 600, 730, 620])
  })

  it("tells turned neighbours apart whose boxes overlap", () => {
    // Two long buildings side by side on a slant, 20 cells between them.
    const slant = (off: number) =>
      [
        [off, 0],
        [off + 10, 0],
        [off + 110, 100],
        [off + 100, 100],
        [off, 0],
      ] as [number, number][]
    expect(
      box([slant(0), slant(30)], [at(10, 5), at(50, 45), at(90, 85)])
    ).toEqual([0, 0, 110, 100])
  })

  it("takes a closed exterior wall for a building inside another", () => {
    const b = buildingBox({
      walls: [
        { points: ring(300, 500, 600, 400), exterior: true },
        { points: tower, exterior: true },
        {
          points: [
            [710, 600],
            [710, 620],
          ],
        },
      ],
      objects: inside,
      cellMm: 600,
    })
    expect(b).toEqual({ minX: 700, minY: 600, maxX: 730, maxY: 620 })
  })

  it("keeps a wall that stands free inside the building", () => {
    const pillar: [number, number][] = [
      [714, 609],
      [716, 611],
    ]
    expect(box([pillar, tower, neighbour], inside)).toEqual([
      700, 600, 730, 620,
    ])
  })
})

describe("carryView - the 2D view goes along to another level", () => {
  const floor = (extra: Partial<FloorPlanFloor>) =>
    ({
      grid_width: 100,
      grid_height: 80,
      cell_mm: 600,
      ...extra,
    }) as FloorPlanFloor
  const size: [number, number] = [1000, 800]
  const view = { k: 0.5, x: -300, y: -120 }
  /** The cell in the middle of the screen, and a metre there in px. */
  const seen = (t: typeof view, cellMm: number) => [
    (500 - t.x) / t.k / CELL,
    (400 - t.y) / t.k / CELL,
    (t.k * CELL * 1000) / cellMm,
  ]

  it("is the same view on the same grid", () => {
    const t = carryView(view, size, floor({}), floor({}))
    expect(t.k).toBeCloseTo(view.k)
    expect(t.x).toBeCloseTo(view.x)
    expect(t.y).toBeCloseTo(view.y)
  })

  it("keeps the place and the scale on another grid and offset", () => {
    const from = floor({})
    const to = floor({ cell_mm: 300, align_dx: 10, grid_width: 300 })
    const [x, y, metre] = seen(view, 600)
    const now = seen(carryView(view, size, from, to), 300)
    // Cells half as large, moved 10 of them to the right.
    expect(now[0]).toBeCloseTo(x * 2 - 10)
    expect(now[1]).toBeCloseTo(y * 2)
    expect(now[2]).toBeCloseTo(metre)
  })
})
