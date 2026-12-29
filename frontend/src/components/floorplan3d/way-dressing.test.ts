import { describe, expect, it } from "vitest"

import { add, CordEndStore, mul, roundCorners, sub, unit } from "@/lib/cord-run"
import type { CordEnd } from "@/lib/cord-run"

import { tailTapers, wayColor, wayEndRaw, wayProfile } from "./cable-ways-3d"

import {
  dressAnchor,
  fanPlaces,
  FAN_DEPTH,
  LEAD_CLEARANCE_M,
  leadOut,
  portRowsM,
  rackLanes,
  wayRun,
} from "./way-geometry"
import type { PortAnchor, ScenePathway, SceneWay, Vec3 } from "./way-geometry"
import type { SceneDevice, SceneRack } from "./world"

// An SR-GEN-like rack: 1 m deep, the left front finger manager, three 1U
// 24-port panels at U3 (the mixed target, C1-C12 then F1-F12), U5 (LC)
// and U7 (Cat6), cords from ports 1-8 of U5 and U7 to F1-F8 and C1-C8.
const DEPTH = 1
const HEIGHT = 2.0
const BASE = 0.1
const U = 0.04445
const TOP_UNIT = BASE + 42 * U
const FACE_Z = -DEPTH / 2 + 0.03
const PLUG_M = 0.06
const PORT_W = 0.0175
const PORT_H = 0.014

const LEFT: ScenePathway = {
  key: "path:vertical:left:front",
  id: null,
  source: "kit",
  kind: "vertical",
  subkind: "finger",
  side: "left",
  face: "front",
  surface: "",
  u_from: 1,
  u_to: 42,
  inner_w_mm: 150,
  inner_d_mm: 255,
  fill_limit_pct: 40,
  label: "Left front",
  addon: false,
  geo: {
    x0: -456,
    x1: -302,
    y0: 40,
    y1: 300,
    z0: 130,
    z1: 1996.9,
    cx: -379,
    cy: 170,
    wall: 2,
    open: "front",
    pitch_mm: 44.45,
  },
}
const PATHWAYS = new Map([[LEFT.key, LEFT]])

interface Panel {
  id: string
  unit: number
  box: { y: number; h: number; boxH: number }
}
const panel = (id: string, u: number): Panel => ({
  id,
  unit: u,
  box: { y: BASE + (u - 1) * U, h: U, boxH: U * 0.94 },
})
const V16A = panel("v16a", 7)
const V16B = panel("v16b", 5)
const V16C = panel("v16c", 3)
const PANELS = [V16A, V16B, V16C]

/** Port i (0-based) of a panel: a row of 24 across its middle; the rack
 * frame's +x is the rack's left, so port 1 is at +x. */
const portX = (i: number) => 0.2 - i * PORT_W
const portY = (p: Panel) => p.box.y + p.box.h / 2
const MARKS = Array.from({ length: 24 }, () => ({
  y: 0.5,
  h: PORT_H / (U * 0.94),
}))

function rawPort(p: Panel, i: number): { p: Vec3; stub: Vec3 } {
  return {
    p: [portX(i), portY(p), FACE_Z - 0.004],
    stub: [portX(i), portY(p), FACE_Z - 0.06],
  }
}

/** Each seated plug's box (rack frame): the opening out to its reach. */
interface Box {
  panel: string
  port: number
  min: Vec3
  max: Vec3
}
const PLUG_BOXES: Box[] = PANELS.flatMap((p) =>
  Array.from({ length: 24 }, (_, i) => ({
    panel: p.id,
    port: i,
    min: [
      portX(i) - PORT_W / 2 + 0.001,
      portY(p) - PORT_H / 2,
      FACE_Z - PLUG_M,
    ] as Vec3,
    max: [portX(i) + PORT_W / 2 - 0.001, portY(p) + PORT_H / 2, FACE_Z] as Vec3,
  }))
)
/** The panels' bodies, behind their faces. */
const BODIES: Box[] = PANELS.map((p) => ({
  panel: p.id,
  port: -1,
  min: [-0.22, p.box.y, FACE_Z],
  max: [0.22, p.box.y + p.box.h, FACE_Z + 0.3],
}))

function cable(id: string, from: Panel, i: number, to: Panel, j: number) {
  const w: SceneWay = {
    id: `w-${id}`,
    cable_id: id,
    label: "",
    color: "",
    type: from === V16B ? "smf-os2" : "cat6",
    outer_diameter_mm: null,
    end: "AB",
    state: "recorded",
    source: "auto",
    exit: "port",
    hops: [
      {
        key: LEFT.key,
        kind: "vertical",
        enter_u: from.unit,
        leave_u: to.unit,
      },
    ],
    length_mm: 1000,
    ends: [
      { end: "A", device: from.id, port: String(i + 1), kind: "front_port" },
      { end: "B", device: to.id, port: `F${j + 1}`, kind: "front_port" },
    ],
  }
  return { w, from, i, to, j }
}

const CABLES = [
  ...Array.from({ length: 8 }, (_, k) =>
    cable(`lc-${k}`, V16B, k, V16C, 12 + k)
  ),
  ...Array.from({ length: 8 }, (_, k) => cable(`cu-${k}`, V16A, k, V16C, k)),
]

const MANAGER_X = 0.379

function dressedRuns(dressed = true) {
  const lanes = rackLanes(
    PATHWAYS,
    CABLES.map((c) => c.w)
  )
  const fan = fanPlaces(
    CABLES.flatMap((c) => [
      {
        key: `${c.w.id}|s`,
        group: c.from.id,
        dist: Math.abs(portX(c.i) - MANAGER_X),
      },
      {
        key: `${c.w.id}|f`,
        group: c.to.id,
        dist: Math.abs(portX(c.j) - MANAGER_X),
      },
    ])
  )
  const anchor = (c: (typeof CABLES)[number], tag: "s" | "f"): PortAnchor => {
    const [p, i] = tag === "s" ? [c.from, c.i] : [c.to, c.j]
    const raw = rawPort(p, i)
    if (!dressed) return raw
    return dressAnchor(raw, {
      plugM: PLUG_M,
      rows: portRowsM(p.box, MARKS),
      fan: fan.get(`${c.w.id}|${tag}`) ?? 0,
      diaMm: c.w.type === "smf-os2" ? 3 : 6.1,
    })
  }
  return CABLES.map((c) => {
    const start = anchor(c, "s")
    const far = anchor(c, "f")
    const run = wayRun({
      depthM: DEPTH,
      heightM: HEIGHT,
      baseM: BASE,
      topUnitM: TOP_UNIT,
      pathways: PATHWAYS,
      way: c.w,
      lanes,
      start,
      far,
    })
    return { c, start, far, run }
  })
}

/** Points along a polyline every `step` m. */
function sample(points: readonly Vec3[], step = 0.002): Vec3[] {
  const out: Vec3[] = []
  for (let k = 0; k < points.length - 1; k++) {
    const a = points[k]
    const b = points[k + 1]
    const l = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2])
    const n = Math.max(1, Math.ceil(l / step))
    for (let s = 0; s < n; s++) {
      const t = s / n
      out.push([
        a[0] + (b[0] - a[0]) * t,
        a[1] + (b[1] - a[1]) * t,
        a[2] + (b[2] - a[2]) * t,
      ])
    }
  }
  out.push(points[points.length - 1])
  return out
}

const inside = (q: Vec3, b: Box, r: number) =>
  q.every((v, k) => v > b.min[k] - r && v < b.max[k] + r)

/** The boxes a run's samples fall in, but its own two plugs. */
function hits(entry: ReturnType<typeof dressedRuns>[number]): Box[] {
  const { c, run } = entry
  const r = (c.w.type === "smf-os2" ? 3 : 6.1) / 2000
  const own = (b: Box) =>
    (b.panel === c.from.id && b.port === c.i) ||
    (b.panel === c.to.id && b.port === c.j)
  const got = new Set<Box>()
  for (const q of sample(roundCorners(run.points, 0.022))) {
    for (const b of PLUG_BOXES) if (!own(b) && inside(q, b, r)) got.add(b)
    for (const b of BODIES) if (inside(q, b, 0)) got.add(b)
  }
  return [...got]
}

describe("dressed cable ways (SR-GEN-like)", () => {
  const runs = dressedRuns()

  it("leads out along the port's normal past its plug", () => {
    for (const { start, run } of runs) {
      const [p, o] = run.points
      expect(p).toEqual(start.p)
      // Straight out of the face (−Z on the front), nothing sideways.
      expect(o[0]).toBeCloseTo(p[0], 9)
      expect(o[1]).toBeCloseTo(p[1], 9)
      expect(p[2] - o[2]).toBeGreaterThan(PLUG_M + LEAD_CLEARANCE_M - 1e-9)
    }
  })

  it("dresses on a lane under the panel's port row, in front of it", () => {
    for (const { c, run } of runs) {
      const lane = run.points[2]
      const rowBottom = portY(c.from) - PORT_H / 2
      expect(lane[1]).toBeLessThan(rowBottom)
      expect(lane[1]).toBeGreaterThan(c.from.box.y - 0.02)
      expect(lane[2]).toBeLessThan(FACE_Z - PLUG_M)
      // Then along the lane to the manager.
      expect(run.points[3][1]).toBeCloseTo(lane[1], 9)
      expect(run.points[3][0]).toBeGreaterThan(0.3)
    }
  })

  it("mirrors the lead at the far port, over its row (it comes from above)", () => {
    for (const { c, far, run } of runs) {
      const pts = run.points
      expect(pts[pts.length - 1]).toEqual(far.p)
      const o = pts[pts.length - 2]
      const lane = pts[pts.length - 3]
      expect(o[1]).toBeCloseTo(far.p[1], 9)
      expect(lane[1]).toBeGreaterThan(portY(c.to) + PORT_H / 2)
      expect(far.p[2] - o[2]).toBeGreaterThan(PLUG_M + LEAD_CLEARANCE_M - 1e-9)
    }
  })

  it("fans the cords of one panel out in depth, then in height", () => {
    const lc = runs.filter((r) => r.c.from === V16B)
    const lanes = lc.map((r) => r.run.points[2])
    for (let a = 0; a < lanes.length; a++)
      for (let b = a + 1; b < lanes.length; b++)
        expect(
          Math.hypot(lanes[a][1] - lanes[b][1], lanes[a][2] - lanes[b][2])
        ).toBeGreaterThanOrEqual(0.003)
    // Port 1 is nearest the left manager: innermost; port 5 a row down.
    expect(lc[0].start.dress!.fan).toBe(0)
    expect(lc[FAN_DEPTH].run.points[2][1]).toBeLessThan(lc[0].run.points[2][1])
    expect(lc[1].run.points[2][2]).toBeLessThan(lc[0].run.points[2][2])
    // Deterministic.
    expect(dressedRuns().map((r) => r.run.points)).toEqual(
      runs.map((r) => r.run.points)
    )
  })

  it("stays clear of every other plug and the panels' bodies", () => {
    for (const r of runs) expect(hits(r)).toEqual([])
  })

  it("an undressed run (the old drawing) cuts through the neighbours' plugs", () => {
    const old = dressedRuns(false)
    expect(old.some((r) => hits(r).length > 0)).toBe(true)
  })
})

describe("dressAnchor and leadOut", () => {
  it("rises over the top row when the run heads up past it", () => {
    const a = dressAnchor(rawPort(V16B, 0), {
      plugM: PLUG_M,
      rows: portRowsM(V16B.box, MARKS),
      fan: 0,
      diaMm: 3,
    })
    const up = leadOut(a, "above")
    const down = leadOut(a, "below")
    expect(up[2][1]).toBeGreaterThan(portY(V16B) + PORT_H / 2)
    expect(down[2][1]).toBeLessThan(portY(V16B) - PORT_H / 2)
  })

  it("keeps an undressed anchor's port and stub", () => {
    const raw = rawPort(V16A, 3)
    expect(leadOut(raw, "below")).toEqual([raw.p, raw.stub])
  })
})

// ── from the drawn plugs: every way end is its own plug's cord exit ──────

/** A cord seated in port i of a panel: its `cable` exit at the end of the
 * part's tail, hanging down and forward out of the face (−Z). */
function cordAt(p: Panel, i: number): CordEnd {
  const z = unit([0, -0.6, -0.8])
  return {
    at: [portX(i), portY(p) - 0.018, FACE_Z - 0.05],
    x: [1, 0, 0],
    y: unit([0, 0.8, -0.6]),
    z,
    scale: 1,
    cable: { profile: "zipcord", jacket_mm: 2, pitch_mm: 2.2, min_bend_mm: 30 },
    color: "#facc15",
  }
}

const sceneDev = (p: Panel): SceneDevice =>
  ({
    id: p.id,
    name: p.id,
    position: p.unit,
    face: "front",
    rack_side: "",
    u_height: 1,
    rack_width: "full",
    is_full_depth: false,
    role_color: "",
    role_name: "",
    device_type: "",
    status: null,
    primary_ip: null,
    serial_number: "",
    front_image: null,
    rear_image: null,
    has_faceplate: false,
    image_ports: null,
    model: { url: "m.glb" },
  }) as unknown as SceneDevice

const RACK = {
  id: "sr-gen",
  name: "SR-GEN",
  u_height: 42,
  starting_unit: 1,
  desc_units: false,
  width: 19,
  outer_width_mm: 800,
  outer_depth_mm: 1000,
  devices: PANELS.map(sceneDev),
} as unknown as SceneRack

const portName = (p: Panel, i: number) =>
  p === V16C ? (i < 12 ? `C${i + 1}` : `F${i - 11}`) : String(i + 1)

describe("ways from the drawn plugs (SR-GEN V16a-c)", () => {
  const store = new CordEndStore()
  for (const p of PANELS)
    store.setDevice(
      p.id,
      new Map(
        Array.from({ length: 24 }, (_, i) => [portName(p, i), cordAt(p, i)])
      )
    )
  const id = (q: Vec3): Vec3 => q
  const lanes = rackLanes(
    PATHWAYS,
    CABLES.map((c) => c.w)
  )
  const runs = CABLES.map((c) => {
    const end = (p: Panel, i: number) => {
      const dev = RACK.devices.find((d) => d.id === p.id)!
      const raw = wayEndRaw(
        RACK,
        dev,
        portName(p, i),
        store.get(p.id, portName(p, i)),
        id
      )!
      return {
        raw,
        anchor: dressAnchor(raw, {
          plugM: raw.plugM,
          rows: portRowsM(p.box, MARKS),
          fan: i % 8,
          diaMm: 3,
        }),
      }
    }
    const s = end(c.from, c.i)
    const f = end(c.to, c.j)
    const run = wayRun({
      depthM: DEPTH,
      heightM: HEIGHT,
      baseM: BASE,
      topUnitM: TOP_UNIT,
      pathways: PATHWAYS,
      way: c.w,
      lanes,
      start: s.anchor,
      far: f.anchor,
    })
    return { c, s, f, run }
  })

  it("starts and ends every one of the 16 at its own plug's cord exit", () => {
    expect(runs).toHaveLength(16)
    for (const { c, run } of runs) {
      const pts = run.points
      expect(pts[0]).toEqual(cordAt(c.from, c.i).at)
      expect(pts[pts.length - 1]).toEqual(cordAt(c.to, c.j).at)
      // Never a neighbour's exit: each end is nearer its own than any other.
      for (const [q, p, i] of [
        [pts[0], c.from, c.i],
        [pts[pts.length - 1], c.to, c.j],
      ] as const)
        for (let k = 0; k < 24; k++)
          if (k !== i)
            expect(Math.hypot(...sub(q, cordAt(p, k).at))).toBeGreaterThan(0.01)
    }
  })

  it("leaves each exit tangent to its tail, then clears the other plugs", () => {
    for (const r of runs) {
      const [a, b] = r.run.points
      const d = unit(sub(b, a))
      const z = cordAt(r.c.from, r.c.i).z
      expect(d[0] * z[0] + d[1] * z[1] + d[2] * z[2]).toBeCloseTo(1, 9)
      const pts = r.run.points
      const e = unit(sub(pts[pts.length - 2], pts[pts.length - 1]))
      const zf = cordAt(r.c.to, r.c.j).z
      expect(e[0] * zf[0] + e[1] * zf[1] + e[2] * zf[2]).toBeCloseTo(1, 9)
      expect(hits({ ...r, start: r.s.anchor, far: r.f.anchor })).toEqual([])
    }
  })

  it("turns no sharper than square, even from a tail that barely droops", () => {
    const droop = (p: Panel, i: number): PortAnchor =>
      dressAnchor(
        {
          p: cordAt(p, i).at,
          stub: add(cordAt(p, i).at, mul(unit([0, -0.15, -1]), 0.03)),
        },
        { plugM: 0, rows: portRowsM(p.box, MARKS), fan: 0, diaMm: 3 }
      )
    const c = CABLES[1]
    const run = wayRun({
      depthM: DEPTH,
      heightM: HEIGHT,
      baseM: BASE,
      topUnitM: TOP_UNIT,
      pathways: PATHWAYS,
      way: c.w,
      lanes,
      start: droop(c.from, c.i),
      far: droop(c.to, c.j),
    })
    for (const r of [...runs.map((x) => x.run), run]) {
      const pts = r.points
      for (let k = 1; k < pts.length - 1; k++) {
        const u = unit(sub(pts[k], pts[k - 1]))
        const v = unit(sub(pts[k + 1], pts[k]))
        expect(u[0] * v[0] + u[1] * v[1] + u[2] * v[2]).toBeGreaterThan(-1e-9)
      }
    }
  })

  it("takes the cord's jackets and colour", () => {
    const cord = cordAt(V16B, 1)
    const pr = wayProfile(cord, cordAt(V16C, 13), id)!
    expect(pr.count).toBe(2)
    expect(pr.radius).toBeCloseTo(0.001, 9)
    expect(pr.pitch).toBeCloseTo(0.0022, 9)
    expect(wayColor({ color: "", type: "smf-os2" }, cord)).toBe("#facc15")
    // The diameter of the cable, or its type, wins over the cord's.
    const own = wayProfile(cord, cordAt(V16C, 13), id, 3)!
    expect(own.radius).toBeCloseTo(0.0015, 9)
    expect(own.pitch).toBeCloseTo(0.003, 9)
  })

  it("does not land a modelled port no marker places mid-panel", () => {
    const dev = RACK.devices[2]
    expect(wayEndRaw(RACK, dev, "F2", null, id)).toBeNull()
    // From afar, as a bundle, the panel will do.
    expect(wayEndRaw(RACK, dev, "F2", null, id, true)).not.toBeNull()
  })

  it("ends the tails no way continues in a taper, and only those", () => {
    const used = new Set(
      runs.flatMap(({ c }) => [
        `${c.from.id}|${portName(c.from, c.i)}`,
        `${c.to.id}|${portName(c.to, c.j)}`,
      ])
    )
    const tapers = tailTapers(RACK, store, used, id)
    // 72 ports, 32 with a way; a zip cord has two jackets.
    expect(tapers).toHaveLength((72 - 32) * 2)
    for (const t of tapers) {
      expect(t.radii[0]).toBeCloseTo(0.001, 9)
      expect(t.radii[t.radii.length - 1]).toBeLessThan(t.radii[0] / 4)
      expect(t.color).toBe("#facc15")
    }
  })
})
