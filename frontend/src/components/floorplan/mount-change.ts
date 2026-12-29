import type { FloorPlan, FloorPlanTile } from "@/lib/api"

import { findCollision } from "./canvas-geometry"
import {
  canMount,
  centredAt,
  isMounted,
  mountPatch,
  nearestOn,
  nearestTray,
  wallFacing,
} from "./mounting"
import type { MountTray, Mounting } from "./mounting"
import type { Pt } from "./cable-route"

/** A grid tile this near its tray's line (cells) is on it. */
const GRID_REACH_CELLS = 0.75

/** The plan a tile is mounted on, as far as a change reads it. */
export interface MountScene {
  plan: Pick<
    FloorPlan,
    "layout_mode" | "cell_mm" | "grid_width" | "grid_height"
  >
  trays: readonly MountTray[]
  walls: Parameters<typeof wallFacing>[1]
  tiles: FloorPlanTile[]
}

/**
 * What a tile becomes when its mounting changes. `change.mount` alone
 * starts that mounting afresh, other fields alter the one it has. On a tray
 * it goes to the tray named - else the nearest - and stands on its line; on
 * a wall its front turns away from it. Null when nothing changes (a rack, a
 * zone, no tray on the plan); "blocked" when another tile stands on the
 * floor there. The plan's editor and the device form both ask here.
 */
export function mountChange(
  t: FloorPlanTile,
  change: Mounting,
  { plan, trays, walls, tiles }: MountScene
): Partial<FloorPlanTile> | "blocked" | null {
  if (!canMount(t)) return null
  if (!change.mount && !change.mount_tray) return change
  const free = plan.layout_mode === "free"
  const mount = change.mount ?? t.mount ?? "floor"
  const c: Pt = [t.x + t.width / 2, t.y + t.height / 2]
  const tray =
    mount !== "tray"
      ? null
      : change.mount_tray
        ? trays.find((x) => x.id === change.mount_tray)
        : nearestTray(trays, c)?.tray
  if (mount === "tray" && !tray) return null
  let patch: Partial<FloorPlanTile> = change.mount
    ? {
        ...mountPatch(t, mount, tray?.id ?? null),
        ...change,
        mount_tray: tray?.id ?? null,
      }
    : change
  const on = tray ? nearestOn(tray.points, c) : null
  // A grid tile whose cell the tray runs by stays in its cell.
  if (on && (free ? on.d > 1e-3 : on.d > GRID_REACH_CELLS))
    patch = { ...patch, ...centredAt(t, on.at, plan) }
  if (change.mount === "wall" && t.width === t.height) {
    const deg = wallFacing(t, walls, plan)
    if (deg !== null) patch = { ...patch, orientation: deg }
  }
  if (
    change.mount === "floor" &&
    isMounted(t) &&
    !free &&
    findCollision(tiles, t, t.id)
  )
    return "blocked"
  return patch
}
