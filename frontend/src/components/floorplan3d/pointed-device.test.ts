// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import * as THREE from "three"

import { watchPointer } from "./pointed-device"

/** Two racks behind each other, fronts to -z, one device each. */
function room(eye: [number, number, number], at: [number, number, number]) {
  const el = document.createElement("div")
  el.getBoundingClientRect = () =>
    ({ left: 0, top: 0, width: 100, height: 100 }) as DOMRect
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 50)
  camera.position.set(...eye)
  camera.lookAt(...at)
  camera.updateMatrixWorld()
  const seen: Record<string, string | null> = { near: null, far: null }
  const stops = (["far", "near"] as const).map((name) => {
    const group = new THREE.Group()
    group.position.z = name === "far" ? 3 : 0
    group.updateMatrixWorld()
    const box = new THREE.Box3(
      new THREE.Vector3(-0.25, 0, 0),
      new THREE.Vector3(0.25, 0.2, 0.8)
    )
    return watchPointer(el, {
      ref: { current: group },
      devices: [{ id: `${name}-device`, box }],
      get: () => ({ camera }),
      set: (id) => (seen[name] = id),
    })
  })
  const move = (buttons = 0) => {
    el.dispatchEvent(
      new MouseEvent("pointermove", { clientX: 50, clientY: 50, buttons })
    )
    vi.advanceTimersByTime(400)
  }
  return { el, seen, move, stops }
}

describe("the device under the pointer", () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it("is one of the nearest rack only", () => {
    const r = room([0, 0.1, -2], [0, 0.1, 0])
    r.move()
    expect(r.seen).toEqual({ near: "near-device", far: null })
    r.el.dispatchEvent(new MouseEvent("pointerleave"))
    vi.advanceTimersByTime(400)
    expect(r.seen).toEqual({ near: null, far: null })
  })

  it("is none from its side, its lid or behind, nor while the camera turns", () => {
    for (const eye of [
      [2, 0.1, 0.3],
      [0, 2, 0.3],
      [0, 0.1, 9],
    ] as [number, number, number][]) {
      const r = room(eye, [0, 0.1, 0.4])
      r.move()
      expect(r.seen).toEqual({ near: null, far: null })
    }
    const r = room([0, 0.1, -2], [0, 0.1, 0])
    r.move(1)
    expect(r.seen.near).toBeNull()
  })

  it("is not watched once the racks are gone", () => {
    const r = room([0, 0.1, -2], [0, 0.1, 0])
    r.stops.forEach((stop) => stop())
    r.move()
    expect(r.seen.near).toBeNull()
  })
})
