import { useCallback, useEffect, useRef, useState } from "react"
import type { ReactNode } from "react"
import {
  useBlocker,
  useNavigate,
  useRouterState,
  useSearch,
} from "@tanstack/react-router"
import type { ShouldBlockFn } from "@tanstack/react-router"

import { cardAnchor } from "@/lib/card-anchor"
import { tabOfCard } from "@/lib/settings-catalog"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { LeaveGuardDialog } from "@/components/leave-guard-dialog"
import { SettingsDirtyContext } from "@/components/settings/settings-card"

export interface CardTab {
  value: string
  label: string
  cards: ReactNode
}

/**
 * Settings cards in tabs. Which card is under which tab is the catalog's to
 * say (`tab` in lib/settings-catalog.json): a link names the card, and its tab
 * opens. A tab stays mounted once opened, so what was typed in it is still
 * there; its name says so.
 */
export function CardTabs({
  page,
  label,
  tabs,
}: {
  /** The page's catalog key. */
  page: string
  label: string
  tabs: readonly CardTab[]
}) {
  const { tab: asked }: { tab?: unknown } = useSearch({ strict: false })
  const hash = useRouterState({ select: (s) => s.location.hash })
  const navigate = useNavigate()
  const known = (v: unknown) => tabs.find((t) => t.value === v)?.value
  const linked = known(tabOfCard(page, hash))
  const first = tabs[0].value
  const tab = linked ?? known(asked) ?? first
  useEffect(() => {
    if (!linked || asked === linked) return
    void navigate({
      to: ".",
      search: (prev: Record<string, unknown>) => ({ ...prev, tab: linked }),
      hash,
      replace: true,
    })
  }, [hash, asked, linked, navigate])

  const [opened, setOpened] = useState<string[]>([tab])
  if (!opened.includes(tab)) setOpened([...opened, tab])

  return (
    <UnsavedGuard>
      {(unsaved) => (
        <>
          {tabs.length > 1 && (
            <SegmentedTabs
              label={label}
              value={tab}
              onValueChange={(v) =>
                void navigate({
                  to: ".",
                  search: (prev: Record<string, unknown>) => ({
                    ...prev,
                    tab: v === first ? undefined : v,
                  }),
                })
              }
              items={tabs.map(({ value, label: name }) => ({
                value,
                label: name,
                count: unsaved.some(
                  (c) => tabOfCard(page, cardAnchor(c)) === value
                )
                  ? "Unsaved"
                  : null,
              }))}
            />
          )}
          {tabs
            .filter((t) => opened.includes(t.value))
            .map((t) => (
              <div key={t.value} hidden={t.value !== tab} className="space-y-4">
                {t.cards}
              </div>
            ))}
        </>
      )}
    </UnsavedGuard>
  )
}

/** Knows which cards inside have unsaved changes, and asks before the page is
 * left with any. */
export function UnsavedGuard({
  children,
}: {
  children: (unsaved: readonly string[]) => ReactNode
}) {
  const [unsaved, setUnsaved] = useState<string[]>([])
  const report = useCallback(
    (card: string, dirty: boolean) =>
      setUnsaved((was) =>
        was.includes(card) === dirty
          ? was
          : dirty
            ? [...was, card]
            : was.filter((c) => c !== card)
      ),
    []
  )
  const ref = useRef(false)
  ref.current = unsaved.length > 0
  // Another tab is not away.
  const leaving = useBlocker({
    shouldBlockFn: useCallback<ShouldBlockFn>(
      ({ current, next }) => ref.current && current.pathname !== next.pathname,
      []
    ),
    enableBeforeUnload: () => ref.current,
    withResolver: true,
  })
  return (
    <SettingsDirtyContext.Provider value={report}>
      {children(unsaved)}
      <LeaveGuardDialog
        blocker={leaving}
        description="Your changes are not saved."
      />
    </SettingsDirtyContext.Provider>
  )
}
