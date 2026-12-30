import { RotateCcw } from "lucide-react"

import { CameraModeToggle } from "@/components/camera-mode-toggle"
import { BarButton } from "@/components/map-toolbar"
import { cn } from "@/lib/utils"

/**
 * The buttons over a 3D view on an object's page, in its top right corner as
 * the room has them: what the mouse does, and Reset view at the end - an icon
 * that opens to its name when pointed at. Lay it in the `relative` box that
 * holds the canvas. In a narrow view the modes are icons only.
 */
export function ViewButtons({
  onReset,
  besideBar = false,
}: {
  onReset?: () => void
  /** The view's own bar is right above the box and ends on the left: with
   * room for both, the buttons go up beside it. */
  besideBar?: boolean
}) {
  return (
    <div
      data-part="view-buttons"
      className={cn(
        "@container/view pointer-events-none absolute z-10",
        besideBar ? "inset-x-0 top-0" : "inset-x-3 top-3"
      )}
    >
      <div
        className={cn(
          "flex items-center justify-end gap-1.5 *:pointer-events-auto",
          // The bar's height and the gap under it.
          besideBar && "@[56rem]/view:-translate-y-[42px]"
        )}
      >
        <CameraModeToggle className="bg-popover/95" tipSide="bottom" />
        {onReset && (
          <BarButton
            className="group/reset gap-0 bg-popover px-1.5 hover:bg-muted dark:bg-popover dark:hover:bg-muted"
            onClick={onReset}
          >
            <RotateCcw />
            <span className="grid grid-cols-[0fr] transition-[grid-template-columns] duration-150 group-hover/reset:grid-cols-[1fr] group-focus-visible/reset:grid-cols-[1fr] motion-reduce:transition-none">
              <span className="overflow-hidden">
                <span className="pr-0.5 pl-1.5 whitespace-nowrap">
                  Reset view
                </span>
              </span>
            </span>
          </BarButton>
        )}
      </div>
    </div>
  )
}
