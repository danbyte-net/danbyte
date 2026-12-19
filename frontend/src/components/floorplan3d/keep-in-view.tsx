import { useEffect, useRef } from "react"
import type { ReactNode } from "react"

/** The canvas edge a card keeps clear of, in CSS pixels. */
const MARGIN_PX = 8

/** How far to move a box so it lies inside `bounds` (less the margin):
 * pushed in from whichever edge it crosses, the left/top edge winning
 * when it is bigger than the bounds. */
export function shiftIntoView(
  box: { left: number; top: number; right: number; bottom: number },
  bounds: { left: number; top: number; right: number; bottom: number },
  margin = MARGIN_PX
): { x: number; y: number } {
  const axis = (lo: number, hi: number, min: number, max: number) => {
    if (lo < min + margin) return min + margin - lo
    if (hi > max - margin) return Math.max(max - margin - hi, min + margin - lo)
    return 0
  }
  return {
    x: axis(box.left, box.right, bounds.left, bounds.right),
    y: axis(box.top, box.bottom, bounds.top, bounds.bottom),
  }
}

/** The canvas a drei `<Html>` card belongs to: `<Html>` mounts its card
 * next to the canvas, so the nearest ancestor holding one has it. */
function canvasOf(el: HTMLElement): HTMLCanvasElement | null {
  for (let p = el.parentElement; p; p = p.parentElement) {
    const c = p.querySelector(":scope > canvas")
    if (c instanceof HTMLCanvasElement) return c
  }
  return null
}

/** Wraps a drei `<Html>` card so it stays inside the canvas: each animation
 * frame it measures the card where `<Html>` put it and moves it back in from
 * any edge it crosses (a port hovered at the panel's right end).
 *
 * `<Html>` renders its children in a React root of their own, outside the
 * canvas, so this uses no react-three-fiber hooks - they throw there. It
 * only moves a DOM element, so it needs no redraw of the scene either. */
export function KeepInView({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const shift = { x: 0, y: 0 }
    let frame = 0
    const step = () => {
      frame = requestAnimationFrame(step)
      const el = ref.current
      if (!el) return
      const r = el.getBoundingClientRect()
      if (!r.width) return
      const canvas = canvasOf(el)
      if (!canvas) return
      // Where the card would be without the current shift.
      const box = {
        left: r.left - shift.x,
        right: r.right - shift.x,
        top: r.top - shift.y,
        bottom: r.bottom - shift.y,
      }
      const next = shiftIntoView(box, canvas.getBoundingClientRect())
      if (next.x === shift.x && next.y === shift.y) return
      shift.x = next.x
      shift.y = next.y
      el.style.transform = `translate(${next.x}px, ${next.y}px)`
    }
    frame = requestAnimationFrame(step)
    return () => cancelAnimationFrame(frame)
  }, [])
  return (
    <div ref={ref} style={{ width: "max-content" }}>
      {children}
    </div>
  )
}
