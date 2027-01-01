import { describe, expect, it } from "vitest"

import {
  bundlesOf,
  byHand,
  draftOf,
  dropOnOpening,
  endsIn,
  fullOf,
  nameBundle,
  openingOf,
  payload,
  moveBundle,
  toAutomatic,
  toInside,
  toOpening,
  toWayOut,
} from "./manager-edit"
import type { ManagerDraft } from "./manager-edit"
import { manager } from "./manager-fixture"

const m = manager()
const start = draftOf(m)
const inside = (d: ManagerDraft, id: string) =>
  m.cables
    .filter((c) => c.ends.some((e) => openingOf(c, e, d) === id))
    .map((c) => c.id)
const left = (d: ManagerDraft) =>
  bundlesOf(m, d, "left").map((b) => [b.name, b.cables])

describe("openings", () => {
  it("leads each cable through the one nearest to its port", () => {
    expect(inside(start, "top:1")).toHaveLength(6)
    // Six of 6 mm in 800 mm² that may be used.
    const full = fullOf(m, start)
    expect(full.get("top:1")).toBeCloseTo((100 * 6 * Math.PI * 9) / 800)
    expect(full.get("left")).toBeCloseTo((100 * 4 * Math.PI * 9) / 1600)
    expect(full.get("top:2")).toBeUndefined()
  })

  it("moves the ones that may be moved, and back", () => {
    const d = toOpening(m, start, ["c1", "hidden-1", "m1"], "top:3")
    expect(inside(d, "top:3")).toEqual(["c1", "m1"])
    expect(byHand(d)).toEqual(new Set(["c1", "m1"]))
    expect(payload(m, d).openings).toEqual({
      c1: { A: "top:3" },
      m1: { A: "top:3" },
    })
    expect(toAutomatic(m, d, ["c1", "m1"]).openings).toEqual({})
    // Its own one is no choice, nor one on the other side of the manager.
    expect(toOpening(m, d, ["c1"], "top:1").openings).toEqual({
      m1: { A: "top:3" },
    })
    expect(toOpening(m, start, ["c1"], "bottom:1")).toBe(start)
  })
})

describe("ways out", () => {
  it("bundles the cables of one device by itself", () => {
    expect(left(start)).toEqual([["", ["c1", "c2", "c3", "hidden-1"]]])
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
    expect(toWayOut(m, d, ["c1"], "left", null)).toEqual(start)
  })

  it("moves a whole bundle to the other side, with its name", () => {
    const named = nameBundle(m, start, "left", 1, "Uplinks")
    // One the reader may not view stays where it is.
    const ids = ["c1", "c2", "c3"]
    const d = moveBundle(m, named, "left", 1, "right")
    expect(bundlesOf(m, d, "right")[0]).toMatchObject({
      name: "Uplinks",
      cables: ids,
    })
    expect(bundlesOf(m, d, "left").map((x) => [x.name, x.cables])).toEqual([
      ["Uplinks", ["hidden-1"]],
    ])
    // One nobody made or named: its cables go, there is nothing to keep.
    expect(moveBundle(m, start, "left", 1, "right").bundles).toEqual([])
    expect(moveBundle(m, start, "left", 1, "left")).toBe(start)
  })

  it("leads it there without a bundle of its own", () => {
    const d = toWayOut(m, start, ["c1"], "right", null)
    expect(d.waysOut).toEqual({ c1: "right" })
    expect(d.bundles).toEqual([])
  })

  it("keeps the ones that can't leave there", () => {
    expect(toWayOut(m, start, ["hidden-1"], "left", "new")).toBe(start)
    // One may lie in another bundle where it leaves already.
    const d = toWayOut(m, start, ["m1"], "right", "new")
    expect(d.waysOut).toEqual({})
    expect(d.bundles[0].cables).toEqual(["m1"])
  })

  it("leads one between two ports out by a side, and back inside", () => {
    const end = m.cables[0].ends[0]
    const two = manager({
      cables: [
        {
          ...m.cables[0],
          way_out: "",
          auto_way_out: "",
          ends: [
            end,
            { ...end, end: "B", side: "bottom", auto_opening: "bottom:1" },
          ],
        },
      ],
    })
    const from = draftOf(two)
    expect(toWayOut(two, from, ["c1"], "rear", null)).toBe(from)
    const d = toWayOut(two, from, ["c1"], "left", null)
    expect(d.waysOut).toEqual({ c1: "left" })
    expect(endsIn(two.cables[0], d).map((e) => e.end)).toEqual(["A"])
    // Another opening at the port it goes in by: it still leaves left.
    expect(dropOnOpening(two, d, ["c1"], "top:2").waysOut).toEqual({
      c1: "left",
    })
    expect(dropOnOpening(two, d, ["c1"], "bottom:2")).toEqual({
      openings: { c1: { B: "bottom:2" } },
      waysOut: {},
      bundles: [],
    })
    // One that goes round by itself is told to stay.
    const round = manager({
      cables: [{ ...two.cables[0], way_out: "left", auto_way_out: "left" }],
    })
    expect(toInside(round, draftOf(round), ["c1"]).waysOut).toEqual({
      c1: "in",
    })
  })

  it("puts cables in a bundle that was automatic, and names it", () => {
    const d = toWayOut(m, start, ["c4"], "left", 1)
    expect(left(d)).toEqual([["", ["c1", "c2", "c3", "hidden-1", "c4"]]])
    expect(d.bundles).toHaveLength(1)
    expect(left(nameBundle(m, d, "left", 1, "Uplinks"))[0][0]).toBe("Uplinks")
  })
})
