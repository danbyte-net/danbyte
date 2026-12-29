import type {
  FloorPlanTile,
  FloorTileMount,
  FloorTileMountSide,
} from "@/lib/api"

import { trayElevationMm } from "./cable-route"
import type { PlenumRect, Pt } from "./cable-route"

/**
 * How a tile's device is mounted: on the floor, on a wall, under the
 * ceiling, or under or on the side of a cable tray. api/mounting.py is the
 * same arithmetic; the server's answer is what is saved.
 */

/** A device on a wall with no height of its own (mm). */
export const WALL_HEIGHT_MM = 2400

/** The mounting fields, as a tile and a scene tile carry them. */
export interface Mounting {
  mount?: FloorTileMount
  mount_height_mm?: number | null
  mount_drop_mm?: number | null
  /** The tray's id. */
  mount_tray?: string | null
  mount_side?: FloorTileMountSide
  mount_tilt?: number
}

/** A tray as far as a mounting reads it. */
export interface MountTray {
  id: string
  points: [number, number][]
  level: string
  elevation_mm: number | null
}

/** What a mounting is worked out against. */
export interface MountPlan {
  ceilingMm: number
  trays: readonly MountTray[]
  areas?: PlenumRect[]
}

export const MOUNT_LABEL: Record<FloorTileMount, string> = {
  floor: "Floor",
  wall: "Wall",
  ceiling: "Ceiling",
  tray: "Tray",
}

/** What a role or tile type may suggest; none of them is the floor. */
export const DEFAULT_MOUNT_OPTIONS = [
  { value: "wall", label: MOUNT_LABEL.wall },
  { value: "ceiling", label: MOUNT_LABEL.ceiling },
]

/** Hangs on something: it takes no floor space. */
export const isMounted = (t: Mounting): boolean =>
  !!t.mount && t.mount !== "floor"

/** Racks, cabinets, zones and nested plans stand on the floor. */
export function canMount(
  t: Pick<FloorPlanTile, "tile_type" | "linked" | "link_kind">
): boolean {
  const kind = t.linked?.kind || t.link_kind
  return (
    !t.tile_type?.is_zone &&
    kind !== "rack" &&
    kind !== "cabinet" &&
    kind !== "floorplan"
  )
}

/** Whether the pole's length applies: under a ceiling or a tray. */
export const hasPole = (t: Mounting): boolean =>
  t.mount === "ceiling" ||
  (t.mount === "tray" && (t.mount_side ?? "under") === "under")

export const poleMm = (t: Mounting): number =>
  hasPole(t) ? (t.mount_drop_mm ?? 0) : 0

/** The height of what the device is fixed to; null on the floor. */
export function anchorHeightMm(t: Mounting, plan: MountPlan): number | null {
  if (!isMounted(t)) return null
  if (t.mount === "wall")
    return t.mount_height_mm ?? Math.min(WALL_HEIGHT_MM, plan.ceilingMm)
  const tray =
    t.mount === "tray" ? plan.trays.find((x) => x.id === t.mount_tray) : null
  return tray
    ? trayElevationMm(tray, plan.ceilingMm, plan.areas)
    : plan.ceilingMm
}

/** The device's height above the finished floor: the end of its pole. */
export function deviceHeightMm(t: Mounting, plan: MountPlan): number | null {
  const at = anchorHeightMm(t, plan)
  return at === null ? null : Math.round(Math.max(0, at - poleMm(t)))
}

/** The patch that mounts a tile as `mount`, leaving no field behind that
 * does not fit; the pole is kept between a ceiling and a tray. */
export function mountPatch(
  t: Mounting,
  mount: FloorTileMount,
  trayId: string | null = null
): Required<Mounting> {
  const next = { mount, mount_side: "under" as const }
  return {
    ...next,
    mount_height_mm: null,
    mount_drop_mm: hasPole(next) ? (t.mount_drop_mm ?? null) : null,
    mount_tray: mount === "tray" ? trayId : null,
    mount_tilt: mount === "floor" ? 0 : (t.mount_tilt ?? 0),
  }
}

/** The place on a polyline nearest `p`. */
export function nearestOn(
  points: readonly (readonly [number, number])[],
  p: Pt
): { seg: number; t: number; at: Pt; d: number } | null {
  let best: { seg: number; t: number; at: Pt; d: number } | null = null
  for (let seg = 0; seg + 1 < points.length; seg++) {
    const [ax, ay] = points[seg]
    const dx = points[seg + 1][0] - ax
    const dy = points[seg + 1][1] - ay
    const len2 = dx * dx + dy * dy
    const t =
      len2 < 1e-12
        ? 0
        : Math.max(0, Math.min(1, ((p[0] - ax) * dx + (p[1] - ay) * dy) / len2))
    const at: Pt = [ax + t * dx, ay + t * dy]
    const d = Math.hypot(p[0] - at[0], p[1] - at[1])
    if (!best || d < best.d - 1e-9) best = { seg, t, at, d }
  }
  return best
}

/** The tray nearest a point (cells), within `reach`. */
export function nearestTray<T extends MountTray>(
  trays: readonly T[],
  p: Pt,
  reach = Infinity
): { tray: T; at: Pt; d: number } | null {
  let best: { tray: T; at: Pt; d: number } | null = null
  for (const tray of trays) {
    if (tray.level === "underfloor") continue
    const hit = nearestOn(tray.points, p)
    if (hit && hit.d <= reach && (!best || hit.d < best.d))
      best = { tray, at: hit.at, d: hit.d }
  }
  return best
}

/** Where `centre` goes when its tray's points change: the same share of
 * the same segment, or - points added or taken out - the nearest place on
 * the tray as it is now. */
export function movedWithTray(
  before: readonly (readonly [number, number])[],
  after: readonly (readonly [number, number])[],
  centre: Pt
): Pt {
  const at = nearestOn(before, centre)
  if (!at) return centre
  let to: Pt
  if (before.length === after.length) {
    const a = after[at.seg]
    const b = after[at.seg + 1]
    to = [a[0] + at.t * (b[0] - a[0]), a[1] + at.t * (b[1] - a[1])]
  } else {
    const hit = nearestOn(after, at.at)
    if (!hit) return centre
    to = hit.at
  }
  return [centre[0] + to[0] - at.at[0], centre[1] + to[1] - at.at[1]]
}

/** The mounting that keeps a tile at its height once its tray is gone:
 * under the ceiling, on a pole as long as the difference. */
export function ceilingFromTray(t: Mounting, plan: MountPlan): Mounting {
  const drop = Math.max(
    0,
    Math.round(plan.ceilingMm - (deviceHeightMm(t, plan) ?? 0))
  )
  return {
    mount: "ceiling",
    mount_tray: null,
    mount_side: "under",
    mount_height_mm: null,
    mount_drop_mm: drop || null,
  }
}

/** How far past a tile's own edge a wall may be and still carry it (mm). */
export const WALL_REACH_MM = 400

/** The way a tile's front turns on the wall it hangs on: away from the
 * nearest one within reach, on the tile's side of it. A quarter turn on a
 * grid plan. Null with no wall there. */
export function wallFacing(
  t: { x: number; y: number; width: number; height: number },
  walls: readonly {
    points: readonly (readonly [number, number])[]
    thickness_mm?: number | null
  }[],
  plan: { cell_mm: number; layout_mode?: string }
): number | null {
  const c: Pt = [t.x + t.width / 2, t.y + t.height / 2]
  let best: { d: number; deg: number } | null = null
  for (const w of walls) {
    const hit = nearestOn(w.points, c)
    const reach =
      Math.max(t.width, t.height) / 2 +
      ((w.thickness_mm ?? 100) / 2 + WALL_REACH_MM) / plan.cell_mm
    if (!hit || hit.d > reach || (best && best.d <= hit.d)) continue
    const [a, b] = [w.points[hit.seg], w.points[hit.seg + 1]]
    let n = [-(b[1] - a[1]), b[0] - a[0]]
    if ((c[0] - hit.at[0]) * n[0] + (c[1] - hit.at[1]) * n[1] < 0)
      n = [-n[0], -n[1]]
    // 0 is up the plan, clockwise.
    const deg = (Math.atan2(n[0], -n[1]) * 180) / Math.PI
    best = { d: hit.d, deg }
  }
  if (!best) return null
  const step = plan.layout_mode === "free" ? 1 : 90
  return (Math.round(best.deg / step) * step + 360) % 360
}

/** The plan direction a tray's left and right sides face, in degrees
 * (0 up, clockwise), where the tray passes `p`. */
export function traySideDeg(
  tray: Pick<MountTray, "points">,
  p: Pt
): { left: number; right: number } | null {
  const hit = nearestOn(tray.points, p)
  if (!hit) return null
  const [a, b] = [tray.points[hit.seg], tray.points[hit.seg + 1]]
  const along = (Math.atan2(b[0] - a[0], -(b[1] - a[1])) * 180) / Math.PI
  return { left: (along + 270) % 360, right: (along + 90) % 360 }
}

const r3 = (v: number) => Math.round(v * 1000) / 1000

/** A tile's rect put with its centre at `c`: on whole cells of a grid
 * plan, anywhere on a free one, inside the plan. */
export function centredAt(
  t: { width: number; height: number },
  c: Pt,
  plan: { grid_width: number; grid_height: number; layout_mode?: string }
): { x: number; y: number } {
  const put = (v: number, size: number, max: number) => {
    const at = Math.max(0, Math.min(max - size, v - size / 2))
    return plan.layout_mode === "free" ? r3(at) : Math.floor(at + 0.5)
  }
  return {
    x: put(c[0], t.width, plan.grid_width),
    y: put(c[1], t.height, plan.grid_height),
  }
}

/** Tiles after their trays changed: those on a tray whose points moved go
 * with it, those on a tray that is gone hang on `heir` (a split or a join)
 * or, without one within reach, at their height under the ceiling. Returns
 * only the tiles that change. */
export function followTrays<
  T extends Mounting & {
    id: string
    x: number
    y: number
    width: number
    height: number
  },
>(
  tiles: readonly T[],
  before: MountPlan,
  after: readonly MountTray[],
  plan: { grid_width: number; grid_height: number; layout_mode?: string },
  heirs: readonly MountTray[] = []
): Map<string, T> {
  const out = new Map<string, T>()
  const was = new Map(before.trays.map((t) => [t.id, t]))
  const now = new Map(after.map((t) => [t.id, t]))
  for (const t of tiles) {
    if (t.mount !== "tray" || !t.mount_tray) continue
    const old = was.get(t.mount_tray)
    if (!old) continue
    const tray = now.get(t.mount_tray)
    if (tray === old || (tray && tray.points === old.points && !heirs.length))
      continue
    const c: Pt = [t.x + t.width / 2, t.y + t.height / 2]
    if (heirs.length) {
      // The run was cut or joined: the piece it is on now, not moved.
      const on = nearestTray([...(tray ? [tray] : []), ...heirs], c)
      if (on && on.tray.id !== t.mount_tray)
        out.set(t.id, { ...t, mount_tray: on.tray.id })
      if (on) continue
    }
    if (!tray) {
      out.set(t.id, { ...t, ...ceilingFromTray(t, before) })
      continue
    }
    const to = centredAt(t, movedWithTray(old.points, tray.points, c), plan)
    if (to.x !== t.x || to.y !== t.y) out.set(t.id, { ...t, ...to })
  }
  return out
}
