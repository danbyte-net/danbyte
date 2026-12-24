import {
  createFileRoute,
  Link,
  Outlet,
  useRouterState,
} from "@tanstack/react-router"

import type { ReactNode } from "react"

import { OPEN_SETTING } from "@/lib/open-setting"
import type { SettingsHit } from "@/lib/settings-catalog"
import { usePageTitle } from "@/lib/page-title"
import {
  groupedPages,
  SETTINGS_PAGES,
  visiblePages,
} from "@/lib/settings-catalog"
import {
  SettingsFilterProvider,
  SettingsSearch,
  useSettingsFilter,
  useSettingsHits,
} from "@/components/settings/settings-filter"
import { SettingsPageContext } from "@/components/settings/levels"
import { useCardLink } from "@/components/settings/use-card-link"
import { useSettingsScopes } from "@/components/settings/use-settings-scopes"

// Layout for the /settings branch: a left subnav grouped by subject, and an
// Outlet for the active page. This rail and the hub at /settings render the
// same catalog (#51), so a page cannot appear in one and be missing from the
// other, and neither has an opinion about which admin tier owns a setting -
// that is a scope switch on the page.
export const Route = createFileRoute("/settings")({
  component: () => (
    <SettingsFilterProvider>
      <SettingsLayout />
    </SettingsFilterProvider>
  ),
})

const linkCls =
  "block rounded px-2 py-1 text-sm text-muted-foreground hover:bg-muted/50 hover:text-foreground"
const activeLinkCls =
  "block rounded px-2 py-1 text-sm font-medium bg-muted text-foreground"

function SettingsLayout() {
  const held = useSettingsScopes()
  const { query, setQuery } = useSettingsFilter()
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  // One place titles the tab for every child page, so no settings page
  // carries its own usePageTitle call.
  usePageTitle(
    SETTINGS_PAGES.find((p) => pathname === p.to)?.label ?? "Settings"
  )
  useCardLink()

  const pages = visiblePages(held)
  const groups = groupedPages(pages)
  // A site's own IT has one page: no menu of one around it.
  const alone = pages.length < 2

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex h-14 shrink-0 [scrollbar-width:none] items-center gap-3 overflow-x-auto border-b border-border px-4 lg:px-6 [&::-webkit-scrollbar]:hidden [&>*]:shrink-0">
        {alone ? (
          <span className="text-base font-semibold">Settings</span>
        ) : (
          <Link to="/settings" className="text-base font-semibold">
            Settings
          </Link>
        )}
        {/* Mobile: horizontal scrollable strip (the sidebar is lg-only). */}
        {!alone && (
          <nav className="flex items-center gap-1 lg:hidden">
            {pages.map((page) => (
              <Link
                key={page.key}
                to={page.to}
                className={
                  "shrink-0 rounded px-2.5 py-1 text-sm whitespace-nowrap " +
                  (pathname === page.to
                    ? "bg-muted font-medium text-foreground"
                    : "text-muted-foreground hover:bg-muted/50 hover:text-foreground")
                }
              >
                {page.label}
              </Link>
            ))}
          </nav>
        )}
      </header>
      <div className="flex min-h-0 flex-1">
        {!alone && (
          <aside className="hidden h-full w-56 shrink-0 flex-col gap-3 overflow-y-auto border-r border-border bg-background p-4 lg:flex">
            <SettingsSearch />
            {query.trim().length > 1 ? (
              <SettingsHits onPick={() => setQuery("")} />
            ) : (
              <nav className="space-y-4">
                {groups.map((group) => (
                  <div key={group.key}>
                    <h3 className="mb-1.5 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
                      {group.label}
                    </h3>
                    <ul className="space-y-0.5">
                      {group.pages.map((page) => (
                        <li key={page.key}>
                          <Link
                            to={page.to}
                            className={
                              pathname === page.to ? activeLinkCls : linkCls
                            }
                          >
                            {page.label}
                          </Link>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
                <div>
                  <h3 className="mb-1.5 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
                    Only for you
                  </h3>
                  <Link to="/preferences" className={linkCls}>
                    Preferences
                  </Link>
                </div>
              </nav>
            )}
          </aside>
        )}
        <div className="min-h-0 flex-1 overflow-auto p-4 lg:p-6">
          <div data-settings-page>
            <SettingsPageContext.Provider
              value={SETTINGS_PAGES.find((p) => p.to === pathname)?.key ?? null}
            >
              <Outlet />
            </SettingsPageContext.Provider>
          </div>
        </div>
      </div>
    </div>
  )
}

/** What the search found, in the place of the page list. */
function SettingsHits({ onPick }: { onPick: () => void }) {
  const hits = useSettingsHits()
  if (!hits.length)
    return <p className="px-2 text-xs text-muted-foreground">Nothing found.</p>
  return (
    <ul aria-label="Found settings" className="space-y-0.5">
      {hits.map((hit) => (
        <li key={hit.key}>
          <HitLink hit={hit} onPick={onPick}>
            <span className="block text-sm">{hit.label}</span>
            <span className="block truncate text-[11px] text-muted-foreground">
              {hit.where}
            </span>
          </HitLink>
        </li>
      ))}
    </ul>
  )
}

/** A found setting: a link, or the window it opens. */
function HitLink({
  hit,
  onPick,
  children,
}: {
  hit: SettingsHit
  onPick: () => void
  children: ReactNode
}) {
  const cls = "block w-full rounded px-2 py-1 text-left hover:bg-muted/50"
  const { target, opens } = hit
  return target ? (
    <Link {...target} onClick={onPick} className={cls}>
      {children}
    </Link>
  ) : (
    <button
      type="button"
      className={cls}
      onClick={() => {
        onPick()
        if (opens) OPEN_SETTING[opens]()
      }}
    >
      {children}
    </button>
  )
}
