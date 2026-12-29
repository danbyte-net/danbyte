import { describe, expect, it } from "vitest"
import * as THREE from "three"

import {
  atRest,
  cableLevel,
  cablePieces,
  pickBoxes,
  pickCable,
  thinPoints,
} from "./cable-tubes-3d"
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

describe("atRest", () => {
  it("draws a guess thinner, and leaves the others as they are", () => {
    const tubes = [tube("a", 0)]
    expect(atRest(tubes, false)).toBe(tubes)
    const [t] = atRest(tubes, true)
    expect(t.jacket.radius).toBeLessThan(tubes[0].jacket.radius)
    expect(t.points).toBe(tubes[0].points)
  })
})

describe("pickCable", () => {
  // A full tray: 20 side by side, 5 layers.
  const tubes = Array.from({ length: 100 }, (_, i) =>
    tube(`c${i}`, (i % 20) * 0.0063, Math.floor(i / 20) * 0.0063)
  )
  const boxes = pickBoxes(tubes)

  it("hits the cable on top where the pointer is", () => {
    for (const col of [0, 7, 19]) {
      const hit = pickCable(tubes, boxes, down(2, col * 0.0063 + 0.001), 0.0005)
      expect(tubes[hit!.index].cableId).toBe(`c${80 + col}`)
      expect(hit!.distance).toBeCloseTo(2 - 4 * 0.0063, 2)
    }
  })

  it("takes the nearest one a few pixels off, and none further away", () => {
    const hit = pickCable(tubes, boxes, down(2, -0.004), 0.0005)
    expect(hit!.index % 20).toBe(0)
    expect(pickCable(tubes, boxes, down(2, -0.02), 0.0005)).toBeNull()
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

describe("cablePieces", () => {
  it("cuts a cable on its straights, with nothing lost in between", () => {
    const t: CableTube = {
      ...tube("a", 0),
      points: [
        [0, 0, 0],
        [4, 0, 0],
        [4.02, 0, 0.01],
        [4.03, 0, 0.03],
        [4.03, 0, 6],
      ],
    }
    const pieces = cablePieces(t)
    expect(pieces.length).toBeGreaterThan(4)
    pieces.slice(1).forEach((p, i) => {
      expect(p.points[0]).toEqual(pieces[i].points.at(-1))
    })
    const cuts = pieces.slice(1).map((p) => p.points[0])
    // None in the bend.
    expect(cuts.every((c) => c[0] < 3.9 || (c[0] === 4.03 && c[2] > 0.1))).toBe(
      true
    )
    expect(pieces.flatMap((p) => p.points)).toEqual(
      expect.arrayContaining(t.points)
    )
  })
})
