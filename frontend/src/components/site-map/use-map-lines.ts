import { useMemo } from "react"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type {
  SiteMapCableBundle,
  SiteMapCables,
  SiteMapConnections,
} from "@/lib/api"

// The site map page's lines, with their speeds and the links behind them
// (`?include=capacity`, #246). The dashboard widget and the site and device
// locators read the same endpoints without it, under the bare keys - so the
// page keeps its payload under keys of its own and the mini maps never pay
// for, or receive, the heavier one. Both keys extend the bare ones, so every
// invalidation of `["site-map-connections"]` / `["site-map-cables"]` (a site
// move, a new cable, `invalidateSiteViews`) refreshes the page too.

export const MAP_CONNECTIONS_KEY = ["site-map-connections", "capacity"] as const
export const MAP_CABLES_KEY = ["site-map-cables", "capacity"] as const

export const MAP_CONNECTIONS_URL = "/api/site-map/connections/?include=capacity"
export const MAP_CABLES_URL = "/api/site-map/cables/?include=capacity"

/** With the Dependencies layer on (#450), the same lines plus the
 * dependency lines (`include=dependencies`), under a key of their own; the
 * lines already drawn stay up while it loads. */
export function useMapConnections(dependencies = false) {
  return useQuery({
    queryKey: dependencies
      ? [...MAP_CONNECTIONS_KEY, "dependencies"]
      : MAP_CONNECTIONS_KEY,
    queryFn: () =>
      api<SiteMapConnections>(
        dependencies
          ? `${MAP_CONNECTIONS_URL},dependencies`
          : MAP_CONNECTIONS_URL
      ),
    placeholderData: (prev) => prev,
  })
}

/** The cables to draw, and with `wanted` that one cable too when it is only
 * counted in a bundle. */
export function useMapCables(wanted?: string | null) {
  const all = useQuery({
    queryKey: MAP_CABLES_KEY,
    queryFn: () => api<SiteMapCables>(MAP_CABLES_URL),
  })
  const missing =
    !!wanted &&
    !!all.data?.bundles?.length &&
    !all.data.cables.some((c) => c.id === wanted)
  const one = useQuery({
    queryKey: [...MAP_CABLES_KEY, "one", wanted],
    queryFn: () => api<SiteMapCables>(`${MAP_CABLES_URL}&cable=${wanted}`),
    enabled: missing,
  }).data?.cables
  const cables = useMemo(
    () => [...(all.data?.cables ?? NONE), ...(missing && one ? one : NONE)],
    [all.data, missing, one]
  )
  return { ...all, cables, bundles: all.data?.bundles ?? NO_BUNDLES }
}
const NONE: SiteMapCables["cables"] = []
const NO_BUNDLES: SiteMapCableBundle[] = []

/** The cables of a bundle, asked for when it is opened. */
export function useBundleCables(bundle: SiteMapCableBundle) {
  return useQuery({
    queryKey: [...MAP_CABLES_KEY, "between", bundle.id],
    queryFn: () =>
      api<SiteMapCables>(
        `${MAP_CABLES_URL}&between=${bundle.a.site_id},${bundle.z.site_id}`
      ),
  })
}
