import { describe, expect, it } from "vitest"

import type { CabinetDuct } from "@/lib/api"

import {
  cabinetEntries,
  channelsOf,
  ductFingers,
  entryOnPlate,
  holeFrameM,
  layCabinet,
} from "./cabinet-lay"
import type { CabinetWay, HolePlace, P3, PlateToLay } from "./cabinet-lay"

const duct = (patch: Partial<CabinetDuct>): CabinetDuct => ({
  id: "d",
  label: "D1",
  orientation: "horizontal",
  x_mm: 0,
  y_mm: 0,
  length_mm: 500,
  width_mm: 40,
  depth_mm: 60,
  slotted: true,
  lid: true,
  ...patch,
})

// Two rails, a device on each, 100 deep.
const upper = { x: 50, y: 100, width: 100, height: 100 }
const lower = { x: 300, y: 300, width: 100, height: 100 }
const rail = (y_mm: number) => ({
  x_mm: 30,
  y_mm,
  length_mm: 440,
  profile: "ts35" as const,
})
const plate = (ducts: CabinetDuct[] = []): PlateToLay => ({
  width: 500,
  height: 500,
  outer: { width: 560, height: 560, depth: 250 },
  rails: [rail(150), rail(350)],
  ducts,
  bodies: [upper, lower],
  front: 100,
})
const port = (at: P3, body: typeof upper) => ({
  kind: "port" as const,
  at,
  body,
})
const way = (patch: Partial<CabinetWay> = {}): CabinetWay => ({
  id: "c1",
  dia: 6,
  bend: 24,
  medium: "copper",
  a: port([100, 190, 100], upper),
  b: port([350, 390, 100], lower),
  ...patch,
})

/** The points of a way inside a rectangle of the plate. */
const within = (pts: P3[], x: number, y: number, w: number, h: number) =>
  pts.filter((p) => p[0] > x && p[0] < x + w && p[1] > y && p[1] < y + h)

describe("layCabinet", () => {
  it("goes through the duct beside both ports, at a depth inside it", () => {
    const d = duct({ y_mm: 230 })
    const pts = layCabinet(plate([d]), [way()]).get("c1")!
    expect(pts[0]).toEqual([100, 190, 100])
    expect(pts[pts.length - 1]).toEqual([350, 390, 100])
    const lying = pts.filter((p) => Math.abs(p[2] - pts[0][2]) > 41)
    expect(lying.length).toBeGreaterThan(3)
    const long = within(pts, 110, 200, 180, 100)
    for (const p of long) {
      expect(p[1]).toBeGreaterThan(231)
      expect(p[1]).toBeLessThan(269)
      expect(p[2]).toBeLessThan(60)
    }
    const [a, b] = longest(pts)
    expect(a[1]).toBeCloseTo(b[1])
    expect(a[1]).toBeGreaterThan(231)
    expect(a[1]).toBeLessThan(269)
  })

  it("goes into the duct through a slot of its wall", () => {
    const pts = layCabinet(plate([duct({ y_mm: 230 })]), [way()]).get("c1")!
    // Where it crosses the upper wall: in the middle of a 12.5 mm step.
    const i = pts.findIndex(
      (p, k) => k > 0 && p[1] > 230 && pts[k - 1][1] <= 230
    )
    expect(Math.abs(((pts[i][0] / 12.5) % 1) - 0.5)).toBeLessThan(0.2)
  })

  it("takes the strip between the rails when there is no duct", () => {
    const [a, b] = longest(layCabinet(plate(), [way()]).get("c1")!)
    expect(a[1]).toBeCloseTo(b[1])
    expect(a[1]).toBeGreaterThan(200)
    expect(a[1]).toBeLessThan(300)
  })

  it("runs over no other device on the way", () => {
    const between = { x: 200, y: 100, width: 100, height: 100 }
    const p = { ...plate(), bodies: [upper, between, lower] }
    const pts = layCabinet(p, [way({ b: port([250, 110, 100], between) })]).get(
      "c1"
    )!
    expect(within(pts, 205, 125, 90, 70)).toEqual([])
    expect(within(pts, 305, 305, 90, 90)).toEqual([])
  })

  it("goes from one duct to the next down an upright one", () => {
    const ducts = [
      duct({ id: "1", y_mm: 20 }),
      duct({ id: "2", y_mm: 440 }),
      duct({
        id: "3",
        orientation: "vertical",
        x_mm: 430,
        y_mm: 20,
        length_mm: 460,
      }),
    ]
    const p = { ...plate(ducts), rails: [], bodies: [upper, lower] }
    const pts = layCabinet(p, [
      way({
        a: port([100, 110, 100], upper),
        b: port([350, 395, 100], lower),
      }),
    ]).get("c1")!
    const down = pts.filter((q) => q[0] > 431 && q[0] < 469)
    expect(Math.min(...down.map((q) => q[1]))).toBeLessThan(100)
    expect(Math.max(...down.map((q) => q[1]))).toBeGreaterThan(400)
  })

  it("lays cables side by side, none in the place of another", () => {
    const ways = Array.from({ length: 8 }, (_, i) =>
      way({
        id: `c${i}`,
        a: port([60 + i * 10, 190, 100], upper),
        b: port([310 + i * 10, 390, 100], lower),
      })
    )
    const laid = layCabinet(plate([duct({ y_mm: 230 })]), ways)
    const lanes = [...laid.values()].map((pts) => longest(pts)[0])
    for (const [i, a] of lanes.entries())
      for (const b of lanes.slice(i + 1))
        expect(Math.hypot(a[1] - b[1], a[2] - b[2])).toBeGreaterThan(5.9)
  })

  it("keeps a heap of too many inside the cabinet", () => {
    const ways = Array.from({ length: 90 }, (_, i) => way({ id: `c${i}` }))
    for (const pts of layCabinet(plate([duct({ y_mm: 230 })]), ways).values())
      for (const p of pts) expect(p.every(Number.isFinite)).toBe(true)
  })

  it("comes in from a hole without touching the other rows", () => {
    const pts = layCabinet(plate([duct({ y_mm: 20 })]), [
      way({
        a: { kind: "entry", side: "top", at: [250, -30, 120] },
        b: port([100, 110, 100], upper),
      }),
    ]).get("c1")!
    expect(pts[0]).toEqual([250, -30, 120])
    expect(Math.max(...pts.map((p) => p[1]))).toBeLessThanOrEqual(111)
  })
})

const longest = (pts: P3[]): [P3, P3] => {
  let best: [P3, P3] = [pts[0], pts[1]]
  let far = 0
  for (let i = 1; i < pts.length; i++) {
    const d = Math.hypot(...pts[i].map((v, k) => v - pts[i - 1][k]))
    if (d > far) [far, best] = [d, [pts[i - 1], pts[i]]]
  }
  return best
}

describe("channelsOf", () => {
  it("has the ducts, the free strips and both sides", () => {
    const all = channelsOf(plate([duct({ y_mm: 230 })]))
    expect(all.filter((c) => c.duct)).toHaveLength(1)
    // Over the first rail, both sides of the duct, under the last rail.
    expect(all.filter((c) => !c.duct && c.dir === "h")).toHaveLength(4)
    expect(all.filter((c) => c.dir === "v")).toHaveLength(2)
  })
})

describe("cable holes", () => {
  const box = { width: 0.56, height: 0.56, depth: 0.25 }
  const hole = (patch: Partial<HolePlace>): HolePlace => ({
    id: "h1",
    side: "top",
    shape: "round",
    along_mm: 100,
    across_mm: 50,
    width_mm: 32,
    height_mm: null,
    ...patch,
  })

  it("are placed from the left and the back, seen from the front", () => {
    const [x, y, z] = holeFrameM(hole({}), box).at
    // Left is +x and the back +z.
    expect([x, y, z]).toEqual([
      expect.closeTo(0.18),
      0.56,
      expect.closeTo(0.075),
    ])
    const left = holeFrameM(hole({ side: "left" }), box)
    expect(left.at[0]).toBeCloseTo(0.28)
    expect(left.at[1]).toBeCloseTo(0.46)
    const rear = holeFrameM(hole({ side: "rear" }), box)
    expect(rear.at[1]).toBeCloseTo(0.51)
    expect(rear.out).toEqual([0, 0, 1])
  })

  it("take the cables that come from nearest to them", () => {
    const holes = [hole({}), hole({ id: "h2", along_mm: 460 })]
    const got = cabinetEntries(holes, box, [
      { id: "a", dia: 0.006, toward: [2, 2, 0] },
      { id: "b", dia: 0.006, toward: [-2, 2, 0] },
    ])
    expect(got.get("a")?.hole).toBe("h1")
    expect(got.get("b")?.hole).toBe("h2")
  })

  it("hold their cables side by side", () => {
    const wanted = Array.from({ length: 7 }, (_, i) => ({
      id: `c${i}`,
      dia: 0.006,
      toward: [0, 2, 0] as P3,
    }))
    const at = [...cabinetEntries([hole({})], box, wanted).values()].map(
      (e) => e.at
    )
    for (const [i, a] of at.entries())
      for (const b of at.slice(i + 1))
        expect(Math.hypot(a[0] - b[0], a[2] - b[2])).toBeGreaterThan(0.006)
    for (const a of at)
      expect(Math.hypot(a[0] - 0.18, a[2] - 0.075)).toBeLessThan(0.013)
  })

  it("without one the cables come through the top, or up from the floor", () => {
    const got = cabinetEntries([], box, [
      { id: "a", dia: 0.006, toward: [2, 2, 0] },
      { id: "b", dia: 0.006, toward: [2, -0.3, 0] },
    ])
    expect(got.get("a")).toMatchObject({ side: "top", hole: null })
    expect(got.get("b")?.side).toBe("bottom")
  })

  it("lie on the plate where they are on the box", () => {
    const entry = cabinetEntries([hole({})], box, [
      { id: "a", dia: 0.006, toward: [2, 2, 0] },
    ]).get("a")!
    const end = entryOnPlate(entry, box, { width: 500, height: 500 })
    expect(end.at[0]).toBeCloseTo(70)
    expect(end.at[1]).toBeCloseTo(-30)
    expect(end.at[2]).toBeCloseTo(50 - 19)
  })
})

describe("ductFingers", () => {
  it("stand on every 12.5 mm with 5 mm between them", () => {
    const f = ductFingers(50)
    expect(f).toEqual([
      [0, 3.75],
      [8.75, 16.25],
      [21.25, 28.75],
      [33.75, 41.25],
      [46.25, 50],
    ])
    expect(ductFingers(50, [[10, 30]])).toHaveLength(3)
  })
})
