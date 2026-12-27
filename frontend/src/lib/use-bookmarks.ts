import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  api,
  type Bookmark,
  type BookmarkFolder,
  type Paginated,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { currentUrl } from "@/lib/moved-pages"

const atCurrentUrls = (d: Paginated<Bookmark>) => ({
  ...d,
  results: d.results.map((b) => ({ ...b, url: currentUrl(b.url) })),
})

/** The person's saved pages, backed by /api/bookmarks/: those every tenant has, and
 * the ones of this tenant. */
export function useBookmarks() {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["bookmarks"],
    queryFn: () => apiAll<Bookmark>("/api/bookmarks/"),
    select: atCurrentUrls,
    staleTime: 60_000,
  })
  const folders = useQuery({
    queryKey: ["bookmark-folders"],
    queryFn: () => apiAll<BookmarkFolder>("/api/bookmark-folders/"),
    staleTime: 60_000,
  })
  // Both: a folder shows by what is in it, and takes that along when it goes.
  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ["bookmarks"] })
    void qc.invalidateQueries({ queryKey: ["bookmark-folders"] })
  }

  const add = useMutation({
    mutationFn: (b: { label: string; url: string; folder?: string | null }) =>
      api<Bookmark>("/api/bookmarks/", {
        method: "POST",
        body: JSON.stringify(b),
      }),
    onSuccess: invalidate,
  })
  const update = useMutation({
    mutationFn: (b: Partial<Bookmark> & { id: string }) =>
      api<Bookmark>(`/api/bookmarks/${b.id}/`, {
        method: "PATCH",
        body: JSON.stringify(b),
      }),
    onSuccess: invalidate,
  })
  const remove = useMutation({
    mutationFn: (id: string) =>
      api(`/api/bookmarks/${id}/`, { method: "DELETE" }),
    onSuccess: invalidate,
  })
  const addFolder = useMutation({
    mutationFn: (f: { name: string; parent?: string | null }) =>
      api<BookmarkFolder>("/api/bookmark-folders/", {
        method: "POST",
        body: JSON.stringify(f),
      }),
    onSuccess: invalidate,
  })
  const updateFolder = useMutation({
    mutationFn: (f: Partial<BookmarkFolder> & { id: string }) =>
      api<BookmarkFolder>(`/api/bookmark-folders/${f.id}/`, {
        method: "PATCH",
        body: JSON.stringify(f),
      }),
    onSuccess: invalidate,
  })
  const removeFolder = useMutation({
    mutationFn: (id: string) =>
      api(`/api/bookmark-folders/${id}/`, { method: "DELETE" }),
    onSuccess: invalidate,
  })

  return {
    bookmarks: q.data?.results ?? [],
    folders: folders.data?.results ?? [],
    isLoading: q.isLoading || folders.isLoading,
    add,
    update,
    remove,
    addFolder,
    updateFolder,
    removeFolder,
  }
}

function humanize(seg: string): string {
  return seg.replace(/-/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())
}

/** Best-effort human label for a SPA path (no per-page wiring needed).
 *  "/prefixes" → "Prefixes"; "/ips/06acdfd1-…" → "Ips · 06acdfd1". */
export function labelForPath(pathname: string): string {
  const parts = pathname.split("/").filter(Boolean)
  if (parts.length === 0) return "Dashboard"
  const base = humanize(parts[0])
  if (parts.length > 1) {
    const id = parts[parts.length - 1]
    const short = id.length > 10 ? id.slice(0, 8) : humanize(id)
    return `${base} · ${short}`
  }
  return base
}
