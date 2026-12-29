import { X } from "lucide-react"

import { useCameraMode, useDragMoves } from "@/lib/camera-mode"

import { useWalk } from "./walk-store"

const WALK_HINT =
  "W A S D walk · Shift runs · C crouches · Scroll zooms · Click selects · Esc leaves"

/** The room's one line on what the mouse does in the mode that is on. */
export function ViewHint({ onDismiss }: { onDismiss: () => void }) {
  const mode = useCameraMode()
  const dragMoves = useDragMoves()
  const { on: walking } = useWalk()
  const text = walking
    ? WALK_HINT
    : [
        mode === "look" ? "Click sets the centre" : "Click selects",
        dragMoves ? "Drag moves" : "Drag turns",
        dragMoves ? null : "Right-drag moves",
        "Scroll zooms",
      ]
        .filter(Boolean)
        .join(" · ")
  return (
    <div className="absolute right-3 bottom-3 flex items-center gap-2 rounded-md border border-border bg-popover/90 px-2.5 py-1.5 text-[11px] whitespace-nowrap text-muted-foreground shadow backdrop-blur group-has-[[data-map-panel]]/plan:right-[21.5rem]">
      {text}
      <button
        onClick={onDismiss}
        aria-label="Dismiss"
        className="hover:text-foreground"
      >
        <X className="h-3 w-3" />
      </button>
    </div>
  )
}
