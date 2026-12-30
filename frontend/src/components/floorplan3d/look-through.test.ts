import { describe, expect, it } from "vitest"

import { FLAT_MAX_DEG, lensPicture } from "./look-through"

const RAD = Math.PI / 180

describe("lensPicture", () => {
  it("shows the lens's own angles in its frame", () => {
    const lens = { h: 90, v: 60 }
    const { box, fov } = lensPicture(lens, 1000, 800)
    const px = 800 / (2 * Math.tan((fov / 2) * RAD))
    expect(box.width / 2 / px).toBeCloseTo(Math.tan(45 * RAD))
    expect(box.height / 2 / px).toBeCloseTo(Math.tan(30 * RAD))
    expect(box.left + box.width / 2).toBeCloseTo(500)
  })

  it("fits a tall and a wide canvas", () => {
    for (const [w, h] of [
      [400, 1000],
      [1600, 500],
    ]) {
      const { box } = lensPicture({ h: 100, v: 50 }, w, h)
      expect(box.left).toBeGreaterThanOrEqual(0)
      expect(box.top).toBeGreaterThanOrEqual(0)
    }
  })

  it("draws a round lens no wider than a flat picture can be", () => {
    const { fov } = lensPicture({ h: 180, v: 180 }, 800, 800)
    expect(fov).toBeGreaterThanOrEqual(FLAT_MAX_DEG)
    expect(fov).toBeLessThan(180)
  })
})
