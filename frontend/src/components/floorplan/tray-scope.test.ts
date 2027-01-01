import { describe, expect, it } from "vitest"

import type { FloorPlanArea } from "@/lib/api"

import {
  lineInArea,
  locationsAbove,
  locationsBelow,
  whereOnPlans,
} from "./tray-scope"
import type { WhereScope } from "./tray-scope"

const box = (over: Partial<FloorPlanArea> = {}) =>
  ({
    shape: "rect",
    x: 2,
    y: 2,
    width: 4,
    height: 4,
    rotation: 0,
    points: [],
    room: null,
    location: null,
    ...over,
  }) as FloorPlanArea

describe("lineInArea", () => {
  it("counts a tray that ends in the room or only passes through it", () => {
    expect(lineInArea([[0, 3], [3, 3]], box())).toBe(true) // prettier-ignore
    expect(lineInArea([[0, 3], [20, 3]], box())).toBe(true) // prettier-ignore
    expect(lineInArea([[3, 3], [4, 3]], box())).toBe(true) // prettier-ignore
    expect(lineInArea([[0, 0], [0, 9], [3, 5]], box())).toBe(true) // prettier-ignore
  })

  it("leaves out one that runs by or only touches a corner", () => {
    expect(lineInArea([[0, 1], [20, 1]], box())).toBe(false) // prettier-ignore
    expect(lineInArea([[0, 4], [2, 4]], box())).toBe(false) // prettier-ignore
    expect(lineInArea([[0, 4], [4, 0]], box())).toBe(false) // prettier-ignore
  })

  it("counts one along any of the room's walls", () => {
    for (const at of [2, 6]) {
      expect(lineInArea([[0, at], [20, at]], box())).toBe(true) // prettier-ignore
      expect(lineInArea([[at, 0], [at, 20]], box())).toBe(true) // prettier-ignore
    }
  })

  it("follows a turned room and the notch of a drawn one", () => {
    // A 4 x 1 box stood on end.
    const turned = box({ width: 4, height: 1, y: 4, rotation: 90 })
    expect(lineInArea([[0, 3], [9, 3]], turned)).toBe(true) // prettier-ignore
    expect(lineInArea([[2, 0], [2, 9]], turned)).toBe(false) // prettier-ignore
    const notched = box({
      shape: "polygon",
      points: [[0, 0], [9, 0], [9, 9], [6, 9], [6, 3], [3, 3], [3, 9], [0, 9]], // prettier-ignore
    })
    expect(lineInArea([[4, 5], [5, 5]], notched)).toBe(false) // prettier-ignore
    expect(lineInArea([[4, 5], [7, 5]], notched)).toBe(true) // prettier-ignore
  })
})

const LOCATIONS = [
  { id: "building", parent_id: null },
  { id: "floor", parent_id: "building" },
  { id: "wing", parent_id: "floor" },
  { id: "shed", parent_id: null },
]
const where = (location: string | null, room: string | null = null) =>
  ({
    room: room ? { id: room, name: room } : null,
    location: location ? { id: location, name: location } : null,
    locationIds: locationsBelow(location, LOCATIONS),
    aboveIds: locationsAbove(location, LOCATIONS),
    roomIds: new Set(location === "floor" ? ["r1", "r2"] : []),
  }) satisfies WhereScope
const room = (id: string) =>
  box({ room: { id, name: id, code: "", color: "" } })
const place = (id: string) => box({ location: { id, name: id, color: "" } })

describe("whereOnPlans", () => {
  const on = (locationId: string | null, ...areas: FloorPlanArea[]) => ({
    locationId,
    areas,
  })

  it("is the room where it is drawn", () => {
    const r1 = room("r1")
    expect(
      whereOnPlans(where("floor", "r1"), [on("floor", r1, room("r2"))])
    ).toEqual({ name: "r1", parts: [[r1]] })
  })

  it("is the whole plan when the room is not drawn", () => {
    expect(
      whereOnPlans(where("floor", "r1"), [on("floor", room("r2"))])?.parts
    ).toEqual(["all"])
    expect(whereOnPlans(where("floor", "r1"), [on(null)])).toBeNull()
  })

  it("is only on the plan the room is drawn on", () => {
    const r1 = room("r1")
    expect(
      whereOnPlans(where("floor", "r1"), [on("floor"), on("floor", r1)])?.parts
    ).toEqual([[], [r1]])
  })

  it("is the whole plan of the location or of one in it", () => {
    for (const plan of ["floor", "wing"])
      expect(whereOnPlans(where("floor"), [on(plan)])?.parts).toEqual(["all"])
  })

  it("is the location's areas on a wider plan", () => {
    const [wing, r1] = [place("wing"), room("r1")]
    expect(
      whereOnPlans(where("floor"), [on("building", wing, r1, place("shed"))])
    ).toEqual({ name: "floor", parts: [[wing, r1]] })
  })

  it("is nowhere on the plan of another location", () => {
    expect(whereOnPlans(where("floor"), [on("shed")])).toEqual({
      name: "floor",
      parts: [[]],
    })
  })

  it("can't be told on a wider plan that doesn't show it", () => {
    expect(whereOnPlans(where("floor"), [on("building")])).toBeNull()
    expect(whereOnPlans(where("floor"), [on(null)])).toBeNull()
    expect(whereOnPlans(where(null), [on("floor")])).toBeNull()
    // Unless another of its plans does.
    expect(
      whereOnPlans(where("floor"), [on(null), on("floor")])?.parts
    ).toEqual([[], "all"])
  })
})

it("walks locations up and down, also round a loop", () => {
  expect([...locationsBelow("building", LOCATIONS)]).toEqual([
    "building",
    "floor",
    "wing",
  ])
  expect([...locationsAbove("wing", LOCATIONS)]).toEqual(["floor", "building"])
  const loop = [
    { id: "a", parent_id: "b" },
    { id: "b", parent_id: "a" },
  ]
  expect(locationsAbove("a", loop).size).toBe(2)
  expect(locationsBelow("a", loop).size).toBe(2)
})
