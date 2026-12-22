import { replaceEqualDeep } from "@tanstack/react-query"

import { setVersion, versionOf } from "@/lib/api"

/**
 * React Query's structural sharing, keeping the version of a single object
 * (`versionOf`) with the result. A refetch hands out a mix of the old object
 * and the new one, and the version sits on neither.
 */
export function shareStructure(prev: unknown, next: unknown): unknown {
  const out = replaceEqualDeep(prev, next)
  if (out !== next) setVersion(out, versionOf(next))
  return out
}
