import { describe, expect, it } from "vitest"
import * as THREE from "three"

import { cableLevel, pickBoxes, pickCable, thinPoints } from "./cable-tubes-3d"
import type { CableTube } from "./cable-tubes-3d"

const tube = (id: string, z: number, y = 0): CableTube => ({
  cableId: id,
  points: [
    [0, y, z],
    [5, y, z],
  ],
  color: "#fff",
  radius: 0.003,
  jacket: { radius: 0.003, pitch: 0, count: 1 },
  startUp: null,
  endUp: null,
  apart: [0, 0],
})
const down = (x: number, z: number) =>
  new THREE.Ray(new THREE.Vector3(x, 2, z), new THREE.Vector3(0, -1, 0))

describe("pickCable", () => {
  // A full tray: 20 side by side, 5 layers.
  const tubes = Array.from({ length: 100 }, (_, i) =>
    tube(`c${i}`, (i % 20) * 0.0063, Math.floor(i / 20) * 0.0063)
  )
  const boxes = pickBoxes(tubes)

  it("hits the cable on top where the pointer is", () => {
    for (const col of [0, 7, 19]) {
      const hit = pickCable(tubes, boxes, down(2, col * 0.0063 + 0.001), 0.001)
      expect(tubes[hit!.index].cableId).toBe(`c${80 + col}`)
      expect(hit!.distance).toBeCloseTo(2 - 4 * 0.0063, 2)
    }
  })

  it("takes the nearest one a pixel or two off, and none further away", () => {
    const hit = pickCable(tubes, boxes, down(2, -0.004), 0.001)
    expect(hit!.index % 20).toBe(0)
    expect(pickCable(tubes, boxes, down(2, -0.02), 0.001)).toBeNull()
  })
})

describe("cableLevel", () => {
  it("goes from round tubes to lines with the distance", () => {
    expect(cableLevel(600, "line")).toBe("fine")
    expect(cableLevel(250, "line")).toBe("coarse")
    expect(cableLevel(100, "coarse")).toBe("line")
    // Holds on at the border.
    expect(cableLevel(160, "line")).toBe("line")
    expect(cableLevel(160, "coarse")).toBe("coarse")
  })
})

describe("thinPoints", () => {
  it("keeps the ends and the turns of a line, not its straight middle", () => {
    const line = Array.from({ length: 50 }, (_, i): [number, number, number] =>
      i < 25 ? [i, 0, 0] : [24, 0, i - 24]
    )
    expect(thinPoints(line)).toEqual([
      [0, 0, 0],
      [24, 0, 0],
      [24, 0, 25],
    ])
  })
})
