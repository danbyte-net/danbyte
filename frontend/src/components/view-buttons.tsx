import { RotateCcw } from "lucide-react"

import { CameraModeToggle } from "@/components/camera-mode-toggle"
import { BarButton, BarTip } from "@/components/map-toolbar"

/**
 * The buttons over a 3D view on an object's page, in its top right corner as
 * the room has them: what the mouse does, and Reset view under it. Lay it in
 * the `relative` box that holds the canvas. In a narrow view the modes are
 * icons only.
 */
export function ViewButtons({
  onReset,
  resetKey,
}: {
  onReset?: () => void
  /** The key that does the same while the pointer is over the view. */
  resetKey?: string
}) {
  return (
    <div
      data-part="view-buttons"
      className="@container/view pointer-events-none absolute inset-x-3 top-3 z-10 flex flex-col items-end gap-2 *:pointer-events-auto"
    >
      <CameraModeToggle className="bg-popover/95" tipSide="bottom" />
      {onReset && (
        <BarTip tip="Back to the first view" shortcut={resetKey} side="left">
          <BarButton
            className="bg-popover/95 dark:bg-popover/95"
            onClick={onReset}
          >
            <RotateCcw />
            Reset view
          </BarButton>
        </BarTip>
      )}
    </div>
  )
}
