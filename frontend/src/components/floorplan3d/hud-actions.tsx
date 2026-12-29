import { BarButton, BarTip } from "@/components/map-toolbar"

/** What the room can do with the object selected in it, as a button each.
 * Only what is given is offered. */
export interface HudActionsProps {
  focused: boolean
  onToggleFocus: () => void
  /** The object's own one: a rack's other side, a cabinet's door. */
  second?: { label: string; onClick: () => void }
  onIsolateRow?: () => void
  /** Present only when it stands in a zone (the smallest wins). */
  onIsolateZone?: () => void
}

/** The buttons of a room card, or of the detail panel in its place. */
export function HudActions({
  focused,
  onToggleFocus,
  second,
  onIsolateRow,
  onIsolateZone,
}: HudActionsProps) {
  return (
    <div className="grid grid-cols-2 gap-1.5 [&>*:last-child:nth-child(odd)]:col-span-2">
      <BarTip tip="Focus" shortcut="F">
        <BarButton
          variant={focused ? "default" : "outline"}
          onClick={onToggleFocus}
        >
          Focus
        </BarButton>
      </BarTip>
      {second && <BarButton onClick={second.onClick}>{second.label}</BarButton>}
      {onIsolateRow && (
        <BarButton onClick={onIsolateRow}>Isolate row</BarButton>
      )}
      {onIsolateZone && (
        <BarButton onClick={onIsolateZone}>Isolate zone</BarButton>
      )}
    </div>
  )
}
