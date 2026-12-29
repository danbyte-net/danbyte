import { describe, expect, it } from "vitest"

import type { Vec3 } from "./camera-math"
import { lineHitsSolid, standClear, wallSolids } from "./solids"
import type { ScenePayload, SceneWall } from "./world"

const plan = { cell_mm: 1000, ceiling_mm: 3000 } as ScenePayload["plan"]
const wall = (
  points: [number, number][],
  openings: SceneWall["openings"] = []
) =>
  ({
    id: "w",
    label: "",
    points,
    height_mm: null,
    color: "",
    openings,
  }) as SceneWall

describe("walls as boxes", () => {
  const along = wallSolids(plan, [
    wall(
      [
        [0, 2],
        [10, 2],
      ],
      [{ seg: 0, from: 4, to: 5, height_mm: 2000 }]
    ),
  ])

  it("a door is open below its lintel", () => {
    const hit = (y: number, x: number) =>
      along.some((s) => lineHitsSolid([x, y, 0], [x, y, 4], s) !== null)
    expect(hit(1, 2)).toBe(true)
    expect(hit(1, 4.5)).toBe(false)
    expect(hit(2.5, 4.5)).toBe(true)
    expect(hit(3.5, 2)).toBe(false)
  })

  it("a slanted wall is met where it stands", () => {
    const [s] = wallSolids(plan, [
      wall([
        [0, 0],
        [4, 4],
      ]),
    ])
    const t = lineHitsSolid([4, 1, 0], [0, 1, 4], s)
    expect(t).toBeCloseTo(0.5, 1)
  })
})

describe("standClear - seen beside a wall, not through it", () => {
  const target: Vec3 = [5, 1, 4]
  const walls = (z: number) =>
    wallSolids(plan, [
      wall([
        [0, z],
        [10, z],
      ]),
    ])
  const blocked = (p: Vec3, z: number) =>
    walls(z).some((s) => lineHitsSolid(target, p, s) !== null)

  it("stays as asked with nothing between", () => {
    const at: Vec3 = [5, 1.2, 1.4]
    expect(standClear(target, at, walls(0))).toBe(at)
  })

  it("comes in front of a wall a little nearer", () => {
    const p = standClear(target, [5, 1.2, 1.4], walls(1.6))
    expect(p[2]).toBeGreaterThan(1.65)
    expect(blocked(p, 1.6)).toBe(false)
  })

  it("rises over a wall close by, from the same side", () => {
    const p = standClear(target, [5, 1.2, 1.4], walls(3))
    expect(p[1]).toBeGreaterThan(2)
    expect(p[2]).toBeLessThan(4)
    expect(blocked(p, 3)).toBe(false)
  })
})
