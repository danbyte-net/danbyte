import { useSyncExternalStore } from "react"

/** Whether the lines of a configuration that break a rule are marked. A
 * per-browser switch, on by default. */
const KEY = "danbyte.configMarks.shown"
const listeners = new Set<() => void>()
let memo: boolean | null = null

function snapshot(): boolean {
  if (memo === null)
    try {
      memo = window.localStorage.getItem(KEY) !== "0"
    } catch {
      memo = true
    }
  return memo
}

export function setConfigMarksShown(on: boolean): void {
  memo = on
  try {
    window.localStorage.setItem(KEY, on ? "1" : "0")
  } catch {
    // Storage blocked: it holds until the page is loaded again.
  }
  for (const l of listeners) l()
}

function subscribe(l: () => void) {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}

export function useConfigMarksShown(): boolean {
  return useSyncExternalStore(subscribe, snapshot, () => true)
}
