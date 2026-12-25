import type { SearchHit } from "@/lib/api"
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

function read<T>(key: string): T[] {
  try {
    const raw = localStorage.getItem(key)
    return raw ? (JSON.parse(raw) as T[]) : []
  } catch {
    return []
  }
}

function write<T>(key: string, items: T[]) {
  try {
    localStorage.setItem(key, JSON.stringify(items.slice(0, MAX)))
  } catch {
    /* private mode etc. */
  }
}

/** The recents of one person in one tenant; without either nothing is kept. */
export function recentsOf(user?: number, tenant?: string) {
  const whose = user && tenant ? `:${user}:${tenant}` : null
  const at = (key: string) => key + whose
  return {
    whose,
    queries: () => (whose ? read<RecentSearch>(at(QUERIES_KEY)) : []),
    hits: () => (whose ? read<RecentHit>(at(HITS_KEY)) : []),
    rememberQuery: (q: string) => {
      const term = q.trim()
      if (!whose || !term) return
      const rest = read<RecentSearch>(at(QUERIES_KEY)).filter(
        (r) => r.q !== term
      )
      write(at(QUERIES_KEY), [{ q: term, at: Date.now() }, ...rest])
    },
    rememberHit: (h: Omit<RecentHit, "at">) => {
      if (!whose) return
      const rest = read<RecentHit>(at(HITS_KEY)).filter((r) => r.url !== h.url)
      write(at(HITS_KEY), [{ ...h, at: Date.now() }, ...rest])
    },
  }
}

export function useRecents() {
  const { me } = useMe()
  return recentsOf(me.id, me.active_tenant?.id)
}

/** The lists of before, which mixed all tenants, are not read any more. */
export function forgetMixedRecents() {
  try {
    localStorage.removeItem(QUERIES_KEY)
    localStorage.removeItem(HITS_KEY)
  } catch {
    /* private mode etc. */
  }
}
