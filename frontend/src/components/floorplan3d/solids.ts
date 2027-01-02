import type { Vec3 } from "./camera-math"
import {
  WALL_THICKNESS_M,
  cabinetBoxM,
  cellToWorld,
  floorDeviceBoxM,
  mm,
  rackFootprintM,
  tileWorldPose,
  wallSegmentsWithOpenings,
} from "./world"
import type { SceneTile, ScenePayload, SceneWall } from "./world"
import { isMounted } from "../floorplan/mounting"

/**
 * The room as plain boxes, worked out from the plan's own numbers: what the
 * camera flies clear of, and what stops someone walking. Never read from the
 * drawn meshes, which are many and come and go with the distance.
 */
export interface Solid {
  /** Its middle on the floor (m). */
  x: number
  z: number
  /** The way its length runs, a unit vector on the floor. */
  ux: number
  uz: number
  /** Half its length along that, and half its width across (m). */
  hu: number
  hv: number
  /** From and to this height (m). */
  y0: number
  y1: number
}

/** The walls, with their doors left open and what is left over them. */
export function wallSolids(
  plan: ScenePayload["plan"],
  walls: readonly SceneWall[]
): Solid[] {
  return walls.flatMap((w) => {
    const top = mm(w.height_mm ?? plan.ceiling_mm)
    const half = (w.thickness_mm ? mm(w.thickness_mm) : WALL_THICKNESS_M) / 2
    return wallSegmentsWithOpenings(w.points, w.openings, top).flatMap((b) => {
      const [ax, az] = cellToWorld(plan, b.x0, b.z0)
      const [bx, bz] = cellToWorld(plan, b.x1, b.z1)
      const len = Math.hypot(bx - ax, bz - az)
      if (len < 1e-6) return []
      return [
        {
          x: (ax + bx) / 2,
          z: (az + bz) / 2,
          ux: (bx - ax) / len,
          uz: (bz - az) / len,
          hu: len / 2 + half,
          hv: half,
          y0: b.y0,
          y1: b.y1,
        },
      ]
    })
  })
}

/** What stands on the floor: racks, cabinets and devices, as they are turned.
 * What hangs on a wall, a tray or the ceiling is walked past. */
export function tileSolids(
  plan: ScenePayload["plan"],
  tiles: readonly SceneTile[]
): Solid[] {
  return tiles.flatMap((t) => {
    if (isMounted(t)) return []
    const size = t.rack
      ? rackFootprintM(t.rack)
      : t.cabinet
        ? cabinetBoxM(t.cabinet)
        : null
    const dev = !size && t.device ? floorDeviceBoxM(t.device) : null
    const box = size ? { w: size.width, h: size.height, d: size.depth } : dev
    if (!box) return []
    const {
      centre: [x, z],
      rotY,
    } = tileWorldPose(plan, t)
    return [
      {
        x,
        z,
        ux: Math.cos(rotY),
        uz: -Math.sin(rotY),
        hu: box.w / 2,
        hv: box.d / 2,
        y0: 0,
        y1: box.h,
      },
    ]
  })
}

/** The middle of what stands on the floor, else of the plan (m). */
export function middleOf(
  plan: ScenePayload["plan"],
  solids: readonly Solid[]
): [x: number, z: number] {
  const n = solids.length
  if (n === 0) {
    const [w, d] = cellToWorld(plan, plan.grid_width, plan.grid_height)
    return [w / 2, d / 2]
  }
  return [
    solids.reduce((sum, s) => sum + s.x, 0) / n,
    solids.reduce((sum, s) => sum + s.z, 0) / n,
  ]
}

/** How far off the plan one can walk (m). */
const PAST_EDGE_M = 3

/** What keeps one near the plan: a box along each side, out of sight. */
export function edgeSolids(plan: ScenePayload["plan"]): Solid[] {
  const [w, d] = cellToWorld(plan, plan.grid_width, plan.grid_height)
  const side = (x: number, z: number, hu: number, hv: number): Solid => ({
    x,
    z,
    ux: 1,
    uz: 0,
    hu,
    hv,
    y0: 0,
    y1: 100,
  })
  const off = PAST_EDGE_M + 1
  return [
    side(w / 2, -off, w / 2 + off, 1),
    side(w / 2, d + off, w / 2 + off, 1),
    side(-off, d / 2, 1, d / 2 + off),
    side(w + off, d / 2, 1, d / 2 + off),
  ]
}

/** Where the line a → b first meets the box, 0…1 along it; null for never. */
export function lineHitsSolid(a: Vec3, b: Vec3, s: Solid): number | null {
  const local = (p: Vec3): Vec3 => {
    const dx = p[0] - s.x
    const dz = p[2] - s.z
    return [dx * s.ux + dz * s.uz, p[1], -dx * s.uz + dz * s.ux]
  }
  const p = local(a)
  const q = local(b)
  const lo: Vec3 = [-s.hu, s.y0, -s.hv]
  const hi: Vec3 = [s.hu, s.y1, s.hv]
  let t0 = 0
  let t1 = 1
  for (let i = 0; i < 3; i++) {
    const d = q[i] - p[i]
    if (Math.abs(d) < 1e-12) {
      if (p[i] < lo[i] || p[i] > hi[i]) return null
      continue
    }
    const u = (lo[i] - p[i]) / d
    const v = (hi[i] - p[i]) / d
    t0 = Math.max(t0, Math.min(u, v))
    t1 = Math.min(t1, Math.max(u, v))
    if (t0 > t1) return null
  }
  return t0
}

function firstHit(a: Vec3, b: Vec3, solids: readonly Solid[]): number | null {
  let first: number | null = null
  for (const s of solids) {
    const t = lineHitsSolid(a, b, s)
    if (t !== null && (first === null || t < first)) first = t
  }
  return first
}

/** Closer than this share of the way asked for, the view rises over the wall
 * instead of coming in front of it. */
const CLOSER_SHARE = 0.85
/** How far off a wall the camera stays (m). */
const OFF_WALL_M = 0.15
const RISE_STEP = (10 * Math.PI) / 180
/** From above it is seen at a slant: a little further off. */
const RISE_BACK = 1.25
const MAX_RISE = (75 * Math.PI) / 180

/**
 * Where to stand to see `target` when a wall is between it and `position`:
 * in front of the wall when that is not much closer, else higher up from the
 * same side, looking over it. As asked when nothing is in the way.
 */
export function standClear(
  target: Vec3,
  position: Vec3,
  solids: readonly Solid[]
): Vec3 {
  const hit = firstHit(target, position, solids)
  if (hit === null) return position
  const d: Vec3 = [
    position[0] - target[0],
    position[1] - target[1],
    position[2] - target[2],
  ]
  const dist = Math.hypot(...d)
  const along = (t: number): Vec3 => [
    target[0] + d[0] * t,
    target[1] + d[1] * t,
    target[2] + d[2] * t,
  ]
  const closer = hit - OFF_WALL_M / dist
  if (closer >= CLOSER_SHARE) return along(closer)
  const flat = Math.hypot(d[0], d[2])
  if (flat > 1e-6)
    for (
      let up = Math.atan2(d[1], flat) + RISE_STEP;
      up <= MAX_RISE;
      up += RISE_STEP
    ) {
      const p: Vec3 = [
        target[0] + (d[0] / flat) * Math.cos(up) * dist * RISE_BACK,
        target[1] + Math.sin(up) * dist * RISE_BACK,
        target[2] + (d[2] / flat) * Math.cos(up) * dist * RISE_BACK,
      ]
      if (firstHit(target, p, solids) === null) return p
    }
  return along(Math.max(closer, hit * 0.5))
}
