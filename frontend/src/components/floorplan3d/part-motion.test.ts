import * as THREE from "three"
import { describe, expect, it } from "vitest"

import { LID, MID_BAY, PLAYED, movingModel } from "./moving-model.fixture"
import { PartMotion, onParts } from "./part-motion"

const same = <T>(t: T) => t
const port = (part?: string) => ({
  at: [0, 0.03, -0.28] as [number, number, number],
  normal: [0, 0, 1] as [number, number, number],
  part,
})
const run = (m: PartMotion) => {
  let frames = 0
  while (m.moving && frames < 1000) {
    m.step(1 / 60)
    frames += 1
  }
  return frames
}

describe("PartMotion", () => {
  it("lets nothing in a part be reached until it stands open", () => {
    const m = new PartMotion()
    m.attach(movingModel())
    expect(m.isReachable("Mid Bay")).toBe(false)
    m.open(MID_BAY, false)
    m.step(10)
    m.step(0.1)
    expect(m.moving).toBe(true)
    expect(m.isReachable("Mid Bay")).toBe(false)
    expect(run(m)).toBeGreaterThan(10)
    expect(m.isReachable("Mid Bay")).toBe(true)
    // Slid away, but hidden.
    expect(m.isReachable("Lid")).toBe(false)
    m.open(null, false)
    expect(m.isReachable("Mid Bay")).toBe(false)
    run(m)
    expect(m.isReachable("Mid Bay")).toBe(false)
  })

  it("jumps in one go under less motion", () => {
    const m = new PartMotion()
    m.attach(movingModel())
    let moves = 0
    m.follow(() => (moves += 1))
    m.open(MID_BAY, true)
    expect(m.moving).toBe(false)
    expect(moves).toBe(1)
    expect(m.isReachable("Mid Bay")).toBe(true)
  })

  it("plays an animation at its own length, and jumps to its end", () => {
    const m = new PartMotion()
    m.attach(movingModel())
    m.open(PLAYED, false)
    // One second at 60 a second, and the frame that starts the clock.
    expect(Math.abs(run(m) - 61)).toBeLessThan(3)
    expect(m.isReachable("Mid Bay")).toBe(true)
    m.open(null, true)
    expect(m.isReachable("Mid Bay")).toBe(false)
    m.open(PLAYED, true)
    expect(m.moving).toBe(false)
    expect(m.isReachable("Mid Bay")).toBe(true)
  })

  it("asks for no frame when nothing moves", () => {
    const m = new PartMotion()
    m.attach(movingModel())
    let frames = 0
    m.wake = () => (frames += 1)
    m.step(1)
    m.open(null, false)
    expect(frames).toBe(0)
  })

  it("puts a model that comes later in the open view", () => {
    const m = new PartMotion()
    m.open(LID, true)
    const off = m.attach(movingModel())
    expect(m.isReachable("Lid")).toBe(true)
    off()
    expect(m.isReachable("Lid")).toBe(false)
  })
})

describe("onParts", () => {
  it("leaves out a port in a closed part, and one where nothing moves", () => {
    const frame = new THREE.Matrix4()
    expect(onParts([port(), port("Lid")], frame, null, same)).toHaveLength(1)
    const m = new PartMotion()
    m.attach(movingModel())
    expect(onParts([port("Mid Bay")], frame, m, same)).toEqual([])
  })

  it("moves the port with its part, in the viewer's frame", () => {
    const m = new PartMotion()
    m.attach(movingModel())
    m.open(LID, true)
    // The room stands a model with its front on −Z.
    const frame = new THREE.Matrix4().makeRotationY(Math.PI)
    const [p] = onParts([port("Lid")], frame, m, same)
    expect(p.at[2]).toBeCloseTo(-0.28 + 0.25)
    expect(p.normal[2]).toBeCloseTo(1)
  })
})
