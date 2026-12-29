import { describe, expect, it } from "vitest"
import type * as THREE from "three"

import type { Pt } from "../floorplan/raised-floor-shape"
import { openedFloor, slabOpenings } from "./floor-tiles"
import { pedestalPoints } from "./raised-floor-mesh"

const box = (x: number, z: number, w: number, d: number): Pt[] => [
  [x, z],
  [x + w, z],
  [x + w, z + d],
  [x, z + d],
  [x, z],
]
const room = box(0, 0, 10, 8).slice(0, -1)

/** The area of a flat geometry; negative where it faces down. */
function area(g: THREE.BufferGeometry): number {
  const p = g.getAttribute("position")
  const i = g.getIndex()!
  let sum = 0
  for (let k = 0; k < i.count; k += 3) {
    const [a, b, c] = [0, 1, 2].map((n) => i.getX(k + n))
    sum +=
      ((p.getZ(b) - p.getZ(a)) * (p.getX(c) - p.getX(a)) -
        (p.getX(b) - p.getX(a)) * (p.getZ(c) - p.getZ(a))) /
      2
  }
  return sum
}
const open = (outlines: Pt[][][]) =>
  area(openedFloor(room, slabOpenings(outlines), { w: 10, d: 8 }))

describe("the slab under lifted floors", () => {
  it("is whole without one, and faces up", () => {
    expect(open([])).toBeCloseTo(80)
  })
  it("is open under one, at the room's edge and beside another", () => {
    expect(open([[box(2, 2, 3, 2)]])).toBeCloseTo(74, 1)
    expect(open([[box(0, 0, 3, 8)], [box(3, 0, 2, 8)]])).toBeCloseTo(40, 1)
  })
  it("keeps the island inside a ring of raised floor", () => {
    expect(open([[box(1, 1, 6, 6), box(3, 3, 2, 2)]])).toBeCloseTo(48, 1)
  })
})

describe("pedestalPoints", () => {
  it("stands one under every tile corner, once", () => {
    const line = box(0, 0, 3, 1.8)
    const pts = pedestalPoints([line.slice(0, -1)], [line])
    expect(pts).toHaveLength(6 * 4)
  })
  it("stays inside a turned floor", () => {
    const c = Math.cos(0.4)
    const s = Math.sin(0.4)
    const line = box(0, 0, 3, 1.8).map(([x, z]): Pt => [
      x * c - z * s,
      x * s + z * c,
    ])
    expect(pedestalPoints([line.slice(0, -1)], [line])).toHaveLength(24)
  })
})
