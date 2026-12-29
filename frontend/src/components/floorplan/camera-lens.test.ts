import { beforeEach, describe, expect, it } from "vitest"

import type { CameraDoc, FloorPlanTile, FloorPlanWall } from "@/lib/api"

import { cameraPose, jointAngle } from "./camera-pose"
import {
  LENS_REACH_M,
  cacheStats,
  cameraViews,
  clearViewCache,
  frameTile,
  polygonArea,
} from "./camera-view"
import { pointInPolygon } from "./shapes"
import type { Pt } from "./shapes"

/** A ceiling dome: pan about the way out of the ceiling, then tilt. */
const DOME: CameraDoc = {
  bounds: [0.12, 0.12, 0.08],
  fit: "native",
  joints: [
    { name: "pan", p: [0.5, 0.5, 0], a: [0, 0, -1], axis: "z", min: -180, max: 180, rest: 0, endless: false }, // prettier-ignore
    { name: "tilt", p: [0.5, 0.5, 0], a: [-1, 0, 0], axis: "x", min: 0, max: 80, rest: 0, endless: false }, // prettier-ignore
  ],
  lenses: [
    { name: "1", h: 90, v: 60, h_tele: null, v_tele: null, p: [0.5, 0.5, 0], n: [0, 0, -1], u: [0, 1, 0] }, // prettier-ignore
  ],
}

const cam = (p: Partial<FloorPlanTile> = {}, doc = DOME): FloorPlanTile =>
  ({
    id: "c1",
    x: 9.5,
    y: 9.5,
    width: 1,
    height: 1,
    tile_type: { has_fov: true, color: "#2563eb" },
    role_type: null,
    orientation: 0,
    label: "",
    color: "",
    status: "active",
    link_kind: "device",
    linked: { id: "d", name: "cam", kind: "device", camera: doc },
    mount: "ceiling",
    fov_deg: null,
    fov_distance: null,
    fov_direction: null,
    fov_anchor: "",
    fov_ptz: false,
    ...p,
  }) as unknown as FloorPlanTile

const wall = (points: Pt[]): FloorPlanWall =>
  ({
    id: points.flat().join("_"),
    label: "",
    points,
    height_mm: null,
    thickness_mm: 100,
    color: "",
    openings: [],
  }) as unknown as FloorPlanWall

const opts = {
  cellMm: 1000,
  racksBlock: false,
  room: { ceilingMm: 3000, trays: [], raised_floors: [] },
}
const see = (t: FloorPlanTile, walls: FloorPlanWall[] = []) =>
  cameraViews([t], walls, opts as never)

const box = (pts: Pt[]) => ({
  w: Math.max(...pts.map((p) => p[0])) - Math.min(...pts.map((p) => p[0])),
  h: Math.max(...pts.map((p) => p[1])) - Math.min(...pts.map((p) => p[1])),
})

beforeEach(clearViewCache)

describe("what a lens sees", () => {
  it("is the rectangle under a camera looking straight down", () => {
    const [v] = see(cam())
    const eye = v.cone!.lens.eye[1]
    expect(eye).toBeCloseTo(2.92)
    const b = box(v.polygon)
    // 90° across and 60° up and down, at the lens's height.
    expect(b.w).toBeCloseTo(2 * eye, 1)
    expect(b.h).toBeCloseTo(2 * eye * Math.tan(Math.PI / 6), 1)
    expect(polygonArea(v.polygon)).toBeCloseTo(b.w * b.h, 1)
  })

  it("tilts towards the tile's front under a ceiling, down on a wall", () => {
    const right = see(cam({ aim_tilt: 60, orientation: 90 }))[0].cone!.lens.look
    expect(right[0]).toBeCloseTo(Math.sin(Math.PI / 3))
    expect(right[2]).toBeCloseTo(0)
    const wall = see(
      cam({ mount: "wall", mount_height_mm: 2500, aim_tilt: 60 })
    )
    expect(wall[0].cone!.lens.look[1]).toBeCloseTo(-Math.sin(Math.PI / 3))
  })

  it("turns with its base and with its pan the same way round", () => {
    const base = see(cam({ aim_tilt: 60, orientation: 90 }))[0]
    const [bx, bz] = [base.cone!.lens.look[0], base.cone!.lens.look[2]]
    expect(Math.hypot(bx, bz)).toBeGreaterThan(0.8)
    const pan = see(cam({ aim_tilt: 60, aim_pan: 90 }))[0].cone!.lens.look
    expect(Math.abs(pan[0] * bx + pan[2] * bz)).toBeCloseTo(
      Math.hypot(bx, bz) ** 2,
      3
    )
  })

  it("draws the same floor as the cone in the room", () => {
    const [v] = see(cam({ aim_tilt: 25, aim_pan: 30 }))
    for (const i of v.cone!.corners) {
      const p = v.cone!.rim[i]
      if (p[1] > 0.01) continue
      const near = Math.min(
        ...v.polygon.map((q) => Math.hypot(q[0] - p[0], q[1] - p[2]))
      )
      expect(near).toBeLessThan(0.02)
    }
  })

  it("reaches as far as the tile says, else 20 m", () => {
    const far = (t: FloorPlanTile) =>
      Math.max(
        ...see(t).flatMap((v) =>
          v.polygon.map((q) => Math.hypot(q[0] - 10, q[1] - 10))
        )
      )
    expect(far(cam({ aim_tilt: 70 }))).toBeCloseTo(LENS_REACH_M, 0)
    expect(far(cam({ aim_tilt: 70, fov_distance: 6 }))).toBeCloseTo(6, 0)
  })

  it("stops at a wall", () => {
    const look = see(cam({ aim_tilt: 60 }))[0].cone!.lens.look
    const s = Math.sign(look[2])
    const at = 10 + s * 5
    const views = see(cam({ aim_tilt: 60 }), [wall([[0, at], [20, at]])]) // prettier-ignore
    expect(
      Math.max(...views.flatMap((v) => v.polygon.map((q) => s * (q[1] - 10))))
    ).toBeLessThan(5)
    expect(views.some((v) => pointInPolygon([10, 10 + s * 4], v.polygon))).toBe(
      true
    )
  })

  it("follows the pole and the tilt of the mounting", () => {
    expect(see(cam({ mount_drop_mm: 1000 }))[0].cone!.lens.eye[1]).toBeCloseTo(
      1.92
    )
    const tilted = see(cam({ mount_tilt: 30 }))[0].cone!.lens.look
    expect(tilted[1]).toBeCloseTo(-Math.cos(Math.PI / 6))
  })
})

describe("a field of view set by hand", () => {
  const hand = { fov_deg: 60, fov_distance: 7, fov_direction: 45 }

  it("wins over the lens, exactly as without one", () => {
    const withLens = see(cam(hand))
    clearViewCache()
    const without = see(cam({ ...hand, linked: null }))
    expect(withLens).toEqual(without)
    expect(withLens[0].cone).toBeUndefined()
  })

  it("wins as a ring too", () => {
    expect(see(cam({ fov_ptz: true }))[0].ring).toBe(true)
  })
})

describe("jointAngle", () => {
  it("keeps to the limits, and wraps when endless", () => {
    expect(jointAngle({ min: 0, max: 60, endless: false }, 75)).toBe(60)
    expect(jointAngle({ min: -180, max: 180, endless: true }, 190)).toBe(-170)
  })
})

describe("speed", () => {
  const cams = Array.from({ length: 100 }, (_, i) =>
    cam({
      id: `c${i}`,
      x: (i % 10) * 12,
      y: Math.floor(i / 10) * 12,
      aim_tilt: 50,
      aim_pan: i,
    })
  )
  const walls = Array.from({ length: 60 }, (_, i) =>
    wall([
      [i * 2, 0],
      [i * 2, 118],
    ])
  )

  it("works out only the camera that moved", () => {
    cameraViews(cams, walls, opts as never)
    const before = cacheStats.misses
    cameraViews(cams, walls, opts as never)
    expect(cacheStats.misses).toBe(before)
    const moved = cams.map((c, i) => (i === 7 ? { ...c, aim_pan: 33 } : c))
    const t = performance.now()
    cameraViews(moved, walls, opts as never)
    expect(cacheStats.misses).toBe(before + 1)
    expect(performance.now() - t).toBeLessThan(150)
  })
})

describe("cameraPose", () => {
  it("has a handle for every joint, where it stands", () => {
    const pose = cameraPose(
      { plan: { cell_mm: 1000, ceiling_mm: 3000 } },
      frameTile(cam()),
      { camera: DOME }
    )
    expect(pose.joints.map((j) => j.joint.name)).toEqual(["pan", "tilt"])
    expect(pose.joints[0].axis[1]).toBeCloseTo(-1)
  })
})
