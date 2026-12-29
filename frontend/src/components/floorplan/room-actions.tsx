import { useCallback, useSyncExternalStore } from "react"

/**
 * The place in the plan's detail panel for what the 3D room can do with the
 * object the panel shows (Focus, the other side, Isolate). The room fills it
 * through a portal, and leaves its own card out while it is there: one
 * object, one panel.
 */
export interface RoomActionsPlace {
  tileId: string
  /** A device in a rack or cabinet; null for the tile's own object. */
  deviceId: string | null
  el: HTMLElement
}

let place: RoomActionsPlace | null = null
const listeners = new Set<() => void>()

function set(next: RoomActionsPlace | null) {
  place = next
  for (const l of listeners) l()
}

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}
const get = () => place

/** The open panel's place, for the room. */
export function useRoomActionsPlace(): RoomActionsPlace | null {
  return useSyncExternalStore(subscribe, get, get)
}

/** Rendered by the panel. Takes no room while the room has nothing for it. */
export function RoomActionsSlot({
  tileId,
  deviceId = null,
}: {
  tileId: string
  deviceId?: string | null
}) {
  const ref = useCallback(
    (el: HTMLDivElement | null) => {
      if (!el) return
      set({ tileId, deviceId, el })
      return () => {
        if (place?.el === el) set(null)
      }
    },
    [tileId, deviceId]
  )
  return <div ref={ref} className="mb-2 empty:hidden" />
}
