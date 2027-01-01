import type {
  CabinetSizes,
  FloorPlanLiveState,
  FloorTileCabinetState,
} from "@/lib/api"

// A floor plan tile linked to a DIN-rail cabinet (#277): what the plan reads
// off the cabinet - its box, its live state.

/** A cabinet's box in mm as the floor plan reads it: its outer size, or what
 * the server draws in its place - the plate plus 50 mm, 200 mm deep. */
export function cabinetOuterMm(c: CabinetSizes): {
  width: number
  height: number
  depth: number
} {
  return {
    width: c.outer_width_mm ?? c.inner_width_mm + 50,
    height: c.outer_height_mm ?? c.inner_height_mm + 50,
    depth: c.outer_depth_mm ?? 200,
  }
}

/** A tile's live state when it is a cabinet's. */
export function cabinetState(
  live: FloorPlanLiveState["tiles"][string] | undefined
): FloorTileCabinetState | null {
  return live?.kind === "cabinet" ? live : null
}
