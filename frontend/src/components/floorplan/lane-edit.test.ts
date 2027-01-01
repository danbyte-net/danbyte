import { describe, expect, it } from "vitest"

import {
  addLane,
  bundlesOf,
  byHand,
  changedTrays,
  draftOf,
  heldOf,
  joinAll,
  lanesAt,
  layoutOf,
  moveBorder,
  moveBundle,
  nameBundle,
  othersOf,
  payload,
  place,
  reach,
  removeLane,
  setSize,
  setTakes,
  setWidth,
  startFrom,
  tooFull,
  sameAsRun,
} from "./lane-edit"
import type { At, LaneDraft, RunTray, Scope, TrayRun } from "./lane-edit"

const tray = (id: string, from: string | null, cables: string[]): RunTray => ({
  id,
  name: id,
  points: [
    [0, 0],
    [1, 0],
  ],
  color: "",
  width_mm: 300,
  side_height_mm: 60,
  reversed: false,
  from,
  lane_set: null,
  lanes: [],
  cables,
})

const ids = Array.from({ length: 60 }, (_, i) => `c${i}`)
/** a - b - c, with d off b; a hidden cable and a power cord. */
const run = (over: Partial<TrayRun> = {}): TrayRun => ({
  tray: "a",
  lane_set: null,
  lane_sets: [],
  trays: [
    tray("a", null, [...ids, "hidden-1", "p"]),
    tray("b", "a", ids.slice(0, 30)),
    tray("c", "b", ids.slice(0, 10)),
    tray("d", "b", ids.slice(10, 20)),
  ],
  hidden_tray_count: 0,
  cables: [...ids, "hidden-1", "p"].map((id) => ({
    id,
    hidden: id.startsWith("hidden"),
    kind: id === "p" ? "power" : "copper",
    diameter_mm: 6,
    label: id,
    color: "",
    type: "",
    from: "",
    to: "",
  })),
  version: "v",
  ...over,
})

const R = run()
const at = (t = "a", scope: Scope = "run", r = R): At => ({
  run: r,
  tray: t,
  scope,
})
const start = () => startFrom(draftOf(R), "a", "data")
const look = (d: LaneDraft, t: string, r = R) =>
  layoutOf(d, heldOf(r, d), new Map(r.cables.map((c) => [c.id, c])), t)
const widths = (d: LaneDraft, t: string) =>
  look(d, t).map((l) => Math.round(l.width))
const names = (d: LaneDraft, t: string) => lanesAt(d, t).map((l) => l.name)

describe("the trays an edit reaches", () => {
  it.each([
    ["run", "b", ["a", "b", "c", "d"]],
    ["onward", "b", ["b", "c", "d"]],
    ["onward", "c", ["c"]],
    ["tray", "b", ["b"]],
  ] as const)("%s from %s", (scope, t, want) => {
    expect(reach(at(t, scope), start()).sort()).toEqual(want)
  })
})

describe("widths", () => {
  it("moves a border on the whole run, one tray or from here on", () => {
    const d = start()
    expect(widths(d, "a")).toEqual([90, 210])
    const all = moveBorder(d, at(), look(d, "a"), 1, 120)
    expect(["a", "c"].map((t) => widths(all, t))).toEqual([
      [120, 180],
      [120, 180],
    ])
    const one = moveBorder(d, at("b", "tray"), look(d, "b"), 1, 150)
    expect(["a", "b", "c"].map((t) => widths(one, t)[0])).toEqual([90, 150, 90])
    const on = moveBorder(d, at("b", "onward"), look(d, "b"), 1, 150)
    expect(["a", "b", "c"].map((t) => widths(on, t)[0])).toEqual([90, 150, 150])
    // Back to the run's.
    expect(widths(sameAsRun(one, ["b"]), "b")).toEqual([90, 210])
  })

  it("leaves a tray with other widths alone, but not the one in view", () => {
    const base = start()
    const d = moveBorder(base, at("b", "tray"), look(base, "b"), 1, 150)
    const all = moveBorder(d, at("a"), look(d, "a"), 1, 60)
    expect(["a", "b"].map((t) => widths(all, t)[0])).toEqual([60, 150])
    const seen = moveBorder(d, at("b"), look(d, "b"), 1, 60)
    expect(["a", "b"].map((t) => widths(seen, t)[0])).toEqual([60, 60])
    expect(seen.trays.b.lanes).toEqual([])
  })

  it("never makes a lane narrower than it can be", () => {
    const d = start()
    expect(widths(moveBorder(d, at(), look(d, "a"), 1, 2), "a")).toEqual([
      20, 280,
    ])
    const last = d.lanes[1].id
    expect(widths(setWidth(d, at(), look(d, "a"), last, 200), "a")).toEqual([
      100, 200,
    ])
  })

  it("keeps the shares when a tray gets wider", () => {
    const d = setSize(start(), at("a", "tray"), "width_mm", 600)
    expect(widths(d, "a")).toEqual([180, 420])
    expect(widths(d, "b")).toEqual([90, 210])
  })
})

describe("lanes", () => {
  it("splits what lies in a tray without lanes", () => {
    const d = draftOf(R)
    const got = addLane(d, at(), look(d, "a"))!
    expect(names(got.draft, "c")).toEqual(["All cables", "Lane 2"])
    expect(widths(got.draft, "a")).toEqual([150, 150])
    expect(look(got.draft, "a")[0].cables).toHaveLength(62)
  })

  it("splits the widest lane, everywhere or on one tray", () => {
    const d = start()
    const all = addLane(d, at(), look(d, "a"))!
    expect(names(all.draft, "d")).toEqual(["Power", "Data", "Lane 3"])
    expect(widths(all.draft, "a")).toEqual([90, 105, 105])
    const one = addLane(d, at("b", "tray"), look(d, "b"))!
    expect(names(one.draft, "a")).toEqual(["Power", "Data"])
    expect(names(one.draft, "b")).toEqual(["Power", "Data", "Lane 3"])
    // Off its only tray it is gone.
    const off = removeLane(one.draft, at("b", "tray"), one.lane)!
    expect(off.draft.lanes).toHaveLength(2)
    expect(widths(off.draft, "b")).toEqual([90, 210])
  })

  it("gives a tray a lane of the run back", () => {
    const d = start()
    const power = d.lanes[0].id
    const off = removeLane(d, at("d", "tray"), power)!
    expect(names(off.draft, "d")).toEqual(["Data"])
    expect(widths(off.draft, "d")).toEqual([300])
    const on = addLane(off.draft, at("d", "tray"), look(off.draft, "d"), power)!
    expect(names(on.draft, "d")).toEqual(["Power", "Data"])
    expect(on.draft.lanes).toHaveLength(2)
  })

  it("leaves what a lane took to its neighbour", () => {
    const d = start()
    const { draft, next } = removeLane(d, at(), d.lanes[0].id)!
    expect(next).toBe(d.lanes[1].id)
    expect(draft.lanes[0].takes).toEqual(["others", "power"])
    expect(draft.lanes[0].width_mm).toBe(300)
    expect(removeLane(draft, at(), next)).toBeNull()
  })

  it("lets one lane take a kind", () => {
    const d = start()
    const got = setTakes(d, d.lanes[1].id, "power", true)
    expect(got.lanes.map((l) => l.takes)).toEqual([[], ["others", "power"]])
  })
})

describe("cables by hand", () => {
  const numbers = (d: LaneDraft, lane: string) =>
    bundlesOf(heldOf(R, d), lane).map((b) => b.cables.length)

  it("goes into a lane and back", () => {
    const d = start()
    const [power, data] = d.lanes.map((l) => l.id)
    const put = place(d, at(), heldOf(R, d), ["c1", "c2", "hidden-1"], power)
    expect(look(put, "b")[0].cables.map((c) => c.id)).toEqual(["c1", "c2"])
    expect([...byHand(put, "a")]).toEqual(["c1", "c2"])
    const back = place(put, at(), heldOf(R, put), ["c1", "c2"], null)
    expect(back.placed).toEqual([])
    expect(numbers(back, data)).toEqual(numbers(d, data))
  })

  it("only on one tray, and off it again", () => {
    const d = start()
    const power = d.lanes[0].id
    const put = place(d, at("b", "tray"), heldOf(R, d), ["c1"], power)
    expect(look(put, "b")[0].cables).toHaveLength(1)
    expect(look(put, "a")[0].cables.map((c) => c.id)).toEqual(["p"])
    // Along the whole run, but on this tray by itself.
    const all = place(d, at(), heldOf(R, d), ["c1"], power)
    const off = place(all, at("b", "tray"), heldOf(R, all), ["c1"], null)
    expect(look(off, "b")[0].cables).toHaveLength(0)
    expect(look(off, "a")[0].cables).toHaveLength(2)
  })

  it("goes into another bundle or a new one, the rest filled round it", () => {
    const d = start()
    const data = d.lanes[1].id
    expect(numbers(d, data)).toEqual([24, 24, 13])
    const put = place(d, at(), heldOf(R, d), ["c0"], data, 2)
    expect(bundlesOf(heldOf(R, put), data)[1].cables).toContain("c0")
    const fresh = place(put, at(), heldOf(R, put), ["c5", "c6"], data, "new")
    expect(bundlesOf(heldOf(R, fresh), data).at(-1)?.cables).toEqual([
      "c5",
      "c6",
    ])
  })

  it("moves a bundle before another, and none of the others mix", () => {
    const d = start()
    const data = d.lanes[1].id
    const before = bundlesOf(heldOf(R, d), data).map((b) => b.cables.join())
    const got = moveBundle(d, at(), heldOf(R, d), data, 3, data, 1)
    const after = bundlesOf(heldOf(R, got), data).map((b) => b.cables.join())
    // The hidden cable can't be put anywhere by hand.
    const third = before[2].replace(",hidden-1", "")
    expect(after).toEqual([third, before[0], before[1], "hidden-1"])
    const last = moveBundle(d, at(), heldOf(R, d), data, 1, data, null)
    const end = bundlesOf(heldOf(R, last), data).map((b) => b.cables.join())
    expect(end).toEqual([before[1], before[2], before[0]])
  })

  it("moves a bundle with its name into another lane", () => {
    let d = start()
    const [power, data] = d.lanes.map((l) => l.id)
    d = { ...d, lanes: d.lanes.map((l) => ({ ...l, lay: "round" as const })) }
    d = nameBundle(d, heldOf(R, d), data, 2, "Uplinks")
    const was = bundlesOf(heldOf(R, d), data)[1].cables
    const got = moveBundle(d, at(), heldOf(R, d), data, 2, power, null)
    const there = bundlesOf(heldOf(R, got), power).at(-1)
    expect(there).toMatchObject({ name: "Uplinks", cables: was })
    expect(got.lanes[1].bundles).toEqual([])
  })
})

describe("two sets of lanes in one run", () => {
  const lanes = start().lanes
  const two = run({
    lane_set: "s1",
    lane_sets: ["s1", "s2"].map((id) => ({
      ...{ id, name: id, placed: [], tray_count: 2 },
      lanes: id === "s1" ? lanes : lanes.slice(0, 1),
    })),
    trays: R.trays.map((t, i) => ({ ...t, lane_set: i < 2 ? "s1" : "s2" })),
  })

  it("keeps both until somebody says otherwise", () => {
    const d = draftOf(two)
    expect(Object.keys(d.trays)).toEqual(["a", "b"])
    expect(othersOf(two, d).map((t) => t.id)).toEqual(["c", "d"])
    const all = joinAll(two, d)
    expect(payload(two, all).trays).toHaveLength(4)
    expect(payload(two, all)).toMatchObject({ lane_set: "s1", version: "v" })
  })
})

describe("what an edit changes", () => {
  const ids4 = ["a", "b", "c", "d"]
  it("counts the trays that look different", () => {
    const d = start()
    expect(changedTrays(R, draftOf(R), d)).toEqual(ids4)
    expect(changedTrays(R, d, d)).toEqual([])
    // c11 runs through a, b and d, not c.
    const moved = place(d, at(), heldOf(R, d), ["c11"], d.lanes[0].id)
    expect(changedTrays(R, d, moved)).toEqual(["a", "b", "d"])
    expect(
      changedTrays(R, d, setSize(d, at("c", "tray"), "width_mm", 100))
    ).toEqual(["c"])
  })
  it("finds the trays that are too full", () => {
    const d = setSize(start(), at("b", "tray"), "side_height_mm", 10)
    const cables = new Map(R.cables.map((c) => [c.id, c]))
    expect([...tooFull(d, heldOf(R, d), cables)]).toEqual(["b"])
  })
})
