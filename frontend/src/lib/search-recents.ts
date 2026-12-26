import type { SearchHit } from "@/lib/api"
import { readKept, whoseKey, writeKept } from "@/lib/kept-here"
import { useMe } from "@/lib/use-me"

/** Recent searches and opened hits, per browser - the palette's empty state. Kept
 * apart by person and by tenant: a tenant's names never show in another one. */
export interface RecentSearch {
  q: string
  at: number
}

export interface RecentHit {
  type: string
  type_label: string
  title: string
  subtitle: string
  url: string
  context?: SearchHit["context"]
  at: number
}

const QUERIES_KEY = "danbyte-search-recent-queries"
const HITS_KEY = "danbyte-search-recent-hits"
const MAX = 8

/** The recents of one person in one tenant; without either nothing is kept. */
export function recentsOf(user?: number, tenant?: string) {
  const whose = whoseKey(user, tenant)
  const read = <T>(key: string) => readKept<T[]>(key, whose) ?? []
  const write = (key: string, items: unknown[]) =>
    writeKept(key, items.slice(0, MAX), whose)
  return {
    whose,
    queries: () => read<RecentSearch>(QUERIES_KEY),
    hits: () => read<RecentHit>(HITS_KEY),
    rememberQuery: (q: string) => {
      const term = q.trim()
      if (!whose || !term) return
      const rest = read<RecentSearch>(QUERIES_KEY).filter((r) => r.q !== term)
      write(QUERIES_KEY, [{ q: term, at: Date.now() }, ...rest])
    },
    rememberHit: (h: Omit<RecentHit, "at">) => {
      if (!whose) return
      const rest = read<RecentHit>(HITS_KEY).filter((r) => r.url !== h.url)
      write(HITS_KEY, [{ ...h, at: Date.now() }, ...rest])
    },
  }
}

export function useRecents() {
  const { me } = useMe()
  return recentsOf(me.id, me.active_tenant?.id)
}
