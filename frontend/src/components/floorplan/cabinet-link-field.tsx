import type { FloorPlanTile } from "@/lib/api"
import { CabinetPicker } from "@/components/cabinet-picker"

/** The tile inspector's link to a DIN-rail cabinet: the cabinet picker,
 * limited to the plan's site. */
export function CabinetLinkField({
  tile,
  siteId,
  onPick,
}: {
  tile: FloorPlanTile
  /** The plan's site - a cabinet elsewhere cannot stand on this floor. */
  siteId?: string | null
  onPick: (id: string | null) => void
}) {
  return (
    <CabinetPicker
      label="Cabinet"
      value={tile.linked?.kind === "cabinet" ? tile.linked.id : null}
      siteId={siteId}
      onChange={onPick}
    />
  )
}
