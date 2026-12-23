import { useCallback, useLayoutEffect, useRef } from "react"

/** What the names in a table may take, from roomy to tight. */
const STEPS = [
  { name: "18rem", check: "12rem" },
  { name: "14rem", check: "9rem" },
  { name: "11rem", check: "7rem" },
  { name: "9rem", check: "6rem" },
  { name: "7.5rem", check: "5rem", tight: true },
  { name: "6rem", check: "4rem", tight: true },
  { name: "5rem", check: "3.25rem", tight: true },
]

/** Whether the box's table is wider than something it is in. */
function runsOver(box: HTMLElement) {
  let el = box.querySelector("table")?.parentElement
  for (; el && box.contains(el); el = el.parentElement)
    if (el.scrollWidth > el.clientWidth + 1) return true
  return false
}

/**
 * Keep a table from scrolling sideways: its names (`--fit-name`) and badges
 * (`--fit-check`) get narrower until every column fits. Measured, not guessed
 * from the window: the menu, the columns on show and the rows all count. When
 * the last step is not enough (long IPv6 addresses) it scrolls after all.
 */
export function useFitTable(rows: unknown) {
  const box = useRef<HTMLDivElement | null>(null)
  const stop = useRef<(() => void) | null>(null)
  const fit = useCallback(() => {
    const el = box.current
    if (!el) return
    for (const step of STEPS) {
      el.style.setProperty("--fit-name", step.name)
      el.style.setProperty("--fit-check", step.check)
      el.toggleAttribute("data-tight", !!step.tight)
      if (!runsOver(el)) return
    }
  }, [])
  useLayoutEffect(fit, [fit, rows])
  return useCallback(
    (el: HTMLDivElement | null) => {
      stop.current?.()
      stop.current = null
      box.current = el
      if (!el || typeof ResizeObserver === "undefined") return
      let width = 0
      const sizes = new ResizeObserver(([entry]) => {
        // Only its width: making names narrower changes the height.
        if (entry.contentRect.width === width) return
        width = entry.contentRect.width
        fit()
      })
      sizes.observe(el)
      // A column switched on or off.
      const columns = new MutationObserver(fit)
      const head = el.querySelector("thead tr")
      if (head) columns.observe(head, { childList: true })
      stop.current = () => {
        sizes.disconnect()
        columns.disconnect()
      }
    },
    [fit]
  )
}
