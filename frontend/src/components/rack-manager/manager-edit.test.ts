import { describe, expect, it } from "vitest"

import {
  bundlesOf,
  byHand,
  draftOf,
  moveBundle,
  nameBundle,
  openingSections,
  outSections,
  payload,
  toAutomatic,
  toOpening,
  toWayOut,
} from "./manager-edit"
import type { ManagerDraft } from "./manager-edit"
import { manager } from "./manager-fixture"

const m = manager()
const start = draftOf(m)
const inside = (d: ManagerDraft, id: string) =>
  openingSections(m, d, "top")
    .find((s) => s.id === id)!
    .cables.map((c) => c.id)
const left = (d: ManagerDraft) =>
  bundlesOf(m, d, "left").map((b) => [b.name, b.cables])

describe("openings", () => {
  it("shows each cable in the one nearest to its port", () => {
    expect(inside(start, "top:1")).toHaveLength(6)
    expect(
      openingSections(m, start, "bottom").flatMap((s) => s.cables)
    ).toEqual([])
    const [s] = openingSections(m, start, "top")
    // Six of 6 mm in 800 mm² that may be used.
    expect(s.full).toBeCloseTo((100 * 6 * Math.PI * 9) / 800)
    expect(s.tooFull).toBe(false)
  })

  it("moves the ones that may be moved, and back", () => {
    const d = toOpening(m, start, ["c1 A", "hidden-1 A", "m1 A"], "top:3")
    expect(inside(d, "top:3")).toEqual(["c1 A", "m1 A"])
    expect(byHand(m, d)).toEqual(new Set(["c1 A", "m1 A"]))
    expect(payload(m, d).openings).toEqual({
      c1: { A: "top:3" },
      m1: { A: "top:3" },
    })
    expect(toOpening(m, d, ["c1 A", "m1 A"], null).openings).toEqual({})
    // Its own one is no choice, nor one on the other side of the manager.
    expect(toOpening(m, d, ["c1 A"], "top:1").openings).toEqual({
      m1: { A: "top:3" },
    })
    expect(toOpening(m, start, ["c1 A"], "bottom:1")).toBe(start)
  })

  it("marks one that holds too much", () => {
    const few = manager({
      openings: m.openings.map((o) => ({ ...o, usable_mm2: 100 })),
    })
    expect(openingSections(few, start, "top")[0].tooFull).toBe(true)
  })
})

describe("ways out", () => {
  it("bundles the cables of one device by itself", () => {
    expect(left(start)).toEqual([["", ["c1", "c2", "c3", "hidden-1"]]])
    const [l, r] = outSections(m, start)
    expect([l.rings.length, r.cables.length]).toEqual([1, 2])
    expect(r.x).toBe(50)
  })

  it("leads a cable out the other way, in a new bundle", () => {
    const d = toWayOut(m, start, ["c1"], "right", "new")
    expect(d.waysOut).toEqual({ c1: "right" })
    expect(bundlesOf(m, d, "right").map((b) => b.cables)).toEqual([
      ["c1"],
      ["c4", "m1"],
    ])
    // Back to the side it takes by itself: no choice any more.
    expect(toWayOut(m, d, ["c1"], "left", 1).waysOut).toEqual({})
    expect(toAutomatic(m, d, ["c1"])).toEqual(start)
  })

  it("keeps one with a route set by hand, and one not to be seen", () => {
    expect(toWayOut(m, start, ["m1", "hidden-1"], "left", "new")).toBe(start)
    // But it may lie in another bundle where it leaves.
    const d = toWayOut(m, start, ["m1"], "right", "new")
    expect(d.waysOut).toEqual({})
    expect(d.bundles[0].cables).toEqual(["m1"])
  })

  it("puts cables in a bundle that was automatic", () => {
    const d = toWayOut(m, start, ["c4"], "left", 1)
    expect(left(d)).toEqual([["", ["c1", "c2", "c3", "hidden-1", "c4"]]])
    expect(d.bundles).toHaveLength(1)
  })

  it("names, orders and moves bundles", () => {
    let d = toWayOut(m, start, ["c1"], "left", "new")
    d = nameBundle(m, d, "left", 1, "Uplinks")
    expect(left(d)).toEqual([
      ["Uplinks", ["c1"]],
      ["", ["c2", "c3", "hidden-1"]],
    ])
    expect(left(moveBundle(m, d, "left", 1, "left", null))).toEqual([
      ["", ["c2", "c3", "hidden-1"]],
      ["Uplinks", ["c1"]],
    ])
    expect(left(moveBundle(m, d, "left", 2, "left", 1))).toEqual([
      ["", ["c2", "c3", "hidden-1"]],
      ["Uplinks", ["c1"]],
    ])
    const over = moveBundle(m, d, "left", 1, "right", null)
    expect(left(over)).toEqual([["", ["c2", "c3", "hidden-1"]]])
    expect(bundlesOf(m, over, "right")[0]).toMatchObject({
      name: "Uplinks",
      cables: ["c1"],
    })
    expect(over.waysOut).toEqual({ c1: "right" })
  })
})
