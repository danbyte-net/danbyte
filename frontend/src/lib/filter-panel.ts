import { useEffect, useSyncExternalStore } from "react"

import { useUserPrefs } from "@/lib/use-user-prefs"

// Whether lists show their filter panel (#589): one answer for every list.
// The "Show filters by default" preference decides it, and the Filters button
// overrides that for this browser tab, so a new tab starts from the
// preference again. The preference as last seen is kept in the browser too:
// a list drawn before the preferences arrive must not show a panel and take
// it away again.

const TAB_KEY = "danbyte-filters"
const SEEN_KEY = "danbyte-filters-default"

const listeners = new Set<() => void>()
const emit = () => listeners.forEach((l) => l())

function subscribe(fn: () => void) {
  listeners.add(fn)
  return () => {
    listeners.delete(fn)
  }
}

function read(storage: "sessionStorage" | "localStorage", key: string) {
  try {
    const v = window[storage].getItem(key)
    return v === "shown" ? true : v === "hidden" ? false : null
  } catch {
    return null
  }
}

function write(
  storage: "sessionStorage" | "localStorage",
  key: string,
  shown: boolean | null
) {
  try {
    if (shown === null) window[storage].removeItem(key)
    else window[storage].setItem(key, shown ? "shown" : "hidden")
  } catch {
    /* storage blocked: the panel still opens and closes, below */
  }
}

/** This tab's choice, also when the browser stores nothing. */
let tab: boolean | null | undefined

const tabChoice = () =>
  tab === undefined ? (tab = read("sessionStorage", TAB_KEY)) : tab
const lastSeen = () => read("localStorage", SEEN_KEY)
const none = () => null

/** Show or hide the panel in this tab; null goes back to the preference. */
export function setFilterPanel(shown: boolean | null) {
  tab = shown
  write("sessionStorage", TAB_KEY, shown)
  emit()
}

/** Tests only: read the stores again, as a new tab would. */
export function forgetFilterPanel() {
  tab = undefined
  emit()
}

export function useFilterPanel(): boolean {
  const chosen = useSyncExternalStore(subscribe, tabChoice, none)
  const seen = useSyncExternalStore(subscribe, lastSeen, none)
  const pref = useUserPrefs().values.show_filters
  const known = typeof pref === "boolean" ? pref : null
  useEffect(() => {
    if (known !== null && known !== lastSeen())
      write("localStorage", SEEN_KEY, known)
  }, [known])
  return chosen ?? known ?? seen ?? true
}
