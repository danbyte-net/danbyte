import { keepPreviousData, useQuery } from "@tanstack/react-query"
import type { QueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type {
  SiteAccessRequest,
  SiteAccessResult,
  SiteAccessState,
} from "@/lib/api"
import { useMe } from "@/lib/use-me"

/**
 * Local IT per site (docs/access/local-it.md): the setup window, the Sites
 * page and the Add site form all go through this one endpoint.
 */
const URL = "/api/rbac/site-access/"
const KEY = ["site-access"]

/** Groups are deployment-wide: making them takes what making one by hand
 * does. The server decides again. */
export function useMaySetUpSiteAccess(): boolean {
  const { canDo, canManageDeployment } = useMe()
  return canManageDeployment && canDo("group", "add")
}

/** The tenant's choice and each site's group. */
export function useSiteAccess(enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, "state"],
    queryFn: () => api<SiteAccessState>(URL),
    enabled,
  })
}

export function applySiteAccess(body: SiteAccessRequest) {
  return api<SiteAccessResult>(URL, {
    method: "POST",
    body: JSON.stringify(body),
  })
}

/** What `body` would do; null asks nothing. `ready` is true once the answer
 * shown is the answer to exactly this body. */
export function useSiteAccessPreview(body: SiteAccessRequest | null) {
  const q = useQuery({
    queryKey: [...KEY, "preview", body],
    queryFn: () =>
      api<SiteAccessResult>(URL, {
        method: "POST",
        body: JSON.stringify({ ...body, preview: true }),
      }),
    enabled: !!body,
    staleTime: 0,
    gcTime: 0,
    placeholderData: keepPreviousData,
  })
  return {
    data: body ? q.data : undefined,
    error: body ? q.error : null,
    ready: q.isSuccess && !q.isFetching && !q.isPlaceholderData,
  }
}

export type SiteAccessPreview = ReturnType<typeof useSiteAccessPreview>

export function afterSiteAccess(qc: QueryClient) {
  for (const queryKey of [
    KEY,
    ["groups"],
    ["object-permissions"],
    ["setup"],
    ["setup-checklist"],
  ])
    void qc.invalidateQueries({ queryKey })
}
