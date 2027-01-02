import { createFileRoute } from "@tanstack/react-router"

import { FloorPlanEditor } from "@/components/floorplan/floor-plan-editor"
import { MOUNT_LABEL } from "@/components/floorplan/mounting"
import type { FloorTileMount } from "@/lib/api"
import type { FloorPlanSearch } from "@/components/floorplan/floor-plan-editor"

export const Route = createFileRoute("/floorplans/$id")({
  component: FloorPlanPage,
  // ?trace=<cableId> - arrive with a cable's route highlighted + fitted,
  // without entering Cables mode. ?viz=3d - open straight into the 3D room.
  // (Named `viz`, not `view` - the monitoring route owns `view` in the
  // router-wide search union and a second meaning breaks its reducer types.)
  validateSearch: (s: Record<string, unknown>): FloorPlanSearch => ({
    ...(typeof s.trace === "string" ? { trace: s.trace } : {}),
    ...(s.viz === "3d" ? { viz: "3d" as const } : {}),
    // ?tile=<id> - arrive zoomed onto one tile ("Show on floor plan").
    ...(typeof s.tile === "string" ? { tile: s.tile } : {}),
    // &device=<id> - the device in that tile's rack or cabinet to show.
    ...(typeof s.device === "string" ? { device: s.device } : {}),
    // ?area=<id> - arrive with a room / area opened ("Open in floor plan").
    ...(typeof s.area === "string" ? { area: s.area } : {}),
    // ?tray=<id> - arrive with a cable tray chosen ("Show on plan").
    ...(typeof s.tray === "string" ? { tray: s.tray } : {}),
    // ?place=<deviceId>&mounting=<way> - a device sent from its form, to place.
    ...(typeof s.place === "string" ? { place: s.place } : {}),
    ...(typeof s.mounting === "string" && Object.hasOwn(MOUNT_LABEL, s.mounting)
      ? { mounting: s.mounting as FloorTileMount }
      : {}),
    // ?lanes=<trayId> - a tray's lanes opened over the plan.
    ...(typeof s.lanes === "string" ? { lanes: s.lanes } : {}),
    // ?pf=<filter> - the plan's filter (plan-filter.ts), shareable.
    ...(s.pf && typeof s.pf === "object" && !Array.isArray(s.pf)
      ? { pf: s.pf as Record<string, unknown> }
      : {}),
  }),
})

/** One floor plan - the editor lives in components/floorplan/. Switching
 * floors keeps it mounted; it resets its own state per plan. */
function FloorPlanPage() {
  const { id } = Route.useParams()
  const search = Route.useSearch()
  return <FloorPlanEditor id={id} search={search} />
}
