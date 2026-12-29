import { Footprints, MousePointer2, Move, Rotate3d } from "lucide-react"

import { BarButton, BarTip, BarToggle } from "@/components/map-toolbar"
import {
  setCameraMode,
  setDragMoves,
  useCameraMode,
  useDragMoves,
} from "@/lib/camera-mode"
import type { CameraMode } from "@/lib/camera-mode"
import { useWalk } from "@/components/floorplan3d/walk-store"
import { cn } from "@/lib/utils"

const MODES: readonly {
  value: CameraMode
  label: string
  tip: string
  shortcut: string
  icon: React.ReactNode
}[] = [
  {
    value: "select",
    label: "Select",
    tip: "Click selects, drag turns",
    shortcut: "1",
    icon: <MousePointer2 />,
  },
  {
    value: "look",
    label: "Look around",
    tip: "Click sets the centre to turn around",
    shortcut: "2",
    icon: <Rotate3d />,
  },
]

/** Read out only, in a narrow view (view-buttons). */
const LABEL = "@max-[34rem]/view:sr-only"

/**
 * Select | Look around | Walk for a 3D view's toolbar: what the mouse does. Shared
 * by every 3D view and kept in this browser. Who had chosen Pan before it
 * became a drag with the right button keeps a button for it.
 */
export function CameraModeToggle({
  className,
  tipSide,
  walk,
}: {
  className?: string
  /** Walking in this view; left out where there is no room to walk in. */
  walk?: { start: () => void; stop: () => void }
  tipSide?: "top" | "right" | "bottom" | "left"
}) {
  const mode = useCameraMode()
  const dragMoves = useDragMoves()
  const walking = useWalk().on && !!walk
  const on = (m: CameraMode) => !walking && mode === m
  return (
    <div className="flex items-center gap-1">
      {dragMoves !== null && (
        <BarTip tip="Drag moves the view" side={tipSide}>
          <BarToggle
            pressed={dragMoves}
            className={className}
            onClick={() => setDragMoves(!dragMoves)}
          >
            <Move />
            Pan
          </BarToggle>
        </BarTip>
      )}
      <div
        role="group"
        aria-label="What the mouse does"
        className={cn(
          "flex h-7 items-center rounded-md border border-border",
          className
        )}
      >
        {MODES.map((m) => (
          <BarTip
            key={m.value}
            tip={m.tip}
            shortcut={m.shortcut}
            side={tipSide}
          >
            <BarButton
              variant="ghost"
              aria-pressed={on(m.value)}
              className={cn(
                "h-6.5",
                on(m.value) ? "bg-muted" : "text-muted-foreground"
              )}
              onClick={() => {
                walk?.stop()
                setCameraMode(m.value)
              }}
            >
              {m.icon}
              <span className={LABEL}>{m.label}</span>
            </BarButton>
          </BarTip>
        ))}
        <BarTip
          tip={walk ? "Walk through the room" : "Only in a room"}
          shortcut={walk && "3"}
          side={tipSide}
        >
          <BarButton
            variant="ghost"
            aria-pressed={walking}
            // Not `disabled`: its tooltip says why.
            aria-disabled={!walk}
            className={cn(
              "h-6.5",
              walking ? "bg-muted" : "text-muted-foreground",
              !walk && "cursor-default opacity-50 hover:bg-transparent"
            )}
            onClick={(e) => {
              // The keys are the room's now, not the button's.
              e.currentTarget.blur()
              if (walking) walk.stop()
              else walk?.start()
            }}
          >
            <Footprints />
            <span className={LABEL}>Walk</span>
          </BarButton>
        </BarTip>
      </div>
    </div>
  )
}
