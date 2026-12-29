import { describe, expect, it } from "vitest"
import * as THREE from "three"

import { placeLoops } from "./cable-loops"
import type { LoopInput } from "./cable-loops"
import { pickCord } from "./cord-pick"
import { LOOP_SEGMENTS, buildLoopMesh, loopBoxes } from "./loop-mesh"
import type { LoopTube } from "./loop-mesh"
import type { Vec3 } from "./way-geometry"

const R = 0.003
/** One pixel at one metre: 0.5 mm. The eye is one metre away. */
const PIXEL = 0.0005
const mm = (v: number) => v / 1000

/** A straight cord across the view at height `y`, `z` behind the plane. */
const across = (y: number, z = 0) => ({
  points: [
    [-0.2, mm(y), mm(z)],
    [0.2, mm(y), mm(z)],
  ] as Vec3[],
  radius: R,
})
type Cords = ReturnType<typeof across>[]
const at = (cords: Cords, y: number, held: number | null = null) =>
  pickCord(
    cords,
    loopBoxes(cords as unknown as LoopTube[]),
    new THREE.Ray(new THREE.Vector3(0, mm(y), -1), new THREE.Vector3(0, 0, 1)),
    PIXEL,
    held
  )

describe("the cord under the pointer", () => {
  it("is the one whose surface is in front, not whose middle is nearer", () => {
    // The ray grazes the first (its middle nearer) and meets the second.
    const cords = [across(0, 0), across(2.9, 1)]
    expect(at(cords, 2.9)).toMatchObject({ index: 1, direct: true })
  })

  it("may be missed by a few pixels, but one under it always wins", () => {
    expect(at([across(0)], 4.5)).toMatchObject({ index: 0, direct: false })
    expect(at([across(0)], 5.5)).toBeNull()
    // Near the front one, on the one behind.
    expect(at([across(0), across(6, 20)], 4)?.index).toBe(1)
    // Between two: the nearer.
    expect(at([across(0), across(9)], 5)?.index).toBe(1)
  })

  it("keeps the pointer until it is clearly on another", () => {
    const cords = [across(0, 5), across(5, 0)]
    // On both; the front one only just.
    expect(at(cords, 2.2)?.index).toBe(1)
    expect(at(cords, 2.2, 0)?.index).toBe(0)
    expect(at(cords, 3, 0)?.index).toBe(1)
    // Off its edge a little further than another would be picked.
    expect(at([across(0)], -6, 0)?.index).toBe(0)
    expect(at([across(0)], -7, 0)).toBeNull()
  })

  /** 48 cords from two panels to the switch between them. */
  const bundle = () => {
    const cords = Array.from({ length: 48 }, (_, i): LoopInput => {
      const out: Vec3 = [0, 0, -1]
      return {
        id: `c-${i}`,
        numid: i,
        kind: "copper",
        radius: R,
        a: {
          p: [0.2 - (i % 24) * 0.0165, i < 24 ? 0.0445 : -0.0445, 0],
          dir: out,
        },
        b: { p: [0.2 - i * 0.0082, i % 2 ? 0.006 : -0.006, 0], dir: out },
      }
    })
    const placed = placeLoops(cords, LOOP_SEGMENTS)
    return cords.map(
      (c) =>
        ({
          cableId: c.id,
          points: placed.get(c.id)!,
          radius: R,
          color: "#fff",
          jacket: { radius: R, pitch: 0, count: 1 },
          bend: 0.025,
          startUp: null,
          endUp: null,
          apart: [0, 0],
        }) as unknown as LoopTube
    )
  }
  const EYE = new THREE.Vector3(0.3, 0.3, -1.2)
  const spots = (n: number) =>
    Array.from({ length: n }, (_, i) =>
      new THREE.Vector3(
        ((i * 0.618) % 1) * 0.36 - 0.18,
        ((i * 0.414) % 1) * 0.12 - 0.06,
        -0.035
      )
        .sub(EYE)
        .normalize()
    )

  it("is the one drawn there, in a bundle", () => {
    const tubes = bundle()
    const boxes = loopBoxes(tubes)
    const { geometry, ranges } = buildLoopMesh(tubes, "fine")!
    const mesh = new THREE.Mesh(geometry)
    let seen = 0
    let wrong = 0
    for (const dir of spots(800)) {
      const caster = new THREE.Raycaster(EYE, dir)
      const real = caster.intersectObject(mesh).at(0)
      if (!real) continue
      seen++
      const first = real.faceIndex! * 3
      const drawn = ranges.findIndex(
        (r) => first >= r.start && first < r.start + r.count
      )
      if (pickCord(tubes, boxes, caster.ray, PIXEL)?.index !== drawn) wrong++
    }
    expect(seen).toBeGreaterThan(300)
    // The drawn cord has eight sides, the picked one is round.
    expect(wrong / seen).toBeLessThan(0.02)
  })

  it("does not change while the pointer stands still", () => {
    const tubes = bundle()
    const boxes = loopBoxes(tubes)
    let held: number | null = null
    for (const dir of spots(300)) {
      const ray = new THREE.Ray(EYE, dir)
      const first: number | null =
        pickCord(tubes, boxes, ray, PIXEL, held)?.index ?? null
      const again = pickCord(tubes, boxes, ray, PIXEL, first)?.index ?? null
      expect(again).toBe(first)
      held = first
    }
  })
})
