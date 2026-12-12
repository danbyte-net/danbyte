// @vitest-environment jsdom
import { describe, expect, it } from "vitest"
import * as THREE from "three"

import type { TraceGraph } from "@/lib/api"

import {
  FLOOR_PX,
  markerGeometry,
  setScreenScale,
  sweepBand,
  traceLinkOf,
  tracePasses,
  traceUniforms,
  XRAY_OPACITY,
} from "./trace-highlight"
import { TraceStore } from "./trace-store"

describe("the trace's two passes", () => {
  const u = traceUniforms()
  const { visible, xray, marker } = tracePasses(u)

  it("draws the visible stretch solid and depth-tested", () => {
    expect(visible.depthTest).toBe(true)
    expect(visible.depthWrite).toBe(true)
    expect(visible.transparent).toBe(false)
    expect(visible.uniforms.uOpacity.value).toBe(1)
  })

  it("draws only the hidden stretch see-through, after the scene", () => {
    expect(xray.transparent).toBe(true)
    expect(xray.depthWrite).toBe(false)
    // Behind what is already drawn - never over its own solid pass.
    expect(xray.depthTest).toBe(true)
    expect(xray.depthFunc).toBe(THREE.GreaterDepth)
    expect(xray.uniforms.uOpacity.value).toBe(XRAY_OPACITY)
    expect(XRAY_OPACITY).toBeCloseTo(0.35)
  })

  it("shares the colour, sweep and screen floor between the passes", () => {
    for (const k of ["uColor", "uSweep", "uBand", "uFloorPx", "uPxScale"])
      expect(visible.uniforms[k]).toBe(xray.uniforms[k])
    expect(marker.uniforms.uColor).toBe(visible.uniforms.uColor)
    expect(u.uFloorPx.value).toBe(FLOOR_PX)
    // The rings stay on top of everything.
    expect(marker.depthTest).toBe(false)
  })

  it("sizes a pixel from the camera, without a render", () => {
    const cam = new THREE.PerspectiveCamera(60, 1, 0.1, 100)
    setScreenScale(u, cam, 800)
    expect(u.uPxScale.value).toBeCloseTo((2 * Math.tan(Math.PI / 6)) / 800)
    expect(u.uOrthoPx.value).toBe(0)
    const ortho = new THREE.OrthographicCamera(-2, 2, 2, -2, 0.1, 100)
    ortho.zoom = 2
    setScreenScale(u, ortho, 400)
    expect(u.uOrthoPx.value).toBeCloseTo(4 / 2 / 400)
  })
})

describe("the rings", () => {
  it("is one instanced draw of the placed stops", () => {
    const g = markerGeometry([
      {
        kind: "end",
        name: "A",
        device: "a",
        port: "1",
        at: [0, 0, 0],
        face: null,
      },
      { kind: "hop", name: "1", device: "p", port: "F1", at: null, face: null },
      {
        kind: "hop",
        name: "2",
        device: "q",
        port: "F2",
        at: [1, 0, 0],
        face: null,
      },
      {
        kind: "end",
        name: "B",
        device: "b",
        port: "2",
        at: [2, 0, 0],
        face: null,
      },
    ])!
    expect(g.instanceCount).toBe(3)
    expect(Array.from(g.getAttribute("iKind").array)).toEqual([0, 1, 0])
    expect(markerGeometry([])).toBeNull()
  })
})

describe("the sweep band", () => {
  it("is about 15 cm of cable within bounds", () => {
    expect(sweepBand(1.5)).toBeCloseTo(0.1)
    expect(sweepBand(0.2)).toBe(0.2)
    expect(sweepBand(100)).toBe(0.06)
  })
})

describe("the end-to-end trace", () => {
  it("reads the devices and cables in walk order", () => {
    const node = (id: string, device: string, port: string) => ({
      id,
      data: { device_name: device, device_id: device, name: port },
    })
    const g = {
      origin: { type: "cable", id: "c1" },
      complete: true,
      nodes: [
        node("i:1", "sw1", "1"),
        node("fp:1", "pp1", "F1"),
        node("rp:1", "pp1", "R1"),
        node("i:2", "srv", "eth0"),
      ],
      edges: [
        {
          id: "e1",
          source: "i:1",
          target: "fp:1",
          type: "cable",
          data: { cable_id: "c1" },
        },
        { id: "e2", source: "fp:1", target: "rp:1", type: "through", data: {} },
        {
          id: "e3",
          source: "rp:1",
          target: "i:2",
          type: "cable",
          data: { cable_id: "c2" },
        },
      ],
    } as unknown as TraceGraph
    const link = traceLinkOf(g, "c1")
    expect(link?.cables).toEqual(["c1", "c2"])
    expect(link?.chips.map((c) => c.device)).toEqual(["sw1", "pp1", "srv"])
  })
})

describe("the trace store", () => {
  it("re-publishes parts only when they change", () => {
    const s = new TraceStore()
    let n = 0
    s.subscribe(() => n++)
    const p = {
      key: "run:c1",
      cableId: "c1",
      points: [
        [0, 0, 0],
        [1, 0, 0],
      ] as [number, number, number][],
      radius: 0.003,
      rank: 1,
    }
    s.put(p)
    const first = s.parts
    s.put({ ...p, points: p.points.map((x) => [...x] as typeof x) })
    expect(s.parts).toBe(first)
    s.setCables(["c1"])
    s.setCables(["c1"])
    expect(n).toBe(2)
    s.drop("run:c1")
    expect(s.parts).toEqual([])
  })
})
