// Which trays run through a room or a location of the plan (#629).

import type { FloorPlanArea } from "@/lib/api"

import { boxCorners, pointInPolygon } from "./shapes"
import type { Pt } from "./shapes"

type AreaBox = Pick<
  FloorPlanArea,
  "shape" | "points" | "x" | "y" | "width" | "height" | "rotation"
>

/** Whether any part of a line lies inside the area, also when it only
 * passes through. A line that just touches the edge doesn't count. */
export function lineInArea(line: readonly Pt[], area: AreaBox): boolean {
  const ring: readonly Pt[] =
    area.shape === "polygon" ? area.points : boxCorners(area)
  for (let i = 0; i + 1 < line.length; i++) {
    const [ax, ay] = line[i]
    const dx = line[i + 1][0] - ax
    const dy = line[i + 1][1] - ay
    // Cut the segment where it meets the outline: each piece is then
    // entirely in or out, so its middle tells.
    const cuts = [0, 1]
    for (let j = 0; j < ring.length; j++) {
      const [cx, cy] = ring[j]
      const [ex, ey] = ring[(j + 1) % ring.length]
      const det = dx * (ey - cy) - dy * (ex - cx)
      if (Math.abs(det) < 1e-12) continue
      const t = ((cx - ax) * (ey - cy) - (cy - ay) * (ex - cx)) / det
      const u = ((cx - ax) * dy - (cy - ay) * dx) / det
      if (t > 0 && t < 1 && u > -1e-9 && u < 1 + 1e-9) cuts.push(t)
    }
    cuts.sort((a, b) => a - b)
    for (let k = 0; k + 1 < cuts.length; k++) {
      const [from, to] = [cuts[k], cuts[k + 1]]
      if ((to - from) * Math.hypot(dx, dy) < 1e-3) continue
      const m = (from + to) / 2
      if (pointInPolygon([ax + m * dx, ay + m * dy], ring)) return true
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
  /** The rooms in them. */
  roomIds: ReadonlySet<string>
}

/**
 * What `where` is on a plan: the areas linked to the room, else those in the
 * location. Null when the plan can't tell (nothing on it is linked to them)
 * and when all of the plan is in the location.
 */
export function whereOnPlan(
  where: WhereScope,
  planLocationId: string | null,
  areas: readonly FloorPlanArea[]
): { name: string; areas: FloorPlanArea[] } | null {
  const { room, location } = where
  if (room) {
    const own = areas.filter((a) => a.room?.id === room.id)
    if (own.length) return { name: room.name, areas: own }
  }
  if (!location) return null
  if (planLocationId && where.locationIds.has(planLocationId)) return null
  const own = areas.filter(
    (a) =>
      (a.location && where.locationIds.has(a.location.id)) ||
      (a.room && where.roomIds.has(a.room.id))
  )
  return own.length ? { name: location.name, areas: own } : null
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
