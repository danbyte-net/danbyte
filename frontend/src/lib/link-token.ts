import { useSyncExternalStore } from "react"

// The token of the acknowledge link in an on-call mail (#245): the part of
// `/acknowledge#…` after the #. It is taken out of the address before the
// router reads it (router.tsx imports this first), and from then on it is only
// in this variable: not in the browser's back list, storage, a log or a key of
// the query cache.

const PATH = "/acknowledge"

let token = ""
const listeners = new Set<() => void>()

function take() {
  const { pathname, search, hash } = window.location
  if (pathname.replace(/\/+$/, "") !== PATH || hash.length < 2) return
  token = hash.slice(1)
  window.history.replaceState(window.history.state, "", pathname + search)
  for (const told of listeners) told()
}

if (typeof window !== "undefined") {
  take()
  // Another link opened in the same tab only changes the part after the #.
  // Added before the router's own listener, so it goes first here too.
  window.addEventListener("popstate", take)
  window.addEventListener("hashchange", take)
}

function subscribe(told: () => void) {
  listeners.add(told)
  return () => void listeners.delete(told)
}

/** The token the page was opened with; "" without one, null on the server. */
export function useLinkToken(): string | null {
  return useSyncExternalStore(
    subscribe,
    () => token,
    () => null
  )
}
