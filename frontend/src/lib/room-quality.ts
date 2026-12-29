import { useSyncExternalStore } from "react"

import type { RenderQuality } from "@/lib/render-quality"

/**
 * The quality the 3D room on the page is drawn at (render-quality
 * `roomQuality`): Auto depends on how many racks it shows, which only the
 * room knows. For the choices outside it that need the drawn one.
 */

let drawn: RenderQuality | null = null
const listeners = new Set<() => void>()

function set(next: RenderQuality | null) {
  if (next === drawn) return
  drawn = next
  for (const l of listeners) l()
}

/** The room says what it draws at; call what it returns to take it back. */
export function shareRoomQuality(quality: RenderQuality): () => void {
  set(quality)
  return () => set(null)
}

/** Null without a room on the page. */
export function useDrawnRoomQuality(): RenderQuality | null {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l)
      return () => {
        listeners.delete(l)
      }
    },
    () => drawn,
    () => null
  )
}
