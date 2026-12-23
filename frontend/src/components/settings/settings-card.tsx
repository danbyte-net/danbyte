import {
  Children,
  createContext,
  isValidElement,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react"

import { PageGate } from "@/components/change-sets/write-gate"
import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { CARD_GAP, arrangeCards, columnsFor } from "@/lib/card-columns"
import { cardAnchor } from "@/lib/card-anchor"
import { cn } from "@/lib/utils"
import { OwnValues } from "@/components/settings/own-values"
import type { OwnGroup } from "@/components/settings/own-values"

/**
 * The settings surface primitives.
 *
 * Three problems these fix:
 *
 * 1. **Wasted width.** Settings pages were pinned to `max-w-2xl` inside a
 *    full-width shell, so ~70% of a wide screen was empty. `SettingsGrid` lays
 *    cards out in balanced columns instead - the width gets used without any
 *    single form row growing to an unreadable 2000px.
 * 2. **Ambiguous saves.** One "Save" at the bottom of a long page gave no clue
 *    which of the six things above it were about to be written. A `SettingsCard`
 *    owns its own footer save, scoped to that card and labelled with it, and
 *    only lights up when that card is dirty.
 * 3. **Two cards drawing one box.** `OverrideCard` was a second component with
 *    the same border, radius and header, differing only by an inherit switch.
 *    That switch is the more useful card, so it lives here as `inherit` and
 *    `OverrideCard` is a thin alias (#51).
 */
export function SettingsGrid({
  children,
  className,
}: {
  children: React.ReactNode
  className?: string
}) {
  const root = useRef<HTMLDivElement>(null)
  const cards = Children.toArray(children)
  const [layout, setLayout] = useState<GridLayout | null>(null)
  // Someone is at work in the cards: they may grow and shrink from here, but
  // none moves to another column under the pointer.
  const settled = useRef(false)

  const measure = useCallback(() => {
    const el = root.current
    if (!el || el.clientWidth === 0) return // a hidden tab
    const heights = [...el.children].map((c) =>
      Math.ceil(c.firstElementChild?.getBoundingClientRect().height ?? 0)
    )
    const room = columnsFor(el.clientWidth)
    setLayout((was) => {
      const stay =
        settled.current &&
        was?.room === room &&
        was.columns.length === heights.length
      const next = {
        room,
        heights,
        ...(stay
          ? { count: was.count, columns: was.columns }
          : arrangeCards(heights, room)),
      }
      return JSON.stringify(next) === JSON.stringify(was) ? was : next
    })
  }, [])

  useLayoutEffect(() => {
    const el = root.current
    if (!el || typeof ResizeObserver === "undefined") return
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    for (const c of el.children)
      if (c.firstElementChild) ro.observe(c.firstElementChild)
    return () => ro.disconnect()
  }, [measure, cards.length])

  const next = new Array<number>(layout?.count ?? 1).fill(1)
  const settle = () => {
    settled.current = true
  }
  return (
    // One grid of 1 px rows: every card stays where it is in the document and
    // only its cell changes, so nothing in it is lost when the columns do.
    //
    // The last row's gap stays inside the grid; `-mb-4` takes it out again.
    <div
      ref={root}
      data-settings-grid
      onPointerDownCapture={settle}
      onKeyDownCapture={settle}
      className={cn(
        "-mb-4 grid gap-x-4",
        // Forms on their own do not run across a wide screen.
        layout?.count === 1 && "max-w-[62.5rem]",
        className
      )}
      style={
        layout
          ? {
              gridTemplateColumns: `repeat(${layout.count}, minmax(0, 1fr))`,
              gridAutoRows: "1px",
            }
          : undefined
      }
    >
      {cards.map((card, i) => {
        let cell: React.CSSProperties | undefined
        const h = layout?.heights.at(i)
        if (layout && h !== undefined) {
          const c = layout.columns[i]
          const rows = h > 0 ? h + CARD_GAP : 0
          cell = {
            gridColumn: c + 1,
            gridRow: `${next[c]} / span ${rows || 1}`,
          }
          next[c] += rows
        }
        return (
          <div
            key={isValidElement(card) ? card.key : i}
            className={cn("min-w-0", !layout && "pb-4")}
            style={cell}
          >
            <div className="grid grid-cols-1 gap-4">{card}</div>
          </div>
        )
      })}
    </div>
  )
}

interface GridLayout {
  /** Columns there is room for, and how many are used. */
  room: number
  count: number
  columns: number[]
  heights: number[]
}

/** Told by every card whether it holds unsaved changes, for a page that shows
 * its cards a tab at a time. */
export const SettingsDirtyContext = createContext<
  ((card: string, dirty: boolean) => void) | null
>(null)

/** Page title + description above the grid. */
export function SettingsHeader({
  title,
  /** Rendered beside the title - an info tip, a count, a status pill. */
  badge,
  children,
}: {
  title: string
  badge?: React.ReactNode
  children?: React.ReactNode
}) {
  return (
    <div className="mb-4">
      <h1 className="flex items-center gap-1.5 text-base font-medium">
        {title}
        {badge}
      </h1>
      {children && (
        <p className="mt-1 max-w-prose text-xs text-muted-foreground">
          {children}
        </p>
      )}
    </div>
  )
}

/** What a card inherits, and whether it currently does. */
export interface SettingsInherit {
  overridden: boolean
  onChange: (v: boolean) => void
  /** What "inherit" currently means - the value it falls back to, read-only. */
  summary: React.ReactNode
  /** Defaults read "Overriding" / "Using deployment default"; a site-level
   * card inherits from the tenant, so it says so. */
  labels?: { on: string; off: string }
  /** Whose value `summary` is, shown while overriding. Default the
   * deployment's. */
  from?: string
}

/**
 * How the body lays its children out.
 *
 * - `stack` (default) - the existing `grid gap-3` of full-width fields.
 * - `rows` - label on the left, control on the right, one `SettingsRow` per
 *   setting. Labels line up into a scannable column and each row has room for
 *   its own one-line explanation, which is where the "why" goes instead of a
 *   parenthetical in the label.
 * - `plain` - padded, but no gap: one child that owns its own spacing.
 * - `flush` - no padding at all, for a list or table that draws its own
 *   edges and should meet the card's border.
 */
export type SettingsLayout = "stack" | "rows" | "plain" | "flush"

export { cardAnchor }

export function SettingsCard({
  title,
  /** Rendered beside the title (a status pill, a count). Kept separate from
   * `title` so the save label can still derive from a plain string. */
  badge,
  description,
  children,
  /** Show a footer with a save scoped to THIS card. Omit for a read-only card
   * or one whose controls save themselves. */
  onSave,
  /** Enables the save + shows the "unsaved" marker. */
  dirty,
  saving,
  /** Overrides the footer verb - default "Save <title>". */
  saveLabel,
  footer,
  /** Turns the card into an inherit/override group. */
  inherit,
  /** On a deployment's card: says which tenants have values of their own. */
  own,
  layout = "stack",
  className,
}: {
  title: string
  badge?: React.ReactNode
  description?: React.ReactNode
  children: React.ReactNode
  onSave?: () => void
  dirty?: boolean
  saving?: boolean
  saveLabel?: string
  footer?: React.ReactNode
  inherit?: SettingsInherit
  own?: OwnGroup
  layout?: SettingsLayout
  className?: string
}) {
  // Inheriting hides the controls: what a card falls back to is a fact to
  // read, not a form to fill in.
  const report = useContext(SettingsDirtyContext)
  const unsaved = !!onSave && !!dirty
  useEffect(() => {
    if (!report) return
    report(title, unsaved)
    return () => report(title, false)
  }, [report, title, unsaved])
  const inheriting = !!inherit && !inherit.overridden

  return (
    // Full-width cards (long tables) are NOT a variant here - put them after the
    // SettingsGrid instead.
    <section
      // Derived from the title so a search result can deep-link here and
      // the browser does the scrolling.
      id={cardAnchor(title)}
      className={cn(
        "scroll-mt-6 rounded-lg border border-border bg-card",
        className
      )}
    >
      <header className="flex items-start justify-between gap-4 border-b border-border px-4 py-3">
        <div className="min-w-0">
          <h2 className="flex items-center gap-2 text-sm font-semibold">
            {title}
            {badge}
          </h2>
          {description && (
            <p className="mt-0.5 text-xs text-muted-foreground">
              {description}
            </p>
          )}
          {own && <OwnValues group={own} />}
          {/* While it inherits, the body says the same. */}
          {inherit?.overridden && (
            <div className="mt-0.5 flex flex-wrap gap-x-1 text-xs text-muted-foreground">
              <span>{inherit.from ?? "Deployment"}:</span>
              {inherit.summary}
            </div>
          )}
        </div>
        {inherit && (
          <label className="flex shrink-0 items-center gap-2 pt-0.5 text-xs text-muted-foreground">
            {inherit.overridden
              ? (inherit.labels?.on ?? "Overriding")
              : (inherit.labels?.off ?? "Using deployment default")}
            <PageGate>
              <Switch
                checked={inherit.overridden}
                onCheckedChange={inherit.onChange}
              />
            </PageGate>
          </label>
        )}
      </header>

      <PageGate className="block">
        {inheriting ? (
          <div className="p-4 text-sm text-muted-foreground">
            {inherit.summary}
          </div>
        ) : layout === "rows" ? (
          <div className="divide-y divide-border">{children}</div>
        ) : layout === "flush" ? (
          <>{children}</>
        ) : layout === "plain" ? (
          <div className="p-4">{children}</div>
        ) : (
          <div className="grid gap-3 p-4">{children}</div>
        )}

        {(onSave || footer) && (
          <footer className="flex items-center gap-2 border-t border-border px-4 py-2.5">
            {footer}
            {onSave && (
              <>
                {dirty && (
                  <span className="text-[11px] text-muted-foreground">
                    Unsaved changes
                  </span>
                )}
                <Button
                  size="sm"
                  className="ml-auto"
                  disabled={!dirty || saving}
                  onClick={onSave}
                >
                  {saving
                    ? "Saving…"
                    : (saveLabel ?? `Save ${title.toLowerCase()}`)}
                </Button>
              </>
            )}
          </footer>
        )}
      </PageGate>
    </section>
  )
}

/**
 * One setting inside a `layout="rows"` card: its name on the left, its
 * control on the right.
 *
 * `hint` is where the explanation goes. Settings labels stay short and the
 * "why" gets a line of its own, rather than a parenthetical bolted onto the
 * label.
 */
export function SettingsRow({
  label,
  hint,
  /** Set when the row labels exactly one control, so clicking the label
   * focuses it. */
  htmlFor,
  children,
  className,
}: {
  label: React.ReactNode
  hint?: React.ReactNode
  htmlFor?: string
  children: React.ReactNode
  className?: string
}) {
  const Label = htmlFor ? "label" : "div"
  return (
    <div
      className={cn(
        "grid gap-1 px-4 py-3 sm:grid-cols-[minmax(0,11rem)_minmax(0,1fr)] sm:gap-4",
        className
      )}
    >
      <div className="min-w-0 sm:pt-1">
        <Label
          htmlFor={htmlFor}
          className="block text-[13px] font-medium text-foreground"
        >
          {label}
        </Label>
        {hint && <p className="mt-0.5 text-xs text-muted-foreground">{hint}</p>}
      </div>
      <div className="grid min-w-0 gap-1.5">{children}</div>
    </div>
  )
}
