import { MousePointer2, Move, Rotate3d } from "lucide-react"

import { BarButton, BarTip, BarToggle } from "@/components/map-toolbar"
import {
  setCameraMode,
  setDragMoves,
  useCameraMode,
  useDragMoves,
} from "@/lib/camera-mode"
import type { CameraMode } from "@/lib/camera-mode"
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

/**
 * Select | Look around for a 3D view's toolbar: what the mouse does. Shared
 * by every 3D view and kept in this browser. Who had chosen Pan before it
 * became a drag with the right button keeps a button for it.
 */
export function CameraModeToggle({
  className,
  tipSide,
}: {
  className?: string
  tipSide?: "top" | "right" | "bottom" | "left"
}) {
  const mode = useCameraMode()
  const dragMoves = useDragMoves()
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
              aria-pressed={mode === m.value}
              className={cn(
                "h-6.5",
                mode === m.value ? "bg-muted" : "text-muted-foreground"
              )}
              onClick={() => setCameraMode(m.value)}
            >
              {m.icon}
              {m.label}
            </BarButton>
          </BarTip>
        ))}
      </div>
    </div>
  )
}
