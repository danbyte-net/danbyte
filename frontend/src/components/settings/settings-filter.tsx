import { createContext, useContext, useState } from "react"
import { Search } from "lucide-react"

import { Input } from "@/components/ui/input"
import { useSettingsScopes } from "@/components/settings/use-settings-scopes"
import { searchSettings } from "@/lib/settings-catalog"
import type { SettingsHit } from "@/lib/settings-catalog"
import { useMe } from "@/lib/use-me"

/**
 * One search box for the settings section (#51).
 *
 * The layout owns the query; what it finds takes the place of the page list
 * under the box, on every settings page. Matching is over the catalog - name,
 * fields and the words people use for a thing.
 */
const SettingsFilterContext = createContext<{
  query: string
  setQuery: (q: string) => void
}>({ query: "", setQuery: () => null })

export function SettingsFilterProvider({
  children,
}: {
  children: React.ReactNode
}) {
  const [query, setQuery] = useState("")
  return (
    <SettingsFilterContext.Provider value={{ query, setQuery }}>
      {children}
    </SettingsFilterContext.Provider>
  )
}

export function useSettingsFilter() {
  return useContext(SettingsFilterContext)
}

/** What the section's search box finds, best first. */
export function useSettingsHits(): SettingsHit[] {
  const { query } = useSettingsFilter()
  const held = useSettingsScopes()
  const { canDo } = useMe()
  return searchSettings(held, query, (type) => canDo(type, "view"))
}

export function SettingsSearch({ className }: { className?: string }) {
  const { query, setQuery } = useSettingsFilter()
  return (
    <div className={className}>
      <div className="relative">
        <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search settings…"
          aria-label="Search settings"
          className="h-8 pl-8 text-xs"
        />
      </div>
    </div>
  )
}
