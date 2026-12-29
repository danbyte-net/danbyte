import { describe, expect, it } from "vitest"

import { CableWayStore } from "@/lib/cable-way-store"

import { ownBoxes, rangeAt } from "./cable-ways-3d"
import { cordMesh } from "./cord-mesh"
import type { ScenePathway } from "./way-geometry"

describe("the merged cables mesh", () => {
  it("builds one ring per point and finds a picked triangle's cable", () => {
    const { geometry, ranges } = cordMesh(
      ["a", "b"].map((cableId) => ({
        cableId,
        points: [
          [0, 0, 0],
          [0, 1, 0],
          [1, 1, 0],
        ],
        color: "#2563eb",
        jacket: { radius: 0.003, pitch: 0, count: 1 },
      })),
      { sides: 6 }
    )!
    const pos = geometry.getAttribute("position")
    expect(pos.count).toBe(2 * 3 * 6)
    expect(geometry.getIndex()!.count / 3).toBe(2 * 2 * 6 * 2)
    // Every ring point is the radius from its centre.
    const r = Math.hypot(pos.getX(0), pos.getY(0), pos.getZ(0))
    expect(r).toBeCloseTo(0.003, 9)
    expect(rangeAt(ranges, 0)).toBe("a")
    expect(rangeAt(ranges, 30)).toBe("b")
    expect(rangeAt(ranges, 48)).toBeNull()
  })

  it("rounds the corners it is given a bend for", () => {
    const corner = {
      cableId: "a",
      points: [
        [0, 0, 0],
        [0, 1, 0],
        [1, 1, 0],
      ] as [number, number, number][],
      color: "#2563eb",
      jacket: { radius: 0.003, pitch: 0, count: 1 },
    }
    const rings = (bend?: number) =>
      cordMesh([{ ...corner, bend }], { sides: 6 })!.geometry.getAttribute(
        "position"
      ).count / 6
    expect(rings()).toBe(3)
    // A quarter turn in steps of 9 degrees, and the two ends.
    expect(rings(0.025)).toBe(13)
  })
})

describe("the pick store", () => {
  it("selects, toggles and tells its readers", () => {
    const s = new CableWayStore()
    let n = 0
    s.subscribe(() => n++)
    s.select("c1")
    s.select("c1")
    s.toggle("c1")
    expect(s.selected).toBeNull()
    expect(n).toBe(2)
  })
})

describe("Danbyte's own managers", () => {
  it("draws a channel open on its cables' side, with fingers at its pitch", () => {
    const p: ScenePathway = {
      key: "path:vertical:left:full",
      id: null,
      source: "default",
      kind: "vertical",
      subkind: "finger",
      side: "left",
      face: "full",
      surface: "",
      u_from: 1,
      u_to: 2,
      inner_w_mm: 150,
      inner_d_mm: 120,
      fill_limit_pct: 40,
      label: "Left",
      addon: false,
      geo: {
        x0: -454,
        x1: -300,
        y0: 438,
        y1: 562,
        z0: 100,
        z1: 188.9,
        cx: -377,
        cy: 500,
        wall: 2,
        open: "front",
        pitch_mm: 44.45,
      },
    }
    const boxes = ownBoxes(new Map([[p.key, p]]), 1, null)
    // Three walls (the front is open) and two fingers per pitch.
    expect(boxes.length).toBe(3 + 2 * 2)
    // The fill overlay never repaints a manager: it adds a strip instead.
    const filled = ownBoxes(
      new Map([[p.key, p]]),
      1,
      new Map([[p.key, "#16a34a"]])
    )
    expect(filled.map((x) => x.color)).toEqual(boxes.map((x) => x.color))
    for (const b of boxes) {
      expect(b.c[0]).toBeGreaterThan(0.29)
      expect(b.c[0]).toBeLessThan(0.46)
    }
  })
})
