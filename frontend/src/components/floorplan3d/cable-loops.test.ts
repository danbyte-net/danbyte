import { describe, expect, it } from "vitest"
import * as THREE from "three"

import { CordEndStore } from "@/lib/cord-run"
import type { CordEnd } from "@/lib/cord-run"

import { rackLoops } from "./cable-ways-3d"
import { cordKind, loopShape, placeLoops } from "./cable-loops"
import type { LoopInput } from "./cable-loops"
import { buildLoopMesh, loopBoxes, loopGroups, pickLoop } from "./loop-mesh"
import type { LoopTube } from "./loop-mesh"
import type { SceneCord, SceneWay, Vec3 } from "./way-geometry"
import type { SceneDevice, SceneRack } from "./world"

const OUT: Vec3 = [0, 0, -1]

function cord(n: number, over: Partial<LoopInput> = {}): LoopInput {
  const x = -n * 0.0145
  return {
    id: `cable-${n}`,
    numid: n,
    kind: "copper",
    radius: 0.00305,
    a: { p: [x, 1, -0.4], dir: OUT },
    b: { p: [x * 0.8, 0.95, -0.4], dir: OUT },
    ...over,
  }
}

const least = (a: readonly Vec3[], b: readonly Vec3[]) =>
  Math.min(
    ...a.flatMap((p) =>
      b.map((q) => Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]))
    )
  )

describe("a hanging loop", () => {
  it("runs from port to port in front of the face, out and down", () => {
    const pts = placeLoops([cord(3)], 16).get("cable-3")!
    expect(pts[0]).toEqual([-3 * 0.0145, 1, -0.4])
    expect(pts[16][1]).toBeCloseTo(0.95, 9)
    for (const p of pts) expect(p[2]).toBeLessThanOrEqual(-0.4 + 1e-9)
    const out = -0.4 - Math.min(...pts.map((p) => p[2]))
    expect(out).toBeGreaterThan(0.025)
    expect(out).toBeLessThan(0.04)
    // Its middle hangs below halfway.
    expect(pts[8][1]).toBeLessThan(0.975)
  })

  it("keeps behind a closed door and hangs lower instead", () => {
    const free = placeLoops([cord(1)], 16).get("cable-1")!
    const shut = placeLoops([cord(1, { roomM: 0.015 })], 16).get("cable-1")!
    expect(-0.4 - Math.min(...shut.map((p) => p[2]))).toBeLessThanOrEqual(
      0.015 + 1e-9
    )
    expect(shut[8][1]).toBeLessThan(free[8][1])
  })

  it("stands further out for a wider bend and for ports close together", () => {
    const c = cord(1)
    const h = loopShape(c).handle
    expect(loopShape({ ...c, minBendMm: 40 }).handle).toBeGreaterThan(h)
    const near = { ...c, b: { p: [-0.0145, 0.985, -0.4] as Vec3, dir: OUT } }
    expect(loopShape(near).handle).toBeGreaterThan(h)
  })

  it("knows a cord's kind by its cable type", () => {
    expect(cordKind("cat6a")).toBe("copper")
    expect(cordKind("smf-os2")).toBe("fibre")
    expect(cordKind("dac-passive")).toBe("twinax")
    expect(cordKind("")).toBe("copper")
  })
})

describe("many loops", () => {
  const row = Array.from({ length: 24 }, (_, i) => cord(i))

  it("do not run through each other", () => {
    const got = [...placeLoops(row, 48).values()]
    for (let i = 0; i < got.length; i++)
      for (let j = i + 1; j < got.length; j++)
        expect(least(got[i], got[j])).toBeGreaterThan(0.0058)
  })

  it("stay where they are when a cable is added", () => {
    const before = placeLoops(row, 16)
    const more = cord(5, { id: "new", numid: 99 })
    // Its cables come in any order.
    const after = placeLoops([more, ...[...row].reverse()], 16)
    for (const [id, pts] of before) expect(after.get(id)).toEqual(pts)
    expect(after.get("new")).not.toEqual(before.get("cable-5"))
  })
})

// ── which cables hang ──────────────────────────────────────────────────

const dev = (id: string, position: number, over = {}): SceneDevice =>
  ({
    id,
    name: id,
    position,
    face: "front",
    rack_side: "",
    u_height: 1,
    rack_width: "full",
    is_full_depth: false,
    image_ports: null,
    model: { url: "x" },
    ...over,
  }) as unknown as SceneDevice

const sceneCord = (id: string, a: string, b: string, over = {}): SceneCord => ({
  cable_id: id,
  numid: 1,
  label: id,
  color: "#2563eb",
  type: "cat6",
  outer_diameter_mm: null,
  ends: [
    { end: "A", device: a, port: "1", kind: "interface" },
    { end: "B", device: b, port: "1", kind: "front_port" },
  ],
  ...over,
})

function rackOf(cords: SceneCord[], ways: Partial<SceneWay>[] = []): SceneRack {
  return {
    id: "r",
    name: "r",
    u_height: 42,
    starting_unit: 1,
    desc_units: false,
    width: 19,
    outer_width_mm: 600,
    outer_depth_mm: 1000,
    devices: [dev("u10", 10), dev("u12", 12), dev("u20", 20), dev("back", 11)],
    cords,
    ways: ways as SceneWay[],
  }
}

function ends(): CordEndStore {
  const store = new CordEndStore()
  const at = (y: number, z: number): CordEnd => ({
    at: [0, y, z * 0.45],
    x: [1, 0, 0],
    y: [0, 1, 0],
    z: [0, 0, z],
    scale: 1,
    cable: null,
  })
  const put = (id: string, u: number, z = -1) =>
    store.setDevice(id, new Map([["1", at(0.1 + u * 0.04445, z)]]))
  put("u10", 10)
  put("u12", 12)
  put("u20", 20)
  put("back", 11, 1)
  return store
}

const same = (p: Vec3) => p

describe("which cables hang in loops", () => {
  const ids = (r: SceneRack) => rackLoops(r, ends(), same).map((l) => l.cableId)

  it("only between near ports on the front", () => {
    expect(
      ids(
        rackOf([
          sceneCord("near", "u10", "u12"),
          sceneCord("far", "u10", "u20"),
          sceneCord("through", "u10", "back"),
          sceneCord("power", "u10", "u12", { type: "power" }),
        ])
      )
    ).toEqual(["near"])
  })

  it("never one with a recorded route, but one only proposed", () => {
    const cords = [sceneCord("a", "u10", "u12"), sceneCord("b", "u10", "u12")]
    expect(
      ids(
        rackOf(cords, [
          { cable_id: "a", state: "recorded" },
          { cable_id: "b", state: "proposed" },
        ])
      )
    ).toEqual(["b"])
  })
})

// ── the mesh ───────────────────────────────────────────────────────────

const tube = (n: number, over: Partial<LoopTube> = {}): LoopTube => {
  const c = cord(n)
  return {
    cableId: c.id,
    cord: sceneCord(c.id, "u10", "u12"),
    points: placeLoops([c], 12).get(c.id)!,
    color: "#2563eb",
    radius: 0.00305,
    jacket: { radius: 0.00305, pitch: 0, count: 1 },
    startUp: null,
    endUp: null,
    apart: [0, 0],
    ...over,
  }
}

describe("the loops' mesh", () => {
  it("is 120 triangles a cord at five sides, facing out", () => {
    const m = buildLoopMesh([tube(0), tube(4)], 5)!
    expect(m.ranges).toEqual([
      { cableId: "cable-0", start: 0, count: 360 },
      { cableId: "cable-4", start: 360, count: 360 },
    ])
    const pos = m.geometry.getAttribute("position")
    const nrm = m.geometry.getAttribute("normal")
    const idx = m.geometry.getIndex()!
    const v = (i: number) => new THREE.Vector3().fromBufferAttribute(pos, i)
    const [a, b, c] = [idx.getX(0), idx.getX(1), idx.getX(2)]
    const face = v(b)
      .sub(v(a))
      .cross(v(c).sub(v(a)))
    expect(
      face.dot(new THREE.Vector3().fromBufferAttribute(nrm, a))
    ).toBeGreaterThan(0)
  })

  it("draws a fibre cord's jackets apart at a bare port and joined after", () => {
    const m = buildLoopMesh(
      [
        tube(0, {
          jacket: { radius: 0.0009, pitch: 0.00184, count: 2 },
          apart: [0.00625, 0],
        }),
      ],
      6
    )!
    const pos = m.geometry.getAttribute("position")
    const ring = (i: number) => {
      const c = new THREE.Vector3()
      for (let k = 0; k < 6; k++)
        c.add(new THREE.Vector3().fromBufferAttribute(pos, i * 6 + k))
      return c.multiplyScalar(1 / 6)
    }
    // Two jackets of 13 rings each.
    expect(ring(0).distanceTo(ring(13))).toBeCloseTo(0.00625, 5)
    expect(ring(6).distanceTo(ring(19))).toBeCloseTo(0.00184, 5)
    expect(ring(12).distanceTo(ring(25))).toBeCloseTo(0.00184, 5)
  })

  it("fades a run of cords in as few draws as it can", () => {
    const ranges = ["a", "b", "c", "d"].map((cableId, i) => ({
      cableId,
      start: i * 6,
      count: 6,
    }))
    const on = new Set(["b", "c"])
    expect(loopGroups(ranges, (id) => on.has(id))).toEqual([
      { start: 0, count: 6, material: 0 },
      { start: 6, count: 12, material: 1 },
      { start: 18, count: 6, material: 0 },
    ])
  })

  it("finds the nearest cord under the pointer", () => {
    const tubes = [tube(0), tube(4)]
    const boxes = loopBoxes(tubes)
    const mid = tubes[1].points[6]
    const ray = new THREE.Ray(
      new THREE.Vector3(mid[0], mid[1], -2),
      new THREE.Vector3(0, 0, 1)
    )
    expect(pickLoop(tubes, boxes, ray)?.index).toBe(1)
    ray.origin.x = 0.2
    expect(pickLoop(tubes, boxes, ray)).toBeNull()
  })
})
