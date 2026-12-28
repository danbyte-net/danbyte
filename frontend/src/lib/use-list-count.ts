import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"

/** How many rows a list endpoint has, for a tab: it asks for one row and reads
 * the total. `key` is the list's own, so what refreshes the list refreshes the
 * count. Nothing while it loads, and nothing while `enabled` is false. */
export function useListCount(
  key: readonly unknown[],
  url: string,
  enabled = true
): number | undefined {
  const q = useQuery({
    queryKey: [...key, "count"],
    queryFn: () =>
      api<{ count: number }>(
        `${url}${url.includes("?") ? "&" : "?"}page_size=1`
      ),
    enabled,
  })
  return enabled ? q.data?.count : undefined
}
