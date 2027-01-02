import { describe, expect, it } from "vitest"

import { edgeSolids, lineHitsSolid, tileSolids, wallSolids } from "./solids"
import type { Solid } from "./solids"
import {
  BODY_RADIUS,
  EYE_CROUCHED,
  EYE_STANDING,
  canRise,
  eyeStep,
  freeSpot,
  insideSpot,
  walkDirection,
  walkStep,
  zoomBy,
  zoomedFov,
} from "./walk-math"
import type { Spot } from "./walk-math"
import type { ScenePayload, SceneTile, SceneWall } from "./world"

const plan = { cell_mm: 1000, ceiling_mm: 3000 } as ScenePayload["plan"]
const wall = (
  points: [number, number][],
  openings: SceneWall["openings"] = []
) =>
  wallSolids(plan, [
    { id: "w", label: "", points, height_mm: null, color: "", openings },
  ])
const box = (o: Partial<Solid>): Solid => ({
  x: 0,
  z: 0,
  ux: 1,
  uz: 0,
  hu: 0.3,
  hv: 0.5,
  y0: 0,
  y1: 2,
  ...o,
})
const go = (p: Spot, dx: number, dz: number, s: Solid[], eye = EYE_STANDING) =>
  walkStep(p, dx, dz, eye, s)

describe("walking into things", () => {
  // Along x at z = 2, 0.1 m thick, a door from x = 4 to 5.
  const w = wall(
    [
      [0, 2],
      [10, 2],
    ],
    [{ seg: 0, from: 4, to: 5, height_mm: 2100 }]
  )

  it("a wall stops, however long the step", () => {
    const [x, z] = go([2, 0], 0, 5, w)
    expect(x).toBeCloseTo(2)
    expect(z).toBeCloseTo(2 - 0.05 - BODY_RADIUS, 2)
  })

  it("at a slant one slides along it", () => {
    const [x, z] = go([1, 1.5], 2, 2, w)
    expect(x).toBeCloseTo(3, 1)
    expect(z).toBeLessThan(2)
  })

  it("a door lets through, beside it does not", () => {
    expect(go([4.5, 1], 0, 2, w)[1]).toBeCloseTo(3)
    expect(go([4.12, 1], 0, 2, w)[1]).toBeCloseTo(3, 0)
    expect(go([3.5, 1], 0, 2, w)[1]).toBeLessThan(2)
  })

  it("the end of a wall is walked round, not caught on", () => {
    const [x, z] = go([10.2, 1], 0, 2, w)
    expect(z).toBeGreaterThan(2.5)
    expect(x).toBeGreaterThan(10.2)
  })

  it("holds against a turned rack and in a corner", () => {
    const rack = box({ ux: Math.SQRT1_2, uz: Math.SQRT1_2 })
    let p: Spot = [-2, 0]
    for (let i = 0; i < 200; i++) p = go(p, 0.03, 0, [rack])
    expect(lineHitsSolid([p[0], 1, p[1]], [p[0], 1.01, p[1]], rack)).toBeNull()
    const corner = [
      ...w,
      ...wall([
        [8, 0],
        [8, 2],
      ]),
    ]
    let q: Spot = [7, 1]
    for (let i = 0; i < 200; i++) q = go(q, 0.03, 0.03, corner)
    expect(q[0]).toBeLessThan(8)
    expect(q[1]).toBeLessThan(2)
    expect(go(q, -1, -1, corner)[0]).toBeLessThan(q[0] - 0.5)
  })

  it("one who starts in a rack walks out, and not back in", () => {
    const rack = box({})
    const out = go([0, 0.1], 0, 2, [rack])
    expect(out[1]).toBeCloseTo(2.1)
    expect(go(out, 0, -2, [rack])[1]).toBeGreaterThan(0.5)
  })

  it("steps over what is low", () => {
    expect(go([0, -2], 0, 4, [box({ y1: 0.1 })])[1]).toBeCloseTo(2)
  })
})

describe("under something", () => {
  const low = box({ y0: 1.2, y1: 1.4, hu: 1, hv: 1 })

  it("crouched one gets under, and stays down there", () => {
    expect(go([0, -3], 0, 3, [low])[1]).toBeLessThan(-1)
    const p = go([0, -3], 0, 3, [low], EYE_CROUCHED)
    expect(p[1]).toBeCloseTo(0)
    expect(canRise(p, EYE_CROUCHED, EYE_STANDING, [low])).toBe(false)
    expect(canRise([0, 3], EYE_CROUCHED, EYE_STANDING, [low])).toBe(true)
  })

  it("standing in a rack does not keep one down", () => {
    expect(canRise([0, 0], EYE_CROUCHED, EYE_STANDING, [box({})])).toBe(true)
  })

  it("a ladder still goes through a door", () => {
    const door = wall(
      [
        [0, 2],
        [10, 2],
      ],
      [{ seg: 0, from: 4, to: 5, height_mm: 2100 }]
    )
    expect(go([4.5, 1], 0, 2, door, 2.9)[1]).toBeCloseTo(3)
  })
})

describe("where one starts", () => {
  it("the spot itself when free, else beside it", () => {
    const rack = box({})
    expect(freeSpot([3, 0], [9, 9], [rack])).toEqual([3, 0])
    const p = freeSpot([0, 0], [0, 5], [rack])
    // Out of its narrow side, which is nearer than its front.
    expect(Math.abs(p[0])).toBeGreaterThan(0.5)
    expect(p[1]).toBeGreaterThanOrEqual(0)
    // From a point on its front: straight out in front.
    expect(freeSpot([0, 0.5], [0, 5], [rack])[1]).toBeGreaterThan(0.7)
  })
})

describe("starting from a view of the outside (#667)", () => {
  const room = wall([
    [0, 0],
    [10, 0],
    [10, 8],
    [0, 8],
    [0, 0],
  ])
  const home: Spot = [5, 4]

  it("is inside, on any of its walls, facing the middle", () => {
    for (const p of [
      [5, 8.05],
      [10.05, 3],
      [3, -0.05],
      [-0.05, 7],
    ] as Spot[]) {
      const s = insideSpot(p, home, room, room)!
      expect(s.at[0]).toBeGreaterThan(0)
      expect(s.at[0]).toBeLessThan(10)
      expect(s.at[1]).toBeGreaterThan(0)
      expect(s.at[1]).toBeLessThan(8)
      expect(s.facing).toEqual(home)
    }
  })

  it("is left alone when the floor or a rack is in the middle", () => {
    expect(insideSpot([5, 5], home, room, room)).toBeNull()
  })
})

describe("the edge of the plan", () => {
  it("lets one a little way off it, and no further", () => {
    const edge = edgeSolids({ ...plan, grid_width: 20, grid_height: 10 })
    expect(go([5, 5], -50, -50, edge).map(Math.round)).toEqual([-3, -3])
    expect(go([5, 5], 50, 50, edge).map(Math.round)).toEqual([23, 13])
  })
})

describe("what stands on the floor", () => {
  const tile = (o: Partial<SceneTile>) =>
    ({ x: 2, y: 3, w: 1, h: 1, orientation: 0, ...o }) as SceneTile

  it("a rack is a box where it stands; an empty tile is none", () => {
    const rack = {
      width: 19,
      u_height: 42,
      outer_width_mm: 600,
      outer_depth_mm: 1000,
    } as NonNullable<SceneTile["rack"]>
    const [s] = tileSolids(plan, [tile({ rack }), tile({})])
    expect([s.x, s.z]).toEqual([2.5, 3.5])
    expect([s.hu, s.hv]).toEqual([0.3, 0.5])
    expect(tileSolids(plan, [tile({})])).toEqual([])
  })
})

describe("keys, ladder and zoom", () => {
  it("walks the way one looks, slantwise no faster", () => {
    const keys = (...k: string[]) => new Set(k)
    expect(walkDirection(keys("KeyW"), 0)[1]).toBeCloseTo(-1)
    expect(walkDirection(keys("ArrowUp"), Math.PI / 2)[0]).toBeCloseTo(-1)
    expect(walkDirection(keys("KeyD"), 0)[0]).toBeCloseTo(1)
    expect(Math.hypot(...walkDirection(keys("KeyW", "KeyD"), 1))).toBeCloseTo(1)
    expect(walkDirection(keys("KeyW", "KeyS"), 1)).toEqual([0, 0])
  })

  it("the ladder goes from 0.3 to 3 m", () => {
    expect(eyeStep(1.7, true)).toBe(2)
    expect(eyeStep(2.9, true)).toBe(3)
    expect(eyeStep(0.4, false)).toBe(0.3)
  })

  it("the wheel zooms in up to 6x and back to 1", () => {
    let z = 1
    for (let i = 0; i < 40; i++) z = zoomBy(z, -120)
    expect(z).toBe(6)
    for (let i = 0; i < 40; i++) z = zoomBy(z, 120)
    expect(z).toBe(1)
    expect(zoomedFov(45, 1)).toBeCloseTo(45)
    expect(zoomedFov(zoomedFov(45, 3), 1 / 3)).toBeCloseTo(45)
  })
})
