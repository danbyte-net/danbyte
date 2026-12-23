import { useSyncExternalStore } from "react"

import { seenPref } from "@/lib/first-paint-prefs"
import { useUserPrefs } from "@/lib/use-user-prefs"

// How the menu looks (Preferences → Navigation): its style and its spacing.

/** One scrolling list, or the sections and the pages of one side by side. */
export type MenuStyle = "standard" | "side"
export type MenuSpacing = "comfortable" | "compact"

export interface MenuLook {
  style: MenuStyle
  spacing: MenuSpacing
}

export const toStyle = (v: unknown): MenuStyle =>
  v === "side" ? "side" : "standard"
export const toSpacing = (v: unknown): MenuSpacing =>
  v === "compact" ? "compact" : "comfortable"

let preview: Partial<MenuLook> | null = null
const listeners = new Set<() => void>()

function subscribe(fn: () => void) {
  listeners.add(fn)
  return () => {
    listeners.delete(fn)
  }
}

/** Draw the menu this way while it is being picked in Preferences; null goes
 * back to what is saved. */
export function previewMenuLook(v: Partial<MenuLook> | null) {
  preview = v
  listeners.forEach((l) => l())
}

export function useMenuLook(): MenuLook {
  const picked = useSyncExternalStore(
    subscribe,
    () => preview,
    () => null
  )
  const saved = useUserPrefs().values
  return {
    style: picked?.style ?? toStyle(saved.menu_style ?? seenPref("menu_style")),
    spacing:
      picked?.spacing ??
      toSpacing(saved.menu_spacing ?? seenPref("menu_spacing")),
  }
}
