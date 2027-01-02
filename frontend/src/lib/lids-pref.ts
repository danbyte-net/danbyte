import { useEffect, useRef, useSyncExternalStore } from "react"

import type { CableWaysMode } from "@/lib/cable-ways-pref"
import { isEditableTarget } from "@/components/floorplan3d/escape"

/**
 * Whether THIS viewer sees the lids of the cable managers in the 3D views
 * (Display → Lids, or L; docs/dcim/racks/cables.md#lid). Null until chosen:
 * they are off while the view shows cables. A per-browser choice.
 */
export const LIDS_KEY = "danbyte.lids.shown"
const listeners = new Set<() => void>()

function read(): boolean | null {
  try {
    const v = window.localStorage.getItem(LIDS_KEY)
    return v === "on" ? true : v === "off" ? false : null
  } catch {
    return null
  }
}

let memo: boolean | null | undefined
function snapshot(): boolean | null {
  if (memo === undefined) memo = read()
  return memo
}

export function setLidsShown(shown: boolean | null): void {
  try {
    if (shown == null) window.localStorage.removeItem(LIDS_KEY)
    else window.localStorage.setItem(LIDS_KEY, shown ? "on" : "off")
  } catch {
    // Storage blocked - listeners still get the in-memory change below.
  }
  memo = shown
  for (const l of listeners) l()
}

function subscribe(l: () => void) {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}

/** What the viewer chose; null: nothing yet. */
export function useLidsChoice(): boolean | null {
  return useSyncExternalStore(subscribe, snapshot, () => null)
}

/** Whether a view that shows its cables as `cables` has the lids on. */
export function useLidsShown(cables: CableWaysMode): boolean {
  return useLidsChoice() ?? cables === "hide"
}

/** A plain letter key while nothing is typed in and `active` says the view
 * has the keys. */
export function useViewKey(
  letter: string,
  act: () => void,
  active: () => boolean = () => true
): void {
  const now = useRef({ act, active })
  useEffect(() => {
    now.current = { act, active }
  })
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.repeat) return
      if (e.key.toLowerCase() !== letter || e.defaultPrevented) return
      if (isEditableTarget(e.target) || !now.current.active()) return
      e.preventDefault()
      now.current.act()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [letter])
}
