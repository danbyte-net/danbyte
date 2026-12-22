import type { QueryClient } from "@tanstack/react-query"

/** Everything that shows prefixes: call it after any change to them, so no
 * list, map, address plan or overview is left with the old ones. `gone`: they
 * were deleted, so their own pages are not asked for again. */
export function refreshPrefixes(qc: QueryClient, { gone = false } = {}) {
  for (const queryKey of [
    ...(gone ? [] : [["prefix"]]),
    ["prefixes"],
    ["prefix-space-map"],
    ["prefix-next-free"],
    ["prefix-roles"],
    ["site"],
    ["site-prefixes"],
    ["site-plan"],
    ["sites", "overview"],
  ])
    qc.invalidateQueries({ queryKey })
}
