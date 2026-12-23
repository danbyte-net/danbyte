import { useSyncExternalStore } from "react"

// The side panel menu's own state, per browser: whether the pages are folded
// away, and the sections kept open together in them. Written only by a click,
// so the panel is always as it was left.

const KEY = "danbyte-side-panel"

export interface SidePanelState {
  folded: boolean
  /** Section ids that stay when another section is picked. */
  kept: string[]
}

const START: SidePanelState = { folded: false, kept: [] }

function read(): SidePanelState {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(KEY) ?? "null")
    if (!v || typeof v !== "object") return START
    const { folded, kept } = v as Record<string, unknown>
    return {
      folded: folded === true,
      kept: Array.isArray(kept)
        ? kept.filter((k): k is string => typeof k === "string")
        : [],
    }
  } catch {
    return START
  }
}

let state: SidePanelState | undefined
const current = () => (state ??= read())
const listeners = new Set<() => void>()

function subscribe(fn: () => void) {
  listeners.add(fn)
  return () => {
    listeners.delete(fn)
  }
}

export function setSidePanel(patch: Partial<SidePanelState>) {
  state = { ...current(), ...patch }
  try {
    localStorage.setItem(KEY, JSON.stringify(state))
  } catch {
    /* storage blocked: it still holds until a reload */
  }
  listeners.forEach((l) => l())
}

/** Tests only: read the store again, as a reload would. */
export function forgetSidePanel() {
  state = undefined
  listeners.forEach((l) => l())
}

export function useSidePanel(): SidePanelState {
  return useSyncExternalStore(subscribe, current, () => START)
}
