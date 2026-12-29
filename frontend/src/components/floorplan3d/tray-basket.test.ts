import { describe, expect, it } from "vitest"

import { trayTier } from "./tray-mesh"
import { sideSpans, trayPieces, trayRuns } from "./tray-basket"
import { TRAY_W_M, rackFootprintM } from "./world"
import type { ScenePayload, SceneTile, SceneTray, SceneWall } from "./world"

// One-metre cells, so a plan coordinate is a metre.
const plan = {
  grid_width: 40,
  grid_height: 40,
  cell_mm: 1000,
  ceiling_mm: 3000,
} as ScenePayload["plan"]

const tray = (
  id: string,
  points: [number, number][],
  extra: Partial<SceneTray> = {}
): SceneTray => ({
  id,
  name: id,
  kind: "",
  color: "",
  level: "overhead",
  elevation_mm: null,
  points,
  cable_count: 0,
  ...extra,
})
const W = TRAY_W_M / 2
const spansOf = (trays: SceneTray[], i: number, side: 1 | -1) => {
  const runs = trayRuns(plan, trays)
  return sideSpans(runs[i], side * W, runs).map(([a, b]) => [
    +a.toFixed(3),
    +b.toFixed(3),
  ])
}

describe("tray joints", () => {
  it("draws a straight tray's sides whole, over a point on the way", () => {
    const t = [
      tray("a", [
        [0, 5],
        [4, 5],
        [9, 5],
      ]),
    ]
    for (const side of [1, -1] as const) {
      expect(spansOf(t, 0, side)).toEqual([[0, 4]])
      expect(spansOf(t, 1, side)).toEqual([[0, 5]])
    }
  })

  it("closes a corner's outside and opens its inside", () => {
    const t = [
      tray("a", [
        [0, 5],
        [4, 5],
        [4, 9],
      ]),
    ]
    // Turning right (z runs down): +1 is the inner side of both runs.
    expect(spansOf(t, 0, -1)).toEqual([[0, 4.1]])
    expect(spansOf(t, 0, 1)).toEqual([[0, 3.9]])
    expect(spansOf(t, 1, -1)).toEqual([[-0.1, 4]])
    expect(spansOf(t, 1, 1)).toEqual([[0.1, 4]])
  })

  it("opens a tee on the branch's side only", () => {
    const t = [
      tray("a", [
        [0, 5],
        [8, 5],
      ]),
      tray("b", [
        [4, 5],
        [4, 9],
      ]),
    ]
    expect(spansOf(t, 0, -1)).toEqual([[0, 8]])
    expect(spansOf(t, 0, 1)).toEqual([
      [0, 3.9],
      [4.1, 8],
    ])
    expect(spansOf(t, 1, 1)).toEqual([[0.1, 4]])
  })

  it("opens all four sides of a crossing, and none at another height", () => {
    const across = (elevation_mm: number | null) => [
      tray("a", [
        [0, 5],
        [8, 5],
      ]),
      tray(
        "b",
        [
          [4, 0],
          [4, 9],
        ],
        { elevation_mm }
      ),
    ]
    for (const side of [1, -1] as const) {
      expect(spansOf(across(null), 0, side)).toEqual([
        [0, 3.9],
        [4.1, 8],
      ])
      expect(spansOf(across(null), 1, side)).toEqual([
        [0, 4.9],
        [5.1, 9],
      ])
      expect(spansOf(across(2500), 0, side)).toEqual([[0, 8]])
    }
  })
})

describe("tray supports", () => {
  const wall = (extra: Partial<SceneWall> = {}): SceneWall => ({
    id: "w",
    label: "",
    points: [
      [0, 5.3],
      [6, 5.3],
    ],
    height_mm: null,
    color: "",
    openings: [],
    ...extra,
  })
  const run = tray("a", [
    [0, 5],
    [6, 5],
  ])
  const rack = {
    id: "r",
    x: 2,
    y: 4,
    w: 2,
    h: 2,
    orientation: 0,
    kind: "rack",
    rack: { u_height: 42, width: 19, outer_width_mm: 1900, devices: [] },
  } as unknown as SceneTile
  const draw = (room: Partial<Parameters<typeof trayPieces>[0]> = {}) => {
    const { pieces } = trayPieces({ plan, trays: [run], ...room })
    return {
      posts: pieces.flatMap((p) => p.posts.data),
      bars: pieces.reduce((n, p) => n + p.bars.count, 0),
    }
  }
  /** The top of every upright rod. */
  const tops = (posts: number[]) => {
    const out: number[] = []
    for (let i = 0; i < posts.length; i += 16)
      out.push(posts[i + 13] + Math.abs(posts[i + 5]) / 2)
    return out
  }

  it("hangs from the ceiling, at most 1.8 m apart", () => {
    const { posts, bars } = draw()
    expect(bars).toBe(4)
    expect(tops(posts)).toHaveLength(8)
    for (const t of tops(posts)) expect(t).toBeCloseTo(3)
  })

  it("stands on brackets along a wall, and hangs at its door", () => {
    // A bracket is an arm and an upright, without rods.
    expect(draw({ walls: [wall()] })).toEqual({ posts: [], bars: 8 })
    const door = wall({
      openings: [{ seg: 0, from: 2, to: 6, height_mm: null }],
    })
    const { posts, bars } = draw({ walls: [door] })
    // Two on the wall, the second moved up to it; two hang at the door.
    expect(tops(posts)).toHaveLength(4)
    expect(bars).toBe(6)
  })

  it("leaves a wall alone that is too low, too far or across", () => {
    for (const w of [
      wall({ height_mm: 2000 }),
      wall({
        points: [
          [0, 5.6],
          [6, 5.6],
        ],
      }),
      wall({
        points: [
          [3, 5.2],
          [3, 9],
        ],
      }),
    ])
      expect(tops(draw({ walls: [w] }).posts)).toHaveLength(8)
  })

  it("stands on a rack below", () => {
    const { posts } = draw({ racks: [rack] })
    const roof = rackFootprintM(rack.rack!).height
    const feet: number[] = []
    for (let i = 0; i < posts.length; i += 16)
      feet.push(posts[i + 13] - Math.abs(posts[i + 5]) / 2)
    expect(feet.filter((f) => Math.abs(f - roof) < 1e-6)).toHaveLength(4)
  })

  it("holds up nothing under the floor or on it", () => {
    for (const level of ["underfloor", "floor"] as const) {
      const { pieces } = trayPieces({ plan, trays: [{ ...run, level }] })
      expect(pieces.every((p) => !p.posts.count && !p.bars.count)).toBe(true)
    }
  })

  it("leaves one side off the opened tray", () => {
    const rods = (openId: string | null) =>
      trayPieces({ plan, trays: [run], openId }).pieces.reduce(
        (n, p) => n + p.near.hoops.count,
        0
      )
    expect(rods(null)).toBe(61)
    expect(rods("a")).toBe(0)
  })
})

describe("supports left out", () => {
  it("drops the hangers with the ceiling, and nothing else", () => {
    const t = [
      tray("a", [
        [0, 5],
        [9, 5],
      ]),
    ]
    const posts = (hide?: ("hanger" | "bracket")[]) =>
      trayPieces({ plan, trays: t, hide }).pieces.reduce(
        (n, p) => n + p.posts.data.length,
        0
      )
    expect(posts()).toBeGreaterThan(0)
    expect(posts(["bracket"])).toBe(posts())
    expect(posts(["hanger"])).toBe(0)
  })
})

describe("trayTier", () => {
  it("draws wires, rails, then a band, and holds on at the border", () => {
    expect([5, 20, 60].map((d) => trayTier(d, 2, "high"))).toEqual([0, 1, 2])
    expect(trayTier(13, 0, "high")).toBe(0)
    expect(trayTier(13, 1, "high")).toBe(1)
    expect(trayTier(38, 1, "high")).toBe(1)
    expect(trayTier(38, 2, "high")).toBe(2)
    expect([4, 10, 20].map((d) => trayTier(d, 2, "low"))).toEqual([0, 1, 2])
  })
})

describe("a tray's own size and lanes", () => {
  const lane = (x_mm: number, width_mm: number) => ({
    ...{ id: `${x_mm}`, name: "", x_mm, width_mm },
    ...{ divider: true, too_full: false },
  })
  const wide = tray(
    "a",
    [
      [0, 5],
      [4, 5],
      [4, 9],
    ],
    {
      width_mm: 292,
      side_height_mm: 92,
      laid: {
        reversed: false,
        lanes: [lane(0, 100), lane(100, 192)],
        places: {},
        bundles: [],
      },
    }
  )
  const { runs, pieces } = trayPieces({ plan, trays: [wide] })

  it("is as wide as recorded, on the floor of the usual ones", () => {
    expect(runs[0].w).toBeCloseTo(0.3)
    expect(runs[0].ext[1]).toBeCloseTo(0.15)
    const floor = (p: (typeof pieces)[0]) => p.centre[1] - p.half[1]
    expect(floor(pieces[0])).toBeCloseTo(
      floor(trayPieces({ plan, trays: [tray("b", wide.points)] }).pieces[0])
    )
  })

  it("has a divider between two lanes, whole round a corner", () => {
    const plates = pieces.map((p) => p.plates.data)
    // 100 mm from the left (z up the plan is left of +x): 46 mm off the
    // middle, and as far past the corner on its outside.
    const ends = [0, 1].map((run) => {
      const at = pieces.findIndex((p) => p.tray === 0 && p.plates.count > 0)
      expect(at).toBeGreaterThanOrEqual(0)
      const mine = pieces
        .map((p, i) => ({ p, m: plates[i] }))
        .filter(({ p }) => (run ? p.centre[2] > 5.2 : p.centre[2] < 5.2))
      const m = mine[run ? 0 : mine.length - 1].m
      const half = Math.hypot(m[0], m[2]) / 2
      return run ? [m[12], m[14] - half] : [m[12] + half, m[14]]
    })
    expect(ends[0][1]).toBeCloseTo(5 - 0.046, 3)
    expect(ends[0][0]).toBeCloseTo(ends[1][0], 3)
    expect(ends[0][1]).toBeCloseTo(ends[1][1], 3)
  })
})
