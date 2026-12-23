import { useSyncExternalStore } from "react"

import { seenPref } from "@/lib/first-paint-prefs"
import { useUserPrefs } from "@/lib/use-user-prefs"

export type MenuSpacing = "comfortable" | "compact"

export function toSpacing(v: unknown): MenuSpacing {
  return v === "compact" ? "compact" : "comfortable"
}

let preview: MenuSpacing | null = null
const listeners = new Set<() => void>()

function subscribe(fn: () => void) {
  listeners.add(fn)
  return () => {
    listeners.delete(fn)
  }
}

/** Draw the menu this way while it is being picked in Preferences; null goes
 * back to what is saved. */
export function previewMenuSpacing(v: MenuSpacing | null) {
  preview = v
  listeners.forEach((l) => l())
}

export function useMenuSpacing(): MenuSpacing {
  const picked = useSyncExternalStore(
    subscribe,
    () => preview,
    () => null
  )
  const saved = useUserPrefs().values.menu_spacing ?? seenPref("menu_spacing")
  return picked ?? toSpacing(saved)
}
