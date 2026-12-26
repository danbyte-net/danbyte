import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { useMe } from "@/lib/use-me"

/** The change sets that wait for this person's approval. `approves` is false
 * for whoever gives none, who has nothing to look for. */
export function useWaitingSets(): { count: number; approves: boolean } {
  const { canDo } = useMe()
  const approves =
    canDo("changeset", "view") &&
    (canDo("changeset", "approve") || canDo("changeset", "approve_business"))
  const q = useQuery({
    // Under "change-sets", so whatever changes a set reads it again.
    queryKey: ["change-sets", "waiting-count"],
    queryFn: () => api<{ count: number }>("/api/change-sets/waiting/"),
    enabled: approves,
    refetchInterval: 60_000,
    staleTime: 30_000,
  })
  return { count: q.data?.count ?? 0, approves }
}
