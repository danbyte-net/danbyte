import { describe, expect, it } from "vitest"

import { TEXTURES } from "@/lib/building-materials"
import { ceilingGeometry, surfaceMaterial } from "./building-material"

const SQUARE = [
  [0, 0],
  [4, 0],
  [4, 3],
  [0, 3],
] as const

/** Each triangle's normal as its corners give it, and as it is stored. */
function faces(outline: readonly (readonly [number, number])[], thick: number) {
  const g = ceilingGeometry(outline, thick)
  const p = g.getAttribute("position")
  const n = g.getAttribute("normal")
  const out = []
  for (let i = 0; i < p.count; i += 3) {
    const v = [0, 1, 2].map((k) => [
      p.getX(i + k),
      p.getY(i + k),
      p.getZ(i + k),
    ])
    const [a, b] = [1, 2].map((k) => v[k].map((c, j) => c - v[0][j]))
    const cross = [
      a[1] * b[2] - a[2] * b[1],
      a[2] * b[0] - a[0] * b[2],
      a[0] * b[1] - a[1] * b[0],
    ]
    const len = Math.hypot(...cross)
    const mid = [0, 1, 2].map((j) => (v[0][j] + v[1][j] + v[2][j]) / 3)
    out.push({
      wound: cross.map((c) => Math.round(c / len) + 0),
      normal: [n.getX(i), n.getY(i), n.getZ(i)].map((c) => c + 0),
      mid,
    })
  }
  return out
}

describe("ceilingGeometry", () => {
  it.each([
    ["one way round", SQUARE],
    ["the other way round", [...SQUARE].reverse()],
  ])("faces down and out, drawn %s", (_, outline) => {
    const all = faces(outline, 0.2)
    expect(all).toHaveLength(2 + 4 * 2)
    for (const f of all) {
      expect(f.wound).toEqual(f.normal)
      // Away from the middle of the room, or down.
      const out = f.normal[0] * (f.mid[0] - 2) + f.normal[2] * (f.mid[2] - 1.5)
      expect(f.normal[1] === -1 || out > 0).toBe(true)
    }
  })

  it("is a plane without a thickness", () => {
    expect(faces(SQUARE, 0)).toHaveLength(2)
  })
})

describe("surfaceMaterial", () => {
  it("sees through glass only", () => {
    for (const t of TEXTURES)
      expect(surfaceMaterial(t.value, t.color).transparent).toBe(
        t.value === "glass"
      )
  })
})
