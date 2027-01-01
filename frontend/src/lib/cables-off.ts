import { createContext, useContext } from "react"

import { useStacksMode } from "@/lib/stacks-pref"
import type { StacksMode } from "@/lib/stacks-pref"

/** The room's **Cables** switch is off: no cable is drawn in this view, those
 * in the racks included. The one picked is still traced. */
export const CablesOffContext = createContext(false)

export function useCablesOff(): boolean {
  return useContext(CablesOffContext)
}

/** Stack cables as a view draws them: the viewer's choice, none while the
 * cables are off. */
export function useDrawnStacksMode(): StacksMode {
  const mode = useStacksMode()
  return useCablesOff() ? "hide" : mode
}
