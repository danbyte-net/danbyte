import { useEffect, useRef } from "react"

import type { ViewControl } from "./view-control"

/**
 * The Escape key in the 3D views: one ladder for all of them.
 *
 * 0. What holds the view (`ViewControl.letGo`): a drag on a handle is given
 *    up, looking through a camera ends. Nothing else happens.
 * 1. An open menu, list or dialog has it first (`layerOpen`), and so has a
 *    cable being connected (`first`).
 * 2. Everything marked is let go in one press: selection, cable, tray, area,
 *    wall. The camera stays where it is.
 * 3. The next press ends what the view is narrowed to: Focus or an isolated
 *    row.
 *
 * It is read before the page's other keys and wherever the focus is, a
 * search field included, so it can't be lost on the way.
 */

const EDITABLE = 'input, textarea, select, [contenteditable="true"]'

/** Whether the keyboard belongs to this element: a key there is typing. */
export const isEditableTarget = (t: EventTarget | null): t is HTMLElement =>
  t instanceof Element && t.closest(EDITABLE) !== null

/**
 * An open menu, list or dialog, which closes on Escape itself. Not a
 * tooltip, and not a card that belongs to what is selected
 * (`data-selection-card`): those go together with it.
 */
export function layerOpen(): boolean {
  const open = document.querySelectorAll(
    '[role="dialog"][data-state="open"], [role="alertdialog"][data-state="open"], [role="menu"][data-state="open"], [role="listbox"][data-state="open"], [data-slot="popover-content"][data-state="open"]'
  )
  return Array.from(open).some((el) => !el.closest("[data-selection-card]"))
}

export interface EscapeSteps {
  /** A step of its own that comes before the rest (a cable being connected):
   * true when it took the key. */
  first?: () => boolean
  /** Lets go of everything marked: true when something was. */
  clear: () => boolean
  /** Ends Focus or isolation: true when there was one. */
  widen?: () => boolean
}

/** What one press of Escape does. */
export function escapeStep(
  steps: EscapeSteps
): "first" | "clear" | "widen" | null {
  if (steps.first?.()) return "first"
  if (steps.clear()) return "clear"
  if (steps.widen?.()) return "widen"
  return null
}

/** The ladder for one view, from a listener on the window. With `view`, its
 * menu offers Deselect while something is `marked`. */
export function useEscapeLadder(
  steps: EscapeSteps,
  view?: ViewControl,
  marked = false
): void {
  const live = useRef(steps)
  live.current = steps
  if (view) view.deselect = marked ? () => void live.current.clear() : null
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.isComposing) return
      if (view?.letGo) {
        // Its own press: neither the page nor an open card sees it.
        e.preventDefault()
        e.stopImmediatePropagation()
        view.letGo()
        return
      }
      if (layerOpen()) return
      if (isEditableTarget(e.target)) {
        // A search field is left, unless its list is open: that closes first.
        // Any other field is its form's business.
        if (!e.target.matches('[role="combobox"], [type="search"]')) return
        if (e.target.getAttribute("aria-expanded") === "true") return
        e.target.blur()
      }
      if (e.defaultPrevented) {
        // Another part of the same view let go of something with this press.
        live.current.clear()
        return
      }
      // Told to the page's own Escape, which may have one more step (leaving
      // Edit) that this press is not for.
      if (escapeStep(live.current)) e.preventDefault()
    }
    window.addEventListener("keydown", onKey, true)
    return () => window.removeEventListener("keydown", onKey, true)
  }, [view])
}
