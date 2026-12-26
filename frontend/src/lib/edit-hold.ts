import { useSyncExternalStore } from "react"
import type { QueryKey } from "@tanstack/react-query"

import { isAbout } from "@/lib/save-object"

/**
 * The object somebody is typing into, held still (#579).
 *
 * A form fills itself from its object's query, and fills itself again when
 * that query brings something new. Coming back to the tab refetches it, which
 * threw away what was typed whenever somebody else had saved in between. So
 * from the first key or click in an edit form its object is not refetched
 * behind the form's back: the save compares the two versions instead.
 */
const held = new Set<string>()
const listeners = new Set<() => void>()
const changed = () => listeners.forEach((l) => l())

export function holdObject(id: string): void {
  if (held.has(id)) return
  held.add(id)
  changed()
}

export function releaseObject(id: string): void {
  if (held.delete(id)) changed()
}

/** Whether somebody typed into this object's form since it opened. */
export function useHeld(id: string): boolean {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l)
      return () => listeners.delete(l)
    },
    () => held.has(id),
    () => false
  )
}

/** For the query client's `refetchOn…` options. */
export function mayRefetch(query: { queryKey: QueryKey }): boolean {
  for (const id of held) if (isAbout(query.queryKey, id)) return false
  return true
}
