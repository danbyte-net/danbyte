import { describe, expect, it } from "vitest"

import { closest, fitScale, runBox, runHeight, whole, zoomed } from "./run-view"

const box = runBox([
  {
    points: [
      [2, 4],
      [42, 4],
    ],
  },
  {
    points: [
      [42, 4],
      [42, 64],
    ],
  },
])

describe("the map of a run", () => {
  it("is as high as the run needs, within its limits", () => {
    expect(runHeight(box, 600, 360)).toBe(360)
    expect(runHeight(box, 600, 200)).toBe(200)
    expect(runHeight({ x: 0, y: 0, w: 20, h: 0 }, 600, 360)).toBe(104)
    expect(runHeight({ x: 0, y: 0, w: 20, h: 8 }, 600, 360)).toBe(204)
  })

  it("keeps the point under the mouse, and goes back to all of it", () => {
    const fit = fitScale(box, 600, 360)
    const from = whole(box)
    const off: [number, number] = [60, -90]
    const at = (v: typeof from) =>
      v.middle.map((m, i) => m + off[i] / (fit * v.zoom))
    const near = zoomed(from, 2, box, fit, off)
    expect(near.zoom).toBe(2)
    at(near).forEach((v, i) => expect(v).toBeCloseTo(at(from)[i]))
    expect(zoomed(near, 0.1, box, fit, off)).toEqual(from)
    const most = zoomed(near, 1000, box, fit)
    expect(closest(most, fit)).toBe(true)
    expect(closest(near, fit)).toBe(false)
  })
})
