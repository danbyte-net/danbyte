import { describe, expect, it } from "vitest"

import { strapGeometry } from "./strap-geometry"

// Two cables beside each other, a strap round them, along +x and aslant.
const cables: [number, number, number][] = [
  [-0.003, 0, 0.003],
  [0.003, 0, 0.003],
]

describe("strapGeometry", () => {
  it.each([
    [1, 0],
    [0.6, 0.8],
  ] as [number, number][])(
    "lies tight round its cables along %s, %s",
    (...u) => {
      const g = strapGeometry([{ at: [1, 2, 3], u, cables }])
      const p = g.getAttribute("position")
      const out = { x: 0, up: 0, down: 0 }
      for (let i = 0; i < p.count; i++) {
        const [dx, dz] = [p.getX(i) - 1, p.getZ(i) - 3]
        const side = -dx * u[1] + dz * u[0]
        const y = p.getY(i) - 2
        // Never inside a cable.
        for (const [x, cy, r] of cables)
          expect(Math.hypot(side - x, y - cy)).toBeGreaterThan(r - 1e-5)
        out.x = Math.max(out.x, Math.abs(side))
        out.up = Math.max(out.up, y)
        out.down = Math.max(out.down, -y)
      }
      expect(out.x).toBeCloseTo(0.008, 4)
      expect(out.down).toBeCloseTo(0.005, 4)
      // Two layers on top, where its end lies over it.
      expect(out.up).toBeCloseTo(0.007, 4)
    }
  )

  it("shows its outside", () => {
    const g = strapGeometry([{ at: [0, 0, 0], u: [0.6, 0.8], cables }])
    const p = g.getAttribute("position")
    const n = g.getAttribute("normal")
    const ix = g.getIndex()!
    const v = (a: typeof p, i: number) => [a.getX(i), a.getY(i), a.getZ(i)]
    for (let t = 0; t < ix.count; t += 3) {
      const [a, b, c] = [0, 1, 2].map((k) => ix.getX(t + k))
      const [A, B, C] = [a, b, c].map((i) => v(p, i))
      const e = B.map((q, k) => q - A[k])
      const f = C.map((q, k) => q - A[k])
      const face = [
        e[1] * f[2] - e[2] * f[1],
        e[2] * f[0] - e[0] * f[2],
        e[0] * f[1] - e[1] * f[0],
      ]
      const size = Math.hypot(...face)
      if (size < 1e-9) continue
      const way = [0, 1, 2].map((k) => v(n, a)[k] + v(n, b)[k] + v(n, c)[k])
      expect(
        face.reduce((q, x, k) => q + x * way[k], 0) / size
      ).toBeGreaterThan(-0.05)
    }
  })
})
