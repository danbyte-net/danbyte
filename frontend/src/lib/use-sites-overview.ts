import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { SiteOverview } from "@/lib/api"

/** The part of a board's scope ("site=…&region=…&frame=7d") the Sites
 * overview takes: its sites and regions. */
export function overviewScope(scope = ""): string {
  const from = new URLSearchParams(scope)
  return ["site", "region"]
    .flatMap((key) => {
      const ids = from.get(key)
      return ids ? [`${key}=${ids}`] : []
    })
    .join("&")
}

/** `/api/sites/overview/` for one scope, "" for every site. One key per
 * scope, so the Sites page and every widget on a board share one request. */
export function useSitesOverview(
  scope = "",
  opts: { enabled?: boolean; staleTime?: number } = {}
) {
  const qs = overviewScope(scope)
  return useQuery({
    queryKey: ["sites", "overview", qs],
    queryFn: () =>
      api<SiteOverview>(`/api/sites/overview/${qs ? `?${qs}` : ""}`),
    ...opts,
  })
}
