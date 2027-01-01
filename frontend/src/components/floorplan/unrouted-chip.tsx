import { useState } from "react"
import { Route } from "lucide-react"

import { HiddenChip } from "@/components/hidden-chip"
import type { FloorPlanCablePath } from "@/lib/api"

/** The corner's places, from the bottom up. */
export const CHIP_ROW = [undefined, "bottom-14", "bottom-25"] as const

/** The cables from one tile to another with no stored route: what the plan
 * draws for them is a guess, and none of it is in a tray by record. Cables
 * inside one rack or cabinet need no route here. */
export function unroutedCount(
  cables: readonly Pick<FloorPlanCablePath, "a_tiles" | "b_tiles" | "path">[]
): number {
  return cables.filter((c) => {
    const [a, b] = [c.a_tiles.at(0), c.b_tiles.at(0)]
    return a && b && a !== b && !c.path
  }).length
}

const KEY = "danbyte.floorplan.unrouted-closed:"

function wasClosed(planId: string): boolean {
  try {
    return sessionStorage.getItem(KEY + planId) === "1"
  } catch {
    return false
  }
}

/** "19 cables without a route", in the corner while the cables are drawn.
 * Closed, it stays away until the browser tab is. */
export function UnroutedChip({
  planId,
  cables,
  onDocument,
  raised = 0,
}: {
  planId: string
  cables: readonly FloorPlanCablePath[]
  /** Opens Document routes; absent for who may not route them. */
  onDocument?: () => void
  /** How many other chips have the corner: over them. */
  raised?: 0 | 1 | 2
}) {
  const [closed, setClosed] = useState<string | null>(null)
  const count = unroutedCount(cables)
  if (!count || closed === planId || wasClosed(planId)) return null
  return (
    <HiddenChip
      count={count}
      noun={`${count === 1 ? "cable" : "cables"} without a route`}
      icon={<Route className="size-3.5 text-muted-foreground" />}
      action="Document routes…"
      onShowAll={onDocument}
      onClose={() => {
        setClosed(planId)
        try {
          sessionStorage.setItem(KEY + planId, "1")
        } catch {
          // Storage blocked: closed until the page is left.
        }
      }}
      className={CHIP_ROW[raised]}
    />
  )
}
