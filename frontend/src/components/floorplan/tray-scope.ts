// Which trays run through a room or a location of the plan (#629).

import type { FloorPlanArea } from "@/lib/api"

import { nearestOn } from "./mounting"
import { boxCorners, pointInPolygon } from "./shapes"
import type { Pt } from "./shapes"

type AreaBox = Pick<
  FloorPlanArea,
  "shape" | "points" | "x" | "y" | "width" | "height" | "rotation"
>

/** How far beside the outline a line still runs along it (cells). */
const ALONG = 1e-6

/** Whether any part of a line runs through the area. Along its edge counts,
 * a tray on the room's wall; touching it in one point does not. */
export function lineInArea(line: readonly Pt[], area: AreaBox): boolean {
  const ring: readonly Pt[] =
    area.shape === "polygon" ? area.points : boxCorners(area)
  for (let i = 0; i + 1 < line.length; i++) {
    const [ax, ay] = line[i]
    const dx = line[i + 1][0] - ax
    const dy = line[i + 1][1] - ay
    const length = Math.hypot(dx, dy)
    if (!length) continue
    // Cut the segment where it meets the outline, and where a corner lies
    // beside it: each piece is then in, out or along the edge as a whole,
    // so its middle tells.
    const cuts = [0, 1]
    for (let j = 0; j < ring.length; j++) {
      const [cx, cy] = ring[j]
      const [ex, ey] = ring[(j + 1) % ring.length]
      cuts.push(((cx - ax) * dx + (cy - ay) * dy) / length ** 2)
      const det = dx * (ey - cy) - dy * (ex - cx)
      if (Math.abs(det) > 1e-12)
        cuts.push(((cx - ax) * (ey - cy) - (cy - ay) * (ex - cx)) / det)
    }
    const at = cuts.filter((t) => t >= 0 && t <= 1).sort((a, b) => a - b)
    for (let k = 0; k + 1 < at.length; k++) {
      if ((at[k + 1] - at[k]) * length < 1e-3) continue
      const m = (at[k] + at[k + 1]) / 2
      const mid: Pt = [ax + m * dx, ay + m * dy]
      if (pointInPolygon(mid, ring)) return true
      if ((nearestOn([...ring, ring[0]], mid)?.d ?? 1) < ALONG) return true
    }
  }
  return false
}

/** Where an object is said to be: the room and location of its form. */
export interface WhereScope {
  room: { id: string; name: string } | null
  location: { id: string; name: string } | null
  /** The location and those below it. */
  locationIds: ReadonlySet<string>
  /** The locations it is in. */
  aboveIds: ReadonlySet<string>
  /** The rooms in `locationIds`. */
  roomIds: ReadonlySet<string>
}

/** A plan, as far as it tells where its trays are. */
export interface ScopePlan {
  locationId: string | null
  areas: readonly FloorPlanArea[]
}

/**
 * Which part of each plan is the room, else the location: its areas, none
 * of them (`[]`) or the whole plan ("all"). Null when no plan can tell: then
 * all trays are offered. A plan that can't tell counts as elsewhere once
 * another one can.
 */
export function whereOnPlans(
  { room, location, locationIds, aboveIds, roomIds }: WhereScope,
  plans: readonly ScopePlan[]
): { name: string; parts: ("all" | FloorPlanArea[])[] } | null {
  if (room) {
    const parts = plans.map((p) =>
      p.areas.filter((a) => a.room?.id === room.id)
    )
    if (parts.some((p) => p.length)) return { name: room.name, parts }
  }
  if (!location) return null
  const parts = plans.map((p) => {
    if (p.locationId && locationIds.has(p.locationId)) return "all"
    const own = p.areas.filter(
      (a) =>
        (a.location && locationIds.has(a.location.id)) ||
        (a.room && roomIds.has(a.room.id))
    )
    if (own.length) return own
    // The plan of another location; of a location above, it may be there.
    return p.locationId && !aboveIds.has(p.locationId) ? [] : null
  })
  if (parts.every((p) => p === null)) return null
  const found = parts.some((p) => p?.length)
  return {
    name: location.name,
    parts: parts.map((p) => p ?? (found ? [] : "all")),
  }
}

/** The locations a location is in. */
export function locationsAbove(
  id: string | null,
  locations: readonly { id: string; parent_id: string | null }[]
): Set<string> {
  const parents = new Map(locations.map((l) => [l.id, l.parent_id]))
  const out = new Set<string>()
  for (let at = id && parents.get(id); at && !out.has(at); at = parents.get(at))
    out.add(at)
  return out
}

/** A location and all below it. */
export function locationsBelow(
  id: string | null,
  locations: readonly { id: string; parent_id: string | null }[]
): Set<string> {
  const out = new Set<string>(id ? [id] : [])
  for (let before = -1; before !== out.size;) {
    before = out.size
    for (const l of locations)
      if (l.parent_id && out.has(l.parent_id)) out.add(l.id)
  }
  return out
}
