import { useEffect, useRef, useState } from "react"
import type { KeyboardEvent, PointerEvent } from "react"

import {
  COLUMN_WIDTH_STEP,
  MAX_COLUMN_WIDTH,
  MIN_COLUMN_WIDTH,
  clampWidth,
  startWidthDrag,
} from "@/lib/column-widths"
import type { WidthDrag } from "@/lib/column-widths"
import { cn } from "@/lib/utils"

/** A click moves the pointer a little; only more than this is a drag. */
const DRAG_FROM = 3

/** The right edge of a DataTable column header: drag it to change the
 * column's width, double-click it for the automatic width.
 *
 * With the keyboard, Left and Right change the width, Enter or Delete puts it
 * back, and Up and Down go to the edge of the column before or after. Only one
 * edge of a table is a tab stop (`tabStop`), so a wide table does not put a
 * dozen of them in front of its rows. */
export function ColumnResizeHandle({
  label,
  width,
  tabStop,
  onDragging,
  onResize,
}: {
  /** The column's name. */
  label: string
  /** The width set for it; none while it is automatic. */
  width?: number
  tabStop: boolean
  onDragging: (on: boolean) => void
  /** The width to keep, or null for automatic. */
  onResize: (width: number | null) => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  const from = useRef<number | null>(null)
  const drag = useRef<WidthDrag | null>(null)
  // An automatic width is only known by measuring: done when the edge is
  // focused, which is when it is read out.
  const [measured, setMeasured] = useState<number>()

  const head = () => ref.current!.closest("th")!
  const measure = () => Math.round(head().getBoundingClientRect().width)

  /** Ends a drag, if there is one; the width it reached. */
  const stop = (): number | null => {
    from.current = null
    const d = drag.current
    if (!d) return null
    drag.current = null
    ref.current?.removeAttribute("data-dragging")
    const reached = d.end()
    onDragging(false)
    return reached
  }
  const stopRef = useRef(stop)
  stopRef.current = stop
  useEffect(() => () => void stopRef.current(), [])

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return
    // Keeps the drag, and its cursor, wherever the pointer goes.
    if ("setPointerCapture" in e.currentTarget)
      e.currentTarget.setPointerCapture(e.pointerId)
    from.current = e.clientX
  }
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    if (from.current === null) return
    const dx = e.clientX - from.current
    if (!drag.current) {
      if (Math.abs(dx) < DRAG_FROM) return
      onDragging(true)
      e.currentTarget.setAttribute("data-dragging", "")
      drag.current = startWidthDrag(head())
    }
    drag.current.move(dx)
  }
  const onPointerUp = () => {
    const reached = stop()
    if (reached !== null) onResize(reached)
  }

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key]
    const next = { ArrowUp: -1, ArrowDown: 1 }[e.key]
    if (step)
      onResize(clampWidth((width ?? measure()) + step * COLUMN_WIDTH_STEP))
    else if (next) {
      const all = [
        ...head().parentElement!.querySelectorAll<HTMLElement>(
          "[data-slot=column-resize]"
        ),
      ]
      all[all.indexOf(ref.current!) + next]?.focus()
    } else if (e.key === "Enter" || e.key === "Delete") onResize(null)
    else return
    e.preventDefault()
  }

  return (
    <div
      ref={ref}
      data-slot="column-resize"
      role="separator"
      aria-orientation="vertical"
      aria-label={`Width of ${label}`}
      aria-description="Left and Right change the width. Enter makes it automatic. Up and Down go to another column."
      aria-valuemin={MIN_COLUMN_WIDTH}
      aria-valuemax={MAX_COLUMN_WIDTH}
      aria-valuenow={width ?? measured}
      aria-valuetext={
        width ? `${width} pixels` : measured ? "Automatic" : undefined
      }
      tabIndex={tabStop ? 0 : -1}
      onFocus={() => setMeasured(measure())}
      onKeyDown={onKeyDown}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={() => stop()}
      // Without this the drag would select the text it passes over.
      onMouseDown={(e) => e.preventDefault()}
      onDoubleClick={() => onResize(null)}
      className={cn(
        "absolute inset-y-0 right-0 z-10 w-2 cursor-col-resize touch-none outline-none select-none print:hidden",
        "after:absolute after:inset-y-0 after:right-0 after:w-px",
        "hover:after:bg-border focus-visible:after:w-0.5 focus-visible:after:bg-ring",
        "data-dragging:after:w-0.5 data-dragging:after:bg-ring"
      )}
    />
  )
}
