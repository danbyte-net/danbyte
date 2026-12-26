import { useSyncExternalStore } from "react"

import { seenPref } from "@/lib/first-paint-prefs"
import { useUserPrefs } from "@/lib/use-user-prefs"

// Whether lists show their filter panel (#589): one answer for every list.
// The "Show filters by default" preference decides it, and the Filters button
// overrides that for this browser tab, so a new tab starts from the
// preference again.

const TAB_KEY = "danbyte-filters"

const listeners = new Set<() => void>()
const emit = () => listeners.forEach((l) => l())

function subscribe(fn: () => void) {
  listeners.add(fn)
  return () => {
    listeners.delete(fn)
  }
}

function read(): boolean | null {
  try {
    const v = sessionStorage.getItem(TAB_KEY)
    return v === "shown" ? true : v === "hidden" ? false : null
  } catch {
    return null
  }
}

function write(shown: boolean | null) {
  try {
    if (shown === null) sessionStorage.removeItem(TAB_KEY)
    else sessionStorage.setItem(TAB_KEY, shown ? "shown" : "hidden")
  } catch {
    /* storage blocked: the panel still opens and closes, below */
  }
}

/** This tab's choice, also when the browser stores nothing. */
let tab: boolean | null | undefined

const tabChoice = () => (tab === undefined ? (tab = read()) : tab)
const none = () => null

/** Show or hide the panel in this tab; null goes back to the preference. */
export function setFilterPanel(shown: boolean | null) {
  tab = shown
  write(shown)
  emit()
}

/** Tests only: read the stores again, as a new tab would. */
export function forgetFilterPanel() {
  tab = undefined
  emit()
}

/** Floating filters: the panel opens over the table, and only on request. */
export function useFloatingFilters(): boolean {
  return (
    (useUserPrefs().values.float_filters ?? seenPref("float_filters")) === true
  )
}

export function useFilterPanel(): boolean {
  const chosen = useSyncExternalStore(subscribe, tabChoice, none)
  const pref = useUserPrefs().values.show_filters ?? seenPref("show_filters")
  return chosen ?? pref !== false
}
