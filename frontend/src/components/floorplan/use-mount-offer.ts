import { useCallback, useEffect, useRef, useState } from "react"

import type { FloorPlan } from "@/lib/api"

import type { PlanDraftApi } from "./edit-history"
import { canMount, centredAt, nearestOn, nearestTray } from "./mounting"
import type { Pt, PlanShape } from "./shapes"
import { structureLists } from "./structure"
import type { StructShape } from "./structure"
import type { EditTile } from "./use-plan-edit-state"

/** How near a tray's line a tile's middle is dropped to be on it (cells). */
export const TRAY_DROP_CELLS = 0.6

export interface MountOffer {
  tileIds: string[]
  tray: { id: string; name: string }
}

const centre = (t: EditTile): Pt => [t.x + t.width / 2, t.y + t.height / 2]

/** What a finished step dropped on a tray: the tiles made or moved in it
 * that may hang there and do not yet, with the tray the first is on. */
export function droppedOnTray(
  before: readonly EditTile[],
  after: readonly EditTile[],
  trays: readonly (Parameters<typeof nearestTray>[0][number] & {
    name: string
  })[]
): MountOffer | null {
  if (before === after || !trays.length) return null
  const was = new Map(before.map((t) => [t.id, t]))
  const hits = after.flatMap((t) => {
    const b = was.get(t.id)
    if ((b && b.x === t.x && b.y === t.y) || t.mount === "tray") return []
    // Mounted another way in this very step: that was the choice.
    if (!canMount(t) || (b && b.mount !== t.mount)) return []
    const on = nearestTray(trays, centre(t), TRAY_DROP_CELLS)
    return on ? [{ id: t.id, tray: on.tray }] : []
  })
  if (!hits.length) return null
  const tray = hits[0].tray
  return {
    tileIds: hits.filter((h) => h.tray.id === tray.id).map((h) => h.id),
    tray: { id: tray.id, name: tray.name },
  }
}

/** Tiles on a tray that a step moved, put back on a tray's line: another
 * tray they were dropped on, else their own. */
export function reseated(
  before: readonly EditTile[],
  after: readonly EditTile[],
  trays: readonly Parameters<typeof nearestTray>[0][number][],
  plan: Pick<FloorPlan, "grid_width" | "grid_height" | "layout_mode">
): Map<string, EditTile> {
  const out = new Map<string, EditTile>()
  if (before === after) return out
  const was = new Map(before.map((t) => [t.id, t]))
  for (const t of after) {
    const b = was.get(t.id)
    if (t.mount !== "tray" || !b || (b.x === t.x && b.y === t.y)) continue
    const c = centre(t)
    const tray =
      nearestTray(trays, c, TRAY_DROP_CELLS)?.tray ??
      trays.find((x) => x.id === t.mount_tray)
    const on = tray && nearestOn(tray.points, c)
    if (!tray || !on) continue
    const near = plan.layout_mode === "free" ? 1e-3 : 0.75
    const to = on.d > near ? centredAt(t, on.at, plan) : { x: t.x, y: t.y }
    if (tray.id !== t.mount_tray || to.x !== t.x || to.y !== t.y)
      out.set(t.id, { ...t, ...to, mount_tray: tray.id })
  }
  return out
}

/**
 * Watches the draft for a finished step - a drop, or a drag once the
 * pointer lifts - that put devices on a cable tray: offers to mount them
 * there, and keeps the ones that hang on a tray on its line. Any later
 * step takes the offer away.
 */
export function useMountOffer({
  draft,
  plan,
  enabled,
}: {
  draft: PlanDraftApi<EditTile, PlanShape, StructShape>
  plan: FloorPlan | undefined
  enabled: boolean
}) {
  const [offer, setOffer] = useState<MountOffer | null>(null)
  const seen = useRef(-1)
  useEffect(() => {
    if (!enabled || !plan) {
      setOffer(null)
      return
    }
    if (draft.gesturing || seen.current === draft.rev) return
    seen.current = draft.rev
    if (draft.last === "amend") return
    const before = draft.last === "do" ? draft.before : undefined
    if (!before) {
      setOffer(null)
      return
    }
    const { trays } = structureLists(draft.structure)
    setOffer(droppedOnTray(before.tiles, draft.tiles, trays))
    const seat = reseated(before.tiles, draft.tiles, trays, plan)
    if (seat.size)
      draft.amend(
        (d) => ({ ...d, tiles: d.tiles.map((t) => seat.get(t.id) ?? t) }),
        draft.rev
      )
  }, [
    enabled,
    plan,
    draft.rev,
    draft.gesturing,
    draft.last,
    draft.before,
    draft.tiles,
    draft.structure,
  ])
  const dismiss = useCallback(() => setOffer(null), [])
  return { offer, dismiss }
}
