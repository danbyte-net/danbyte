import { useCallback } from "react"

import { useWorkingSet } from "@/lib/change-set"

// DHCP and DNS on a server (docs/features/change-sets.md): the record lives
// there, so no change set can hold it back. The server refuses it too
// (planning/change_set_types.py).
const SAYS = {
  dhcp: "The DHCP server is changed at once, so this can’t wait in a change set",
  dns: "It belongs to a synced DNS server, so it can’t wait in a change set",
  azure: "It is read from Azure, so it can’t wait in a change set",
}

/** Why a record on a server (`connection`) can't be saved now, or null: it is
 * Danbyte's own, or the tab is live. */
export function useOnServer(
  kind: keyof typeof SAYS
): (connection: string | null | undefined) => string | null {
  const set = useWorkingSet()
  return useCallback(
    (connection) => (set && connection ? SAYS[kind] : null),
    [set, kind]
  )
}
