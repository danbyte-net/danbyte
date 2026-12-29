import { describe, expect, it } from "vitest"
import * as THREE from "three"

import { CordEndStore } from "@/lib/cord-run"
import type { CordEnd } from "@/lib/cord-run"

import { rackCords } from "./cable-ways-3d"
import { LoopStore, cordKind, placeLoops } from "./cable-loops"
import type { DrawnLoop, LoopInput } from "./cable-loops"
import {
  buildLoopMesh,
  LOOP_SEGMENTS,
  loopGroups,
  loopLevel,
} from "./loop-mesh"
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

/** Its sharpest corner (degrees) and its tightest bend (mm). */
function bends(pts: readonly Vec3[]) {
  let corner = 0
  let radius = Infinity
  for (let i = 1; i < pts.length - 1; i++) {
    const v = (j: number) =>
      new THREE.Vector3(...pts[j + 1]).sub(new THREE.Vector3(...pts[j]))
    const [u, w] = [v(i - 1), v(i)]
    const angle = u.angleTo(w)
    corner = Math.max(corner, (angle * 180) / Math.PI)
    radius = Math.min(
      radius,
      (1000 * (u.length() + w.length())) / 2 / Math.max(angle, 1e-9)
    )
  }
  return { corner, radius }
}

/** The kinds of cabling a rack front has: apart sideways and down (mm). */
const CABLING: [string, number, number][] = [
  ["the two rows of a switch", 0, 15],
  ["side by side", 14, 0],
  ["neighbouring units", 0, 44],
  ["neighbouring units, two ports over", 30, 44],
  ["neighbouring units, far apart", 380, 44],
  ["three units apart", 100, 133],
  ["the same row, far apart", 350, 0],
]

describe("a hanging loop", () => {
  for (const kind of ["copper", "fibre", "twinax"] as const)
    for (const roomM of [null, 0.03, 0])
      for (const [name, dx, dy] of CABLING)
        for (const minBendMm of [null, 40])
          it(`is round: ${kind}, ${name}, room ${roomM}, bend ${minBendMm}`, () => {
            const c = cord(1, {
              kind,
              roomM,
              minBendMm,
              a: { p: [0, 1, -0.4], dir: OUT },
              // The other plug may stand further out.
              b: { p: [dx / 1000, 1 - dy / 1000, -0.42], dir: OUT },
            })
            const limit =
              minBendMm ?? { copper: 25, fibre: 30, twinax: 35 }[kind]
            const near = bends(placeLoops([c], LOOP_SEGMENTS).get(c.id)!)
            expect(near.corner).toBeLessThan(16)
            const fine = bends(placeLoops([c], 400).get(c.id)!)
            expect(fine.radius).toBeGreaterThan(limit * 0.97)
          })

  it("runs from port to port in front of the face, out and down", () => {
    const pts = placeLoops([cord(3)], 16).get("cable-3")!
    expect(pts[0]).toEqual([-3 * 0.0145, 1, -0.4])
    expect(pts[16][1]).toBeCloseTo(0.95, 9)
    for (const p of pts) expect(p[2]).toBeLessThanOrEqual(-0.4 + 1e-9)
    const out = -0.4 - Math.min(...pts.map((p) => p[2]))
    expect(out).toBeGreaterThan(0.025)
    expect(out).toBeLessThan(0.05)
    // Its middle hangs below halfway.
    expect(pts[8][1]).toBeLessThan(0.975)
  })

  it("never runs off to the side of its ports by more than its bend", () => {
    for (const [, dx, dy] of CABLING) {
      const c = cord(1, {
        a: { p: [0, 1, -0.4], dir: OUT },
        b: { p: [dx / 1000, 1 - dy / 1000, -0.4], dir: OUT },
      })
      for (const p of placeLoops([c], 48).get(c.id)!) {
        expect(p[0]).toBeGreaterThan(-0.032)
        expect(p[0]).toBeLessThan(dx / 1000 + 0.032)
      }
    }
  })

  it("hangs between ports far apart in one row", () => {
    const c = cord(1, {
      a: { p: [0, 1, -0.4], dir: OUT },
      b: { p: [0.35, 1, -0.4], dir: OUT },
    })
    const low = Math.min(
      ...placeLoops([c], 48)
        .get(c.id)!
        .map((p) => p[1])
    )
    expect(1 - low).toBeGreaterThan(0.06)
    expect(1 - low).toBeLessThan(0.1)
  })

  it("stands out less behind a closed door, as far as it may bend", () => {
    const c = cord(1, { b: { p: [-0.01, 0.9, -0.4], dir: OUT } })
    const out = (roomM: number | null) =>
      -0.4 -
      Math.min(
        ...placeLoops([{ ...c, roomM }], 32)
          .get(c.id)!
          .map((p) => p[2])
      )
    expect(out(0.03)).toBeLessThanOrEqual(0.03 + 1e-9)
    expect(out(0.03)).toBeLessThan(out(null))
    expect(out(0)).toBeGreaterThan(0.025)
  })

  it("leaves an angled port the way it points", () => {
    const dir: Vec3 = [Math.sin(0.4), 0, -Math.cos(0.4)]
    const c = cord(1, { a: { p: [0, 1, -0.4], dir } })
    const pts = placeLoops([c], 200).get(c.id)!
    const to = new THREE.Vector3(...pts[1]).sub(new THREE.Vector3(...pts[0]))
    expect(to.angleTo(new THREE.Vector3(...dir))).toBeLessThan(0.1)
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

  it("lie beside each other in the order of their ports", () => {
    const got = placeLoops(row, 48)
    const out = row.map((c) => Math.min(...got.get(c.id)!.map((p) => p[2])))
    // The furthest out has passed two others, not the whole row.
    expect(Math.max(...out) - Math.min(...out)).toBeLessThan(3 * 0.0064)
    const middle = row.map((c) => got.get(c.id)![24][0])
    expect(middle).toEqual([...middle].sort((p, q) => q - p))
  })

  it("move only near a cable that is added", () => {
    const before = placeLoops(row, 16)
    const more = cord(20, { id: "new", numid: 99 })
    // Its cables come in any order.
    const after = placeLoops([more, ...[...row].reverse()], 16)
    const moved = [...before].filter(
      ([id, pts]) => String(after.get(id)) !== String(pts)
    )
    expect(moved.length).toBeLessThanOrEqual(3)
    expect(after.get("new")).not.toEqual(before.get("cable-20"))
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
  it("bend as their cable says, else as their connector", () => {
    const store = ends()
    const connector = { ...store.get("u10", "1")!, cable: null }
    store.setDevice(
      "u10",
      new Map([
        [
          "1",
          {
            ...connector,
            cable: {
              profile: "round" as const,
              jacket_mm: 6,
              pitch_mm: null,
              min_bend_mm: 32,
            },
          },
        ],
      ])
    )
    const bend = (over = {}) => {
      const cords = [sceneCord("a", "u10", "u12", over)]
      return rackCords(rackOf(cords), cords, store, same)[0].tube.bend
    }
    expect(bend()).toBe(0.032)
    expect(bend({ min_bend_mm: 18 })).toBe(0.018)
  })

  const ids = (r: SceneRack) =>
    rackCords(r, r.cords!, ends(), same).map((l) => l.input.id)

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
    bend: 0.025,
    startUp: null,
    endUp: null,
    apart: [0, 0],
    ...over,
  }
}

describe("the loops' mesh", () => {
  it("is 60 triangles a cord when small on the screen, facing out", () => {
    const m = buildLoopMesh([tube(0), tube(4)], "coarse")!
    expect(m.ranges).toEqual([
      { cableId: "cable-0", start: 0, count: 180 },
      { cableId: "cable-4", start: 180, count: 180 },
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
      "fine"
    )!
    const pos = m.geometry.getAttribute("position")
    const ring = (i: number) => {
      const c = new THREE.Vector3()
      for (let k = 0; k < 8; k++)
        c.add(new THREE.Vector3().fromBufferAttribute(pos, i * 8 + k))
      return c.multiplyScalar(1 / 8)
    }
    // Two jackets of 13 rings each.
    expect(ring(0).distanceTo(ring(13))).toBeCloseTo(0.00625, 5)
    expect(ring(6).distanceTo(ring(19))).toBeCloseTo(0.00184, 5)
    expect(ring(12).distanceTo(ring(25))).toBeCloseTo(0.00184, 5)
  })

  it("takes its level from the size on the screen, without flicker", () => {
    expect(loopLevel(2000, "fine")).toBe("near")
    expect(loopLevel(1300, "near")).toBe("near")
    expect(loopLevel(1300, "fine")).toBe("fine")
    expect(loopLevel(1000, "coarse")).toBe("fine")
    expect(loopLevel(380, "coarse")).toBe("coarse")
    expect(loopLevel(380, "fine")).toBe("fine")
    expect(loopLevel(100, "fine")).toBe("coarse")
  })

  it("fades a run of cords in as few draws as it can", () => {
    const ranges = ["a", "b", "c", "d"].map((cableId, i) => ({
      cableId,
      start: i * 6,
      count: 6,
    }))
    const on = new Set(["b", "c"])
    expect(loopGroups(ranges, (id) => (on.has(id) ? 1 : 0))).toEqual([
      { start: 0, count: 6, material: 0 },
      { start: 6, count: 12, material: 1 },
      { start: 18, count: 6, material: 0 },
    ])
  })
})

describe("the loops a view draws", () => {
  const drawn = (id: string) => new Map([[id, {} as DrawnLoop]])

  it("are kept per rack, and told apart by cable over all of them", () => {
    const store = new LoopStore()
    store.set("a", drawn("1"))
    store.set("b", drawn("2"))
    expect([...store.all.keys()]).toEqual(["1", "2"])
    expect([...store.of("a")!.keys()]).toEqual(["1"])
    store.set("a", new Map())
    expect([...store.all.keys()]).toEqual(["2"])
    const was = store.getVersion()
    store.set("a", new Map())
    expect(store.getVersion()).toBe(was)
  })
})
