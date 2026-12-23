import type { ReactNode } from "react"

import {
  SETTINGS_CARDS,
  SETTINGS_PAGES,
  seesCard,
} from "@/lib/settings-catalog"
import { useMe } from "@/lib/use-me"
import { Loading } from "@/components/loading"
import { CardTabs, UnsavedGuard } from "@/components/settings/card-tabs"
import type { CardTab } from "@/components/settings/card-tabs"
import { SettingsHeader } from "@/components/settings/settings-card"
import { useSettingsScopes } from "@/components/settings/use-settings-scopes"

/**
 * A page of Settings. The catalog says who sees it: whoever may change at
 * least one of its cards, and of its tabs those that hold such a card.
 */
export function SettingsPage({
  page: key,
  tabs,
  badge,
  children,
}: {
  /** Its catalog key. */
  page: string
  tabs?: readonly CardTab[]
  badge?: ReactNode
  children?: ReactNode
}) {
  const { isLoading } = useMe()
  const held = useSettingsScopes()
  const page = SETTINGS_PAGES.find((p) => p.key === key)!
  const cards = SETTINGS_CARDS.filter(
    (c) => c.page === key && !c.to && seesCard(c, held)
  )
  if (isLoading) return <Loading />
  if (!cards.length)
    return (
      <p className="text-sm text-muted-foreground">
        Only administrators can open this page.
      </p>
    )
  const mine = tabs?.filter((t) => cards.some((c) => c.tab === t.value))
  return (
    <div className="space-y-4">
      <SettingsHeader title={page.label} badge={badge} />
      {mine ? (
        <CardTabs page={key} label={page.label} tabs={mine} />
      ) : (
        <UnsavedGuard>{() => children}</UnsavedGuard>
      )}
    </div>
  )
}

/** A card of a page, for those who may change it (`scopes` and `who` in the
 * catalog). The server decides the same. */
export function Shown({
  card,
  children,
}: {
  card: string
  children: ReactNode
}) {
  const held = useSettingsScopes()
  const entry = SETTINGS_CARDS.find((c) => c.key === card)
  return entry && seesCard(entry, held) ? children : null
}
