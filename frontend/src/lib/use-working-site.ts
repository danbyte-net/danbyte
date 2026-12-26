import { reloadsWithTerminals } from "@/lib/terminal-sessions"
import { useEffect, useRef } from "react"
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { typesForPath } from "@/lib/object-routes"

// The working site: which site's rows the lists show (docs/access/
// working-site.md). Session state on the server, like the active tenant, and
// a filter only - what a user may see is decided by their permissions.

export interface SiteRef {
  id: string
  name: string
}

export interface WorkingSite {
  site: SiteRef | null
  /** Where a new session starts: the profile's home site, when it is in
   * this tenant and still the user's to view. */
  home: SiteRef | null
  /** The only site the user's permissions reach: shown, never changed. */
  locked: boolean
  /** Every site to pick from; `sites` holds the first 200 by name. */
  count: number
  sites: SiteRef[]
  /** Object types (RBAC slugs) whose lists the site narrows. */
  types: string[]
}

export const WORKING_SITE_KEY = ["working-site"] as const
const URL = "/api/working-site/"
/** Written on a change, so this browser's other tabs read it again. */
const STORAGE_KEY = "danbyte-working-site"

/** The top bar and the sidebar `fetch` it; everything else reads what they
 * got, so a picker or a list costs no request of its own. */
export function useWorkingSite({ fetch = false } = {}) {
  const q = useQuery({
    queryKey: WORKING_SITE_KEY,
    queryFn: () => api<WorkingSite>(URL),
    enabled: fetch,
    staleTime: 5 * 60_000,
  })
  const data = q.data
  const site = data?.site ?? null
  const locked = data?.locked === true
  return {
    site,
    locked,
    /** The site the lists are filtered to; a locked user's already hold
     * only theirs, so nothing is filtered for them. */
    filtering: locked ? null : site,
    home: data?.home ?? null,
    count: data?.count ?? 0,
    sites: data?.sites ?? [],
    types: data?.types ?? [],
    isLoading: q.isLoading,
  }
}

/** Sites matching a search, for a tenant with more than one answer holds. */
export function useWorkingSiteSearch(q: string, enabled: boolean) {
  return useQuery({
    queryKey: [...WORKING_SITE_KEY, "search", q],
    queryFn: () => api<WorkingSite>(`${URL}?q=${encodeURIComponent(q)}`),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })
}

/** Where a page lands after the site changes: itself, less what belonged to
 * the old rows - the page number, and a site picked in the filter rail. */
export function urlAfterSiteChange(href: string): string {
  const url = new window.URL(href)
  url.searchParams.delete("page")
  url.searchParams.delete("site")
  return url.toString()
}

export function useSetWorkingSite() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string | null) =>
      api<WorkingSite>(URL, {
        method: "PUT",
        body: JSON.stringify({ site: id }),
      }),
    onSuccess: () => {
      // As on a tenant switch: a document load is the only way to be sure no
      // mounted list keeps the other site's rows or counts.
      qc.clear()
      try {
        localStorage.setItem(STORAGE_KEY, String(Date.now()))
      } catch {
        // Storage blocked: other tabs catch up on their next load.
      }
      window.history.replaceState(
        null,
        "",
        urlAfterSiteChange(window.location.href)
      )
      reloadsWithTerminals()
      window.location.reload()
    },
    onError: (err) => apiErrorToast(err),
  })
}

/** Set or clear the home site. The lists stay as they are: it is where the
 * next session starts, not a switch. */
export function useSetHomeSite() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string | null) =>
      api<WorkingSite>(URL, {
        method: "PUT",
        body: JSON.stringify({ home: id }),
      }),
    onSuccess: (data) => qc.setQueryData(WORKING_SITE_KEY, data),
    onError: (err) => apiErrorToast(err),
  })
}

/** Another tab changed the site: read everything again. The page stays, so
 * a half-filled form here is not lost. */
export function useWorkingSiteSync() {
  const qc = useQueryClient()
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === STORAGE_KEY) void qc.invalidateQueries()
    }
    window.addEventListener("storage", onStorage)
    return () => window.removeEventListener("storage", onStorage)
  }, [qc])
}

const withParam = (url: string, value: string) =>
  `${url}${url.includes("?") ? "&" : "?"}working_site=${value}`

/** A list read that must hold every site's rows: the options of a form
 * (the object being edited may sit at another site) and far ends. */
export const allSites = (url: string) => withParam(url, "all")

/** A list read that names an object in a plain parameter but is still a
 * list the working site narrows. */
export const atWorkingSite = (url: string) => withParam(url, "current")

/** Whether the list page at `pathname` holds only the working site's rows. */
export function useListSite(pathname: string): SiteRef | null {
  const { filtering, types } = useWorkingSite()
  if (!filtering) return null
  return typesForPath(pathname).some((t) => types.includes(t))
    ? filtering
    : null
}

/** Start a new object at the working site. Once, and only into an empty
 * field: the user can pick another site or clear it. `skip` a form opened
 * for something that already says where it goes (an edit, a clone, a rack). */
export function useDefaultSite(
  siteId: string | null,
  setSiteId: (id: string) => void,
  options: { id: string }[],
  skip: boolean
) {
  const { site } = useWorkingSite()
  const done = useRef(false)
  useEffect(() => {
    if (done.current || skip || !site) return
    if (siteId) {
      done.current = true
      return
    }
    if (!options.some((o) => o.id === site.id)) return
    done.current = true
    setSiteId(site.id)
  }, [skip, site, siteId, options, setSiteId])
}
