import * as React from "react"
import { Link, useRouterState } from "@tanstack/react-router"
import { Bookmark, ChevronsLeft, ChevronsRight, Pin } from "lucide-react"
import { toast } from "sonner"

import {
  DASHBOARD,
  EntryIcon,
  FavoritesSection,
  SectionMenu,
  SectionPages,
  TenantSwitcher,
  UserMenu,
  activeNavUrl,
  navPath,
  sectionUrls,
  useSidebarLayout,
  useSidebarModel,
} from "@/components/app-sidebar"
import type { SidebarEntry, SidebarSection } from "@/components/app-sidebar"
import { SiteSwitcher } from "@/components/site-switcher"
import { Button } from "@/components/ui/button"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
} from "@/components/ui/sidebar"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { useMenuLook } from "@/lib/menu-look"
import { setSidePanel, useSidePanel } from "@/lib/side-panel"
import {
  moveToBottom,
  moveToMain,
  placeSidebar,
  setHidden,
} from "@/lib/sidebar-layout"
import type { SidebarLayout } from "@/lib/sidebar-layout"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { cn } from "@/lib/utils"

// ─── The menu in two columns (#589) ──────────────────────────────────────
//
// The sections, and beside them the pages of the one picked. Nothing opens or
// closes by itself: the pages stay until they are folded away, and folded they
// open over the content on a click and close on the next. Folding and the
// sections kept open together are remembered per browser (lib/side-panel).
//
// Both menus draw `useSidebarModel()` with the user's layout on top; this one
// has the bottom part too (`placeSidebar`).

const FAVORITES = "favorites"

/** The row of a section, or its pages. Compared as text: a plugin's section id
 * holds its name, which a selector would have to escape. */
const byId = (
  root: HTMLElement | null,
  key: "section" | "pages",
  id: string | undefined
) =>
  [...(root?.querySelectorAll<HTMLElement>(`[data-${key}]`) ?? [])].find(
    (el) => el.dataset[key] === id
  )

/** A low window has no height to split: the column scrolls as one list. */
const LOW_FRAME = "[@media(max-height:699px)]:overflow-y-auto no-scrollbar"
const LOW_PART =
  "[@media(max-height:699px)]:max-h-none [@media(max-height:699px)]:flex-none [@media(max-height:699px)]:overflow-visible!"

// The row whose pages show stays marked under the pointer.
const ROW =
  "text-[13px] font-medium data-active:hover:bg-sidebar-band menu-compact:h-6.5 menu-compact:py-0"

export function SidePanelMenu(props: React.ComponentProps<typeof Sidebar>) {
  const { spacing } = useMenuLook()
  const { values: prefs } = useUserPrefs()
  const oneOpen = prefs.nav_one_open === true
  const { folded, kept: stored } = useSidePanel()
  const pathname = navPath(
    useRouterState({ select: (s) => s.location.pathname })
  )

  const model = useSidebarModel()
  const { layout, save } = useSidebarLayout()
  const placed = placeSidebar<SidebarEntry, SidebarSection>(model, layout)
  const all = [
    ...placed.main,
    ...placed.bottom.flatMap((r) => (r.kind === "section" ? [r.section] : [])),
  ]
  const activeUrl = activeNavUrl(pathname, [
    ...all.flatMap(sectionUrls),
    ...placed.bottom.flatMap((r) => (r.kind === "page" ? [r.item.url] : [])),
  ])
  const isPage = (u: string) => u === activeUrl
  const here = all.find((s) => sectionUrls(s).some(isPage))?.id

  // The section whose pages show. Going to a page of another section, by
  // whatever way, shows that one; a page of none leaves it as it is.
  const [picked, setPicked] = React.useState<string | undefined>(here)
  const lastHere = React.useRef(here)
  React.useEffect(() => {
    if (here && here !== lastHere.current) setPicked(here)
    lastHere.current = here
  }, [here])
  const shownId =
    picked === FAVORITES || all.some((s) => s.id === picked)
      ? picked
      : (here ?? all.at(0)?.id)

  // Folded, the pages come over the content until one is picked.
  const [over, setOver] = React.useState(false)
  const visible = !folded || over
  React.useEffect(() => setOver(false), [pathname])

  const columns = React.useRef<HTMLDivElement>(null)
  const panel = React.useRef<HTMLDivElement>(null)
  const rowOf = (id: string | undefined) => byId(columns.current, "section", id)
  const close = React.useCallback((focusRow: boolean) => {
    setOver(false)
    if (focusRow) rowOf(shownRef.current)?.focus()
  }, [])
  const shownRef = React.useRef(shownId)
  shownRef.current = shownId

  // Over the content: Escape, or a click outside both columns, closes it.
  React.useEffect(() => {
    if (!over) return
    const inMenu = (t: EventTarget | null) =>
      t instanceof Node &&
      (!!columns.current?.contains(t) || !!panel.current?.contains(t))
    const onDown = (e: PointerEvent) => {
      const t = e.target
      // A menu or dialog the columns opened is part of them.
      if (
        inMenu(t) ||
        (t instanceof Element &&
          t.closest(
            '[data-radix-popper-content-wrapper],[role="dialog"],[data-slot="dialog-overlay"]'
          ))
      )
        return
      close(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return
      if (!inMenu(e.target) && e.target !== document.body) return
      close(true)
    }
    document.addEventListener("pointerdown", onDown)
    document.addEventListener("keydown", onKey)
    return () => {
      document.removeEventListener("pointerdown", onDown)
      document.removeEventListener("keydown", onKey)
    }
  }, [over, close])

  const pick = (id: string) => {
    if (folded) setOver(!(over && shownId === id))
    setPicked(id)
  }

  // Sections side by side in the panel, for work across them - not with "One
  // menu category open at a time". The floating panel shows one.
  const kept = oneOpen || folded ? [] : stored
  const inPanel = all.filter((s) => s.id === shownId || kept.includes(s.id))
  const keep = (id: string, on: boolean) =>
    setSidePanel({
      kept: on ? [...stored, id] : stored.filter((k) => k !== id),
    })

  // The picked section comes to the top when several share the panel.
  React.useLayoutEffect(() => {
    const el = byId(panel.current, "pages", shownId)
    if (el && panel.current)
      panel.current.scrollTop = inPanel.length > 1 ? el.offsetTop : 0
    // Only on a pick: from there it scrolls by hand.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shownId, over])

  const saveWithUndo = (next: SidebarLayout, said: string) => {
    const before = layout
    save(next)
    toast.success(said, {
      action: { label: "Undo", onClick: () => save(before) },
    })
  }
  const bottomIds = placed.bottom.map((r) => r.id)

  // Up and down within a column, right into the pages, left back.
  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const from = e.target as HTMLElement
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return
    if (!e.currentTarget.contains(from)) return
    const inPages = e.currentTarget === panel.current
    if (e.key === "ArrowLeft" && inPages) {
      e.preventDefault()
      rowOf(shownId)?.focus()
      return
    }
    if (e.key === "ArrowRight" && !inPages) {
      const id = from.dataset.section
      if (!id) return
      e.preventDefault()
      setPicked(id)
      if (folded) setOver(true)
      // The pages are drawn by then.
      requestAnimationFrame(() => {
        const pages = byId(panel.current, "pages", id)
        const target =
          pages?.querySelector<HTMLElement>('[data-active="true"]') ??
          pages?.querySelector<HTMLElement>('[data-sidebar="menu-button"]')
        target?.focus()
      })
      return
    }
    const rows = [
      ...e.currentTarget.querySelectorAll<HTMLElement>(
        '[data-menu-rows] [data-sidebar="menu-button"]'
      ),
    ]
    const at = rows.indexOf(from)
    if (at < 0) return
    const to = {
      ArrowDown: at + 1,
      ArrowUp: at - 1,
      Home: 0,
      End: rows.length - 1,
    }[e.key]
    if (to === undefined) return
    e.preventDefault()
    rows[Math.max(0, Math.min(rows.length - 1, to))].focus()
  }

  const sectionRow = (section: SidebarSection, atBottom: boolean) => (
    <SectionRow
      key={section.id}
      id={section.id}
      label={section.label}
      icon={section.icon}
      current={section.id === here}
      open={visible && section.id === shownId}
      onPick={() => pick(section.id)}
      menu={{
        onHide: () =>
          saveWithUndo(
            setHidden(layout, section.id, true),
            `${section.label} hidden`
          ),
        atBottom,
        onMove: () =>
          saveWithUndo(
            (atBottom ? moveToMain : moveToBottom)(
              layout,
              bottomIds,
              section.id
            ),
            atBottom
              ? `${section.label} moved up`
              : `${section.label} is at the bottom`
          ),
      }}
    />
  )

  return (
    <>
      <Sidebar
        collapsible="icon"
        {...props}
        className="px-0 group-data-[collapsible=icon]:px-2"
      >
        <div
          ref={columns}
          className="contents"
          data-menu-spacing={spacing}
          onKeyDown={onKeyDown}
        >
          <SidebarHeader className="menu-compact:gap-0.5 menu-compact:py-1">
            <TenantSwitcher narrow />
            <SiteSwitcher />
          </SidebarHeader>
          <nav
            aria-label="Sections"
            data-menu-rows
            className={cn("flex min-h-0 flex-1 flex-col", LOW_FRAME)}
          >
            <SidebarContent className={cn("p-2", LOW_PART)}>
              <SidebarMenu className="menu-compact:gap-0.5">
                <SectionRow
                  id={FAVORITES}
                  label="Favorites"
                  icon={Bookmark}
                  current={false}
                  open={visible && shownId === FAVORITES}
                  onPick={() => pick(FAVORITES)}
                />
                <LinkRow entry={DASHBOARD} active={pathname === "/"} />
                {placed.main.map((s) => sectionRow(s, false))}
              </SidebarMenu>
            </SidebarContent>
            {placed.bottom.length > 0 && (
              <SidebarMenu
                data-sidebar="bottom"
                className={cn(
                  "no-scrollbar max-h-1/2 shrink-0 overflow-y-auto border-t border-sidebar-border p-2 menu-compact:gap-0.5",
                  LOW_PART
                )}
              >
                {placed.bottom.map((r) =>
                  r.kind === "section" ? (
                    sectionRow(r.section, true)
                  ) : (
                    <LinkRow
                      key={r.id}
                      entry={r.item}
                      active={isPage(r.item.url)}
                    />
                  )
                )}
              </SidebarMenu>
            )}
          </nav>
          <SidebarFooter className="menu-compact:py-1">
            <SidebarMenu>
              <SidebarMenuItem>
                <UserMenu />
              </SidebarMenuItem>
            </SidebarMenu>
          </SidebarFooter>
          <SidebarRail />
        </div>
      </Sidebar>

      {visible && (
        <div
          className={cn(
            "relative hidden h-svh shrink-0 md:block",
            folded ? "z-30 w-0" : "w-46"
          )}
          data-menu-spacing={spacing}
        >
          <div
            ref={panel}
            onKeyDown={onKeyDown}
            className={cn(
              // Its own layer: scrolling beside the rounded page, Chrome left
              // the page's corner unpainted.
              "absolute inset-y-0 left-0 no-scrollbar w-46 overflow-y-auto border-l border-sidebar-border bg-sidebar pb-2 text-sidebar-foreground will-change-transform",
              folded && "border-r shadow-md"
            )}
          >
            {/* One place for the button, whichever section scrolls under it. */}
            <div className="sticky top-0 z-20 h-0">
              <PanelButton
                label={folded ? "Unfold pages" : "Fold pages away"}
                onClick={() => {
                  setSidePanel({ folded: !folded })
                  setOver(false)
                  rowOf(shownId)?.focus()
                }}
                className="absolute top-3 right-2"
              >
                {folded ? <ChevronsRight /> : <ChevronsLeft />}
              </PanelButton>
            </div>
            {shownId === FAVORITES && (
              <div data-pages={FAVORITES} data-menu-rows className="pt-2">
                <FavoritesSection labelClassName="pr-8" />
              </div>
            )}
            {inPanel.map((s) => (
              <nav
                key={s.id}
                aria-label={s.label}
                data-pages={s.id}
                data-menu-rows
                className="px-2"
              >
                <div className="sticky top-0 z-10 flex h-12 items-center gap-1 bg-sidebar pr-7 pl-2 menu-compact:h-10">
                  <h2 className="min-w-0 truncate text-sm font-semibold">
                    {s.label}
                  </h2>
                  {!oneOpen && !folded && (
                    <PanelButton
                      label={
                        stored.includes(s.id)
                          ? "Stop keeping open"
                          : "Keep open"
                      }
                      pressed={stored.includes(s.id)}
                      onClick={() => keep(s.id, !stored.includes(s.id))}
                      className="ml-auto"
                    >
                      <Pin
                        className={cn(
                          stored.includes(s.id) &&
                            "fill-current text-foreground"
                        )}
                      />
                    </PanelButton>
                  )}
                </div>
                <SectionPages
                  section={s}
                  isPage={isPage}
                  onPick={() => setOver(false)}
                  markClassName="before:-left-2"
                />
              </nav>
            ))}
          </div>
        </div>
      )}
    </>
  )
}

function PanelButton({
  label,
  pressed,
  className,
  ...props
}: {
  label: string
  pressed?: boolean
} & React.ComponentProps<typeof Button>) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label={label}
          aria-pressed={pressed}
          className={cn("text-muted-foreground", className)}
          {...props}
        />
      </TooltipTrigger>
      <TooltipContent side="right" variant="default">
        {label}
      </TooltipContent>
    </Tooltip>
  )
}

function SectionRow({
  id,
  label,
  icon: Icon,
  current,
  open,
  onPick,
  menu,
}: {
  id: string
  label: string
  icon: React.ComponentType<{ className?: string }>
  /** Holds the page on screen. */
  current: boolean
  /** Its pages show. */
  open: boolean
  onPick: () => void
  menu?: { onHide: () => void; atBottom: boolean; onMove: () => void }
}) {
  const [menuOpen, setMenuOpen] = React.useState(false)
  return (
    <SidebarMenuItem
      className={cn(
        "group/band",
        current &&
          "before:absolute before:inset-y-1 before:-left-2 before:w-[3px] before:rounded-full before:bg-sidebar-primary"
      )}
      onContextMenu={
        menu
          ? (e) => {
              e.preventDefault()
              setMenuOpen(true)
            }
          : undefined
      }
    >
      <SidebarMenuButton
        type="button"
        data-section={id}
        aria-expanded={open}
        tooltip={label}
        isActive={open}
        onClick={onPick}
        className={ROW}
      >
        <Icon className="opacity-80" />
        <span>{label}</span>
      </SidebarMenuButton>
      {menu && (
        <div className="absolute inset-y-0 right-1.5 flex items-center group-data-[collapsible=icon]:hidden">
          <SectionMenu
            label={label}
            open={menuOpen}
            onOpenChange={setMenuOpen}
            className="rounded-sm bg-sidebar-accent group-hover/band:opacity-100"
            {...menu}
          />
        </div>
      )}
    </SidebarMenuItem>
  )
}

/** A page with a row among the sections: the dashboard, or one kept at the
 * bottom. */
function LinkRow({ entry, active }: { entry: SidebarEntry; active: boolean }) {
  return (
    <SidebarMenuItem
      className={cn(
        active &&
          "before:absolute before:inset-y-1 before:-left-2 before:w-[3px] before:rounded-full before:bg-sidebar-primary"
      )}
    >
      <SidebarMenuButton
        asChild
        tooltip={entry.title}
        isActive={active}
        className={ROW}
      >
        <Link
          to={entry.url as never}
          activeOptions={{ exact: entry.url === "/" }}
        >
          <EntryIcon entry={entry} className="opacity-80" />
          <span>{entry.title}</span>
        </Link>
      </SidebarMenuButton>
    </SidebarMenuItem>
  )
}
