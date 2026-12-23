import { useSyncExternalStore } from "react"

/**
 * Whether a name leads to the person's page (docs/features/people-pages.md).
 * An administrator can switch the pages off; `/api/me/` says so as
 * `people_pages`, and `useMe` hands it over as it loads. Names are drawn in
 * hundreds of cells, so they read this instead of the query.
 */
let open = false
const listeners = new Set<() => void>()

export function setPeoplePages(on: boolean) {
  if (on === open) return
  open = on
  for (const l of listeners) l()
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function usePeoplePages(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => open,
    () => open
  )
}
