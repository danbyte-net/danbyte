import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import type { ReactNode, RefObject } from "react"
import { ChevronsLeft, Funnel, ListTree } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Kbd } from "@/components/ui/kbd"
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover"
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import {
  setFilterPanel,
  useFilterPanel,
  useFloatingFilters,
} from "@/lib/filter-panel"
import { cn } from "@/lib/utils"

// ─── Showing and hiding the panel beside a table (#589) ──────────────────
//
//   <FilterPanelScope rail={rail}>
//     {rail}
//     <FiltersButton /> … the table
//   </FilterPanelScope>
//
// The scope is what lets a panel be hidden at all: the panel (`FilterRail`, or
// the prefix tree) reports to it how many filters are on and how to clear
// them, and `FiltersButton` - which every scope must draw - says so while the
// panel is hidden. A panel outside a scope always shows, so no page can end up
// with filters that act and no way to see them.

/** What a panel tells the button beside its table. */
export interface PanelReport {
  kind: "filters" | "tree"
  /** How many filters are on. */
  active: number
  /** How many are on once the panel is out of sight, when that is more: what
   * the panel itself says while it shows. */
  hiddenActive?: number
  onClear: () => void
}

interface PanelScope {
  /** On screen: beside the table, or open over it. */
  shown: boolean
  /** Floating filters: never beside the table. */
  floating: boolean
  button: RefObject<HTMLButtonElement | null>
  report: (panel: PanelReport | null) => void
  panel: { kind: PanelReport["kind"]; active: number } | null
  /** The button's click: the panel, or its sheet in a narrow window. */
  toggle: () => void
  clear: () => void
  /** The table draws the button in its own bar. */
  inTable: boolean
}

const ScopeContext = createContext<PanelScope | null>(null)

/** Set where the panel is drawn over the page: the narrow window's sheet,
 * which a pick in the tree closes, or floating over the table. */
interface Overlay {
  onPicked?: () => void
}
const OverlayContext = createContext<Overlay | null>(null)
const FLOATING: Overlay = {}

/** Below this the panel has no room beside the table (`lg`). */
const WIDE = "(min-width: 1024px)"

const isWide = () =>
  typeof window.matchMedia !== "function" || window.matchMedia(WIDE).matches

const NAMES = { filters: "filters", tree: "tree" } as const

/** Keys that belong to what has the focus: a field, a menu, a dialog. */
function keepsKeys(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false
  return (
    /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) ||
    el.isContentEditable ||
    // The floating filters are a dialog too, and the key closes them.
    !!el
      .closest(
        '[contenteditable="true"],[role="menu"],[role="listbox"],[role="combobox"],[role="dialog"],[role="alertdialog"]'
      )
      ?.matches(":not([data-filter-float])")
  )
}

/** Where the floating panel starts: under the button, and under the rows of
 * controls next to it (a search box on its own line), so it covers the table
 * only. Scrolled past them, at the top of what is in view. */
function floatSpot(button: HTMLElement): DOMRect {
  const at = button.getBoundingClientRect()
  let y = at.bottom
  for (const row of document.querySelectorAll("[data-list-tools]")) {
    const r = row.getBoundingClientRect()
    if (r.height > 0 && r.top < y + 24 && r.bottom > y) y = r.bottom
  }
  const pane = button.closest("[data-list-body]") ?? button.closest("main")
  return new DOMRect(
    at.left,
    Math.max(y, pane?.getBoundingClientRect().top ?? 0),
    0,
    0
  )
}

/** A checkbox or a slider is an input nobody types in. */
function isTickbox(el: EventTarget | null): boolean {
  return (
    el instanceof HTMLInputElement &&
    /^(checkbox|radio|range|button)$/.test(el.type)
  )
}

/** Not on the first control in a panel that opens: its tooltip would too. */
function focusItself(e: Event) {
  e.preventDefault()
  if (e.currentTarget instanceof HTMLElement) e.currentTarget.focus()
}

export function FilterPanelScope({
  rail,
  inTable = false,
  startClosed = false,
  children,
}: {
  /** The panel, for the narrow window's sheet. */
  rail: ReactNode
  /** No toolbar of its own here: the `DataTable` inside draws the button. */
  inTable?: boolean
  /** A short table opens without the panel, whatever the other lists do; the
   * button then shows and hides it here only. Read once, when it opens. */
  startClosed?: boolean
  children: ReactNode
}) {
  const docked = useFilterPanel()
  const floating = useFloatingFilters()
  const [open, setOpen] = useState(false)
  const [own, setOwn] = useState<boolean | null>(startClosed ? false : null)
  const shown = floating ? open : (own ?? docked)
  const button = useRef<HTMLButtonElement>(null)
  const spot = useRef({ getBoundingClientRect: () => new DOMRect() })
  const cameFrom = useRef<Element | null>(null)
  const [panel, setPanel] = useState<PanelScope["panel"]>(null)
  const [sheet, setSheet] = useState(false)
  const onClear = useRef<() => void>(() => {})

  const report = useCallback((next: PanelReport | null) => {
    if (next) onClear.current = next.onClear
    setPanel((cur) =>
      cur?.kind === next?.kind && cur?.active === next?.active
        ? cur
        : next && { kind: next.kind, active: next.active }
    )
  }, [])
  const clear = useCallback(() => onClear.current(), [])
  const toggle = useCallback(() => {
    if (!isWide()) return setSheet((s) => !s)
    if (!floating && own !== null) return setOwn(!own)
    if (!floating) return setFilterPanel(!shown)
    if (!shown && button.current) {
      const rect = floatSpot(button.current)
      spot.current = { getBoundingClientRect: () => rect }
      cameFrom.current = document.activeElement
    }
    setOpen(!shown)
  }, [shown, floating, own])

  const has = panel !== null
  useEffect(() => {
    if (!has) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "f" || !e.shiftKey) return
      if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return
      if (e.defaultPrevented) return
      if (keepsKeys(e.target) && !isTickbox(e.target)) return
      e.preventDefault()
      toggle()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [has, toggle])

  const scope = useMemo<PanelScope>(
    () => ({
      shown,
      floating,
      button,
      report,
      panel,
      toggle,
      clear,
      inTable,
    }),
    [shown, floating, report, panel, toggle, clear, inTable]
  )
  return (
    <ScopeContext.Provider value={scope}>
      {children}
      {floating && (
        <Popover open={open && has} onOpenChange={setOpen}>
          <PopoverAnchor virtualRef={spot} />
          <PopoverContent
            data-filter-float
            aria-label={panel?.kind === "tree" ? "Tree" : "Filters"}
            align="start"
            sideOffset={8}
            avoidCollisions={false}
            collisionPadding={12}
            onOpenAutoFocus={focusItself}
            onCloseAutoFocus={(e) => {
              e.preventDefault()
              // Closed by a click elsewhere, the focus is already there.
              const now = document.activeElement
              if (now && now !== document.body) return
              if (cameFrom.current instanceof HTMLElement)
                cameFrom.current.focus({ preventScroll: true })
            }}
            onInteractOutside={(e) => {
              const t = e.target
              if (t instanceof Element && t.closest("[data-filter-button]"))
                e.preventDefault()
            }}
            className="max-h-(--radix-popover-content-available-height) w-64 gap-0 overflow-hidden bg-background p-0"
          >
            <OverlayContext.Provider value={FLOATING}>
              {rail}
            </OverlayContext.Provider>
          </PopoverContent>
        </Popover>
      )}
      <Sheet open={sheet} onOpenChange={setSheet}>
        <SheetContent
          side="left"
          aria-describedby={undefined}
          onOpenAutoFocus={focusItself}
          className="w-80 gap-0 overflow-hidden p-0"
        >
          <SheetTitle className="sr-only">
            {panel?.kind === "tree" ? "Tree" : "Filters"}
          </SheetTitle>
          <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
            <OverlayContext.Provider
              value={{ onPicked: () => setSheet(false) }}
            >
              {rail}
            </OverlayContext.Provider>
          </div>
        </SheetContent>
      </Sheet>
    </ScopeContext.Provider>
  )
}

/**
 * For a panel: reports its filters to the scope around it, and says where it
 * is drawn. `hidden` is the panel kept mounted but out of sight, `overlay` the
 * one over the page.
 */
export function useFilterPanelSide({
  kind,
  active: visibleActive,
  hiddenActive = visibleActive,
  onClear,
}: PanelReport): {
  hidden: boolean
  overlay: Overlay | null
  /** With a button that shows and hides it. */
  headed: boolean
} {
  const scope = useContext(ScopeContext)
  const overlay = useContext(OverlayContext)
  const report = overlay ? undefined : scope?.report
  const active = scope?.shown ? visibleActive : hiddenActive
  // Every render, so the button always clears what is on now.
  useLayoutEffect(() => {
    report?.({ kind, active, onClear })
  })
  useLayoutEffect(() => {
    if (!report) return
    return () => report(null)
  }, [report])
  return {
    hidden: !overlay && !!scope && (scope.floating || !scope.shown),
    overlay,
    headed: !!scope,
  }
}

/** The « in a panel's head. Nothing where the panel cannot be hidden. */
export function HidePanelButton({ kind }: { kind: PanelReport["kind"] }) {
  const scope = useContext(ScopeContext)
  const overlay = useContext(OverlayContext)
  if (!scope || overlay) return null
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label={`Hide ${NAMES[kind]}`}
          onClick={scope.toggle}
          className="-mr-1 ml-auto text-muted-foreground"
        >
          <ChevronsLeft />
        </Button>
      </TooltipTrigger>
      <TooltipContent side="right" variant="default">
        Hide {NAMES[kind]} <Kbd>Shift+F</Kbd>
      </TooltipContent>
    </Tooltip>
  )
}

/**
 * The button that shows and hides the panel, first in the row over a table.
 * Its badge is how many filters are on; while the panel is hidden, Clear
 * stands next to it. `pending` holds its place on a list whose panel comes
 * with the rows.
 */
export function FiltersButton({
  pending = false,
  className,
}: {
  pending?: boolean
  className?: string
}) {
  const scope = useContext(ScopeContext)
  if (!scope || (!scope.panel && !pending)) return null
  const { kind, active } = scope.panel ?? { kind: "filters", active: 0 }
  const Icon = kind === "tree" ? ListTree : Funnel
  return (
    <>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            ref={scope.button}
            data-filter-button
            variant="outline"
            size="sm"
            aria-expanded={scope.shown}
            aria-keyshortcuts="Shift+F"
            onClick={scope.toggle}
            className={cn("gap-1.5", className)}
          >
            <Icon className="h-3.5 w-3.5 text-muted-foreground" />
            {kind === "tree" ? "Tree" : "Filters"}
            {active > 0 && (
              <Badge
                variant="secondary"
                className="num h-4 px-1.5"
                aria-label={`${active} on`}
              >
                {active}
              </Badge>
            )}
          </Button>
        </TooltipTrigger>
        <TooltipContent side="bottom" variant="default">
          {scope.shown ? "Hide" : "Show"} {NAMES[kind]} <Kbd>Shift+F</Kbd>
        </TooltipContent>
      </Tooltip>
      {active > 0 && (
        <Button
          data-filter-button
          variant="ghost"
          size="sm"
          aria-label="Clear filters"
          onClick={scope.clear}
          className={cn(
            "-ml-1 px-2 text-muted-foreground",
            // Shown, each filter clears itself in the panel.
            scope.shown && !scope.floating && "lg:hidden",
            className
          )}
        >
          Clear
        </Button>
      )}
    </>
  )
}

/** The button, for a table that draws it in its own bar. */
export function useTablePanelButton(): ReactNode {
  const scope = useContext(ScopeContext)
  return scope?.inTable && scope.panel ? <FiltersButton /> : null
}
