import { describe, expect, it } from "vitest"

import { depthToBox } from "./device-model-port-markers"

describe("depthToBox", () => {
  const size: [number, number, number] = [0.14, 0.15, 0.12]

  it("is 0 for a port on the front face", () => {
    expect(depthToBox([0, 0.1, -0.06], [0, 0, -1], size)).toBeCloseTo(0)
  })

  it("reaches a recessed front port out to the face", () => {
    // A stepped front: the jack 30 mm behind the box's front.
    expect(depthToBox([0.01, 0.1, -0.03], [0, 0, -1], size)).toBeCloseTo(0.03)
  })

  it("reaches a port under a ledge down to the bottom", () => {
    expect(depthToBox([0, 0.02, 0], [0, -1, 0], size)).toBeCloseTo(0.02)
  })

  it("is 0 for a port outside the box", () => {
    expect(depthToBox([0, 0.1, -0.07], [0, 0, -1], size)).toBe(0)
  })
})
