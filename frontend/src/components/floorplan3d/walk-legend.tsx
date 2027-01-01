import { SectionLabel } from "@/components/map-panel"
import { Kbd } from "@/components/ui/kbd"

/** Every control of Walk, in the order one needs them. */
export const WALK_CONTROLS: readonly { keys: string[]; does: string }[] = [
  { keys: ["Mouse"], does: "Look around" },
  { keys: ["W", "A", "S", "D"], does: "Move" },
  { keys: ["Shift"], does: "Run" },
  { keys: ["C"], does: "Crouch" },
  { keys: ["PgUp", "PgDn"], does: "Eyes up, down" },
  { keys: ["Scroll"], does: "Zoom" },
  { keys: ["Middle-click"], does: "Zoom back to 1x" },
  { keys: ["Click", "E"], does: "Select" },
  { keys: ["Right-click"], does: "Free the mouse, or go on" },
  { keys: ["K"], does: "Cables on, off" },
  { keys: ["H"], does: "This list on, off" },
  { keys: ["Esc"], does: "Leave" },
]

/** The controls of Walk, as rows of the room's legend. */
export function WalkControls() {
  return (
    <div className="grid gap-1.5">
      <SectionLabel>Walk</SectionLabel>
      <dl className="grid grid-cols-[auto_1fr] items-center gap-x-3 gap-y-1 text-xs whitespace-nowrap">
        {WALK_CONTROLS.map((c) => (
          <div key={c.does} className="contents">
            <dt className="flex gap-0.5">
              {c.keys.map((k) => (
                <Kbd key={k}>{k}</Kbd>
              ))}
            </dt>
            <dd className="text-muted-foreground">{c.does}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}
