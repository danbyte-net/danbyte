import type { FloorPlanTile } from "@/lib/api"

import { mountFrame } from "./mount-frame"
import type { FrameRoom, FrameTile } from "./mount-frame"
import { centredAt, nearestTray } from "./mounting"
import { add, dot, scale, sub } from "./vec"
import type { Vec3 } from "./vec"

/**
 * Dragging a mounted device in the 3D room: it keeps to what it hangs on -
 * the ceiling, its wall, or a tray. A ray under the pointer in, the fields
 * that change out. Metres; x east, y up, z south.
 */

/** A line from the eye through the pointer; `d` is a unit vector. */
export interface Ray3 {
  o: Vec3
  d: Vec3
}

export interface DragRoom extends FrameRoom {
  plan: FrameRoom["plan"] & {
    grid_width: number
    grid_height: number
    layout_mode?: string
  }
  trays: NonNullable<FrameRoom["trays"]>
}

/** Heights move in steps of this many mm. */
export const HEIGHT_STEP_MM = 10
/** On a free plan a drag stops on the half cells; Alt moves freely. */
const FREE_STEP = 0.5
/** Another tray this near the pointer (cells) takes the device over. */
const TRAY_REACH = 1
/** How far a drag may leave the plan before it is a line to the horizon. */
const FAR_M = 500

/** Where a ray meets the level plane at `y`, or null. */
export function onLevel(ray: Ray3, y: number): Vec3 | null {
  if (Math.abs(ray.d[1]) < 1e-6) return null
  const t = (y - ray.o[1]) / ray.d[1]
  return t > 0 && t < FAR_M ? add(ray.o, ray.d, t) : null
}

/** The height of the point on the upright line through `at` nearest a ray. */
export function heightOn(ray: Ray3, at: Vec3): number | null {
  const flat = ray.d[0] ** 2 + ray.d[2] ** 2
  if (flat < 1e-6) return null
  const w = sub(at, ray.o)
  const t = (w[0] * ray.d[0] + w[2] * ray.d[2]) / flat
  return t > 0 ? ray.o[1] + ray.d[1] * t : null
}

const step = (mm: number) =>
  Math.max(0, Math.round(mm / HEIGHT_STEP_MM) * HEIGHT_STEP_MM)

/** The pole's length that ends at the pointer, or null off it. */
export function dragPole(
  room: DragRoom,
  tile: FrameTile,
  ray: Ray3,
  /** From the pole's end to where it was taken hold of (m). */
  grab = 0
): Partial<FloorPlanTile> | null {
  const spot = mountFrame(room, tile)
  const y = spot && heightOn(ray, spot.at)
  if (!spot || y == null) return null
  const top = spot.fixed[1]
  const drop = step((top - Math.max(0, Math.min(top, y - grab))) * 1000)
  return { mount_drop_mm: Math.min(drop, Math.floor(top * 1000)) || null }
}

/** The tile's place (and height, tray) with its device under the pointer.
 * `free`: no snapping (Alt). */
export function dragMounted(
  room: DragRoom,
  tile: FrameTile,
  ray: Ray3,
  { offset = [0, 0, 0], free = false }: { offset?: Vec3; free?: boolean } = {}
): Partial<FloorPlanTile> | null {
  const spot = mountFrame(room, tile)
  if (!spot) return null
  const c = room.plan.cell_mm / 1000
  const size = { width: tile.w, height: tile.h }
  const snap = (v: number) =>
    room.plan.layout_mode === "free" && !free
      ? Math.round(v / FREE_STEP) * FREE_STEP
      : v
  const put = (x: number, z: number) =>
    centredAt(size, [snap(x / c), snap(z / c)], room.plan)

  if (tile.mount === "wall") {
    const hit = onWall(room, spot.at, spot.out, ray, offset)
    if (!hit) return null
    const mm = Math.min(room.plan.ceiling_mm, step(hit.at[1] * 1000))
    // Beside the wall as far as it was, along it with the pointer.
    const centre: Vec3 = [
      (tile.x + tile.w / 2) * c,
      0,
      (tile.y + tile.h / 2) * c,
    ]
    const off = dot(sub(centre, spot.at), spot.out)
    const to = add(hit.at, spot.out, off)
    return {
      ...centredAt(size, [to[0] / c, to[2] / c], room.plan),
      mount_height_mm: mm,
    }
  }
  const p = onLevel(ray, spot.at[1])
  if (!p) return null
  const at = sub(p, offset)
  if (tile.mount === "tray") {
    const now = room.trays.filter((t) => t.id === tile.mount_tray)
    const cell: [number, number] = [at[0] / c, at[2] / c]
    const on =
      nearestTray(room.trays, cell, TRAY_REACH) ?? nearestTray(now, cell)
    if (!on) return null
    return {
      ...centredAt(size, on.at, room.plan),
      ...(on.tray.id === tile.mount_tray ? {} : { mount_tray: on.tray.id }),
    }
  }
  return put(at[0], at[2])
}

/** Where the pointer is on the wall a device hangs on, kept between the
 * wall's ends. */
function onWall(
  room: DragRoom,
  at: Vec3,
  normal: Vec3,
  ray: Ray3,
  offset: Vec3
): { at: Vec3 } | null {
  const den = dot(ray.d, normal)
  if (Math.abs(den) < 1e-4) return null
  const t = dot(sub(at, ray.o), normal) / den
  if (t <= 0 || t > FAR_M) return null
  const p = sub(add(ray.o, ray.d, t), offset)
  const c = room.plan.cell_mm / 1000
  // The piece of wall it is on: along the normal's own line.
  const along: Vec3 = [-normal[2], 0, normal[0]]
  let span: [number, number] | null = null
  for (const w of room.walls ?? [])
    for (let i = 0; i + 1 < w.points.length; i++) {
      const [a, b] = [w.points[i], w.points[i + 1]].map(([x, z]): Vec3 =>
        sub([x * c, at[1], z * c], at)
      )
      if (
        Math.abs(dot(sub(b, a), normal)) > 1e-3 ||
        Math.abs(dot(a, normal)) > (w.thickness_mm ?? 100) / 2000 + 0.02
      )
        continue
      const [s, e] = [dot(a, along), dot(b, along)].sort((x, y) => x - y)
      if (s <= 0.01 && e >= -0.01) span = [s, e]
    }
  let s = dot(sub(p, at), along)
  if (span) s = Math.max(span[0], Math.min(span[1], s))
  const to = add(at, scale(along, s))
  return { at: [to[0], p[1], to[2]] }
}
