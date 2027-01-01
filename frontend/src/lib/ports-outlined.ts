import { useSyncExternalStore } from "react"

import { useCableWaysMode } from "@/lib/cable-ways-pref"
import type { CableWaysMode } from "@/lib/cable-ways-pref"
import { useCablesOff } from "@/lib/cables-off"
import { effectivePluggables, usePluggablesMode } from "@/lib/pluggables-pref"
import type { PluggablesMode } from "@/lib/pluggables-pref"

/**
 * The **Ports** switch of the 3D views: a rim around every port, and the
 * plugs and cables see-through so that the ports read through them. One
 * switch for the device's, the rack's and the room's view, off again after a
 * reload.
 */
let on = false
const listeners = new Set<() => void>()

export function setPortsOutlined(next: boolean): void {
  if (next === on) return
  on = next
  for (const l of listeners) l()
}

function subscribe(l: () => void) {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}

export function usePortsOutlined(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => on,
    () => false
  )
}

/** How a view draws what sits in the ports: the viewer's Pluggables, ghosted
 * while Ports is on. */
export function useDrawnPluggables(): PluggablesMode {
  return effectivePluggables(usePluggablesMode(), usePortsOutlined())
}

/** The same for the cables in a rack: Cables in racks, ghosted while Ports is
 * on and hidden while the room's cables are off. */
export function useDrawnCableWays(): CableWaysMode {
  const mode = useCableWaysMode()
  const ports = usePortsOutlined()
  if (useCablesOff()) return "hide"
  return ports && mode === "show" ? "ghost" : mode
}
