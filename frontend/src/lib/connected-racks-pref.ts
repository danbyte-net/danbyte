import { useSyncExternalStore } from "react"

/**
 * Whether THIS viewer sees the connected racks beside a rack in its 3D view
 * (the "Connected racks" switch, docs/dcim/racks/elevation.md): off by
 * default, kept in this browser like the other 3D choices.
 */
export const CONNECTED_RACKS_KEY = "danbyte.connected-racks.shown"
const listeners = new Set<() => void>()

function read(): boolean {
  try {
    return window.localStorage.getItem(CONNECTED_RACKS_KEY) === "on"
  } catch {
    return false
  }
}

let memo: boolean | null = null
function snapshot(): boolean {
  memo ??= read()
  return memo
}

export function setConnectedRacksShown(shown: boolean): void {
  try {
    window.localStorage.setItem(CONNECTED_RACKS_KEY, shown ? "on" : "off")
  } catch {
    // Storage blocked: this page still follows the choice.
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

export function useConnectedRacksShown(): boolean {
  return useSyncExternalStore(subscribe, snapshot, () => false)
}
