import { BarButton, BarTip, BarToggle } from "@/components/map-toolbar"
import { RACKS_MAX } from "@/components/floorplan3d/connected-racks"
import { setConnectedRacksShown } from "@/lib/connected-racks-pref"

/** **Connected racks** on the bar of a rack's 3D view: the racks it has
 * cables to, beside it; and the button for more of them. */
export function ConnectedRacksToggle({
  on,
  none,
  more,
  capped,
  onMore,
}: {
  on: boolean
  /** Why there is nothing to show, or null. */
  none: string | null
  more: number
  capped: boolean
  onMore: () => void
}) {
  return (
    <>
      <BarTip tip={none ?? "Show the racks this one has cables to"}>
        {/* A disabled button takes no hover: the span keeps the tip. */}
        <span className="inline-flex rounded-md" tabIndex={none ? 0 : -1}>
          <BarToggle
            pressed={on}
            disabled={!!none}
            onClick={() => setConnectedRacksShown(!on)}
          >
            Connected racks
          </BarToggle>
        </span>
      </BarTip>
      {more > 0 && <BarButton onClick={onMore}>Show {more} more</BarButton>}
      {capped && (
        <span className="text-xs whitespace-nowrap text-muted-foreground">
          First {RACKS_MAX} racks
        </span>
      )}
    </>
  )
}
