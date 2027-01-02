import { useSyncExternalStore } from "react"

/**
 * Whether THIS viewer sees a device's 3D model as it hangs on its floor
 * plan, with a piece of the wall or ceiling and its pole (Display → Show
 * mounted, docs/dcim/device-panel.md). Off by default: the model alone. A
 * per-browser choice.
 */
export const MOUNTING_KEY = "danbyte.mounting.shown"
const listeners = new Set<() => void>()

function read(): boolean {
  try {
    return window.localStorage.getItem(MOUNTING_KEY) === "on"
  } catch {
    return false
  }
}

let memo: boolean | null = null
function snapshot(): boolean {
  if (memo == null) memo = read()
  return memo
}

export function setMountingShown(shown: boolean): void {
  try {
    window.localStorage.setItem(MOUNTING_KEY, shown ? "on" : "off")
  } catch {
    // Storage blocked - listeners still get the in-memory change below.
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

export function useMountingShown(): boolean {
  return useSyncExternalStore(subscribe, snapshot, () => false)
}
