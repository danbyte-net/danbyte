import { useEffect, useState } from "react"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import type { QueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type {
  SiteAccessDirectory,
  SiteAccessMapping,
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

// ─── Directory and SSO groups of the site groups ────────────────────────────

const DIRECTORY = `${URL}directory/`

/** The site groups' directory and SSO groups, from the sources the caller may
 * manage; `siteId` narrows to that site's group and Head office. Sources
 * nobody here may manage come back empty: callers hide, not error. */
export function useSiteAccessDirectory(siteId?: string, enabled = true) {
  return useQuery({
    queryKey: [...KEY, "directory", siteId ?? null],
    queryFn: () =>
      api<SiteAccessDirectory>(
        siteId ? `${DIRECTORY}?site=${encodeURIComponent(siteId)}` : DIRECTORY
      ),
    enabled,
  })
}

export function addDirectoryMapping(body: {
  source: string
  group_id: number
  value: string
}) {
  return api<SiteAccessMapping>(DIRECTORY, {
    method: "POST",
    body: JSON.stringify(body),
  })
}

export function removeDirectoryMapping(id: string) {
  return api<void>(`${DIRECTORY}${encodeURIComponent(id)}/`, {
    method: "DELETE",
  })
}

/** The setup's directory column: a source and a group per row. */
export interface DirectoryDraft {
  source: string | null
  groups: Record<string, string>
}

export const NO_DIRECTORY: DirectoryDraft = { source: null, groups: {} }

/** The request's `directory`, or nothing when no group is typed. */
export function directoryRequest(
  d: DirectoryDraft
): SiteAccessRequest["directory"] {
  const groups = Object.fromEntries(
    Object.entries(d.groups)
      .map(([k, v]) => [k, v.trim()] as const)
      .filter(([, v]) => v)
  )
  return d.source && Object.keys(groups).length
    ? { source: d.source, groups }
    : undefined
}

/** The key of a setup row in `directory.groups`. */
export function rowKey(g: SiteAccessResult["groups"][number]): string {
  return g.site?.id ?? "head_office"
}

/** `value` once it has stopped changing for `ms`: asks the server once the
 * typing pauses. */
export function useSettled<T>(value: T, ms = 300): T {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return settled
}
