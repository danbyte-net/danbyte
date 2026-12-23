import { countText } from "@/lib/tab-count"
import { cn } from "@/lib/utils"

export interface SegmentedTab<V extends string = string> {
  value: V
  label: React.ReactNode
  /** Optional trailing count, rendered muted (e.g. row counts on a tab). */
  count?: number | string | null
  /** What a scan found here and nobody accepted yet: "2 · 5 found". */
  found?: number
  /** A small mark after the label (a drift dot). */
  marker?: React.ReactNode
}

/**
 * The canonical Danbyte tab control - a segmented row of buttons where the
 * active tab fills with `bg-muted`. This is the single source of truth for tab
 * styling across the app (list pages, detail pages, section nav). Pages own
 * their own panels; this component only renders the bar and reports changes.
 *
 * It deliberately replaces the older Radix underline tabs so every tabbed
 * surface looks identical.
 */
export function SegmentedTabs<V extends string = string>({
  items,
  value,
  onValueChange,
  className,
  wrap = false,
  label,
}: {
  items: readonly SegmentedTab<V>[]
  value: V
  onValueChange: (value: V) => void
  className?: string
  /** Wrap onto multiple rows instead of scrolling horizontally. Use in narrow
   * containers (e.g. a popover column) where a scrolling strip would push the
   * last option out of sight. */
  wrap?: boolean
  /** Names the strip for screen readers ("Status views"). */
  label?: string
}) {
  return (
    // min-w-0 lets the strip shrink inside flex rows; the overflow then
    // scrolls INSIDE the nav (swipeable on touch, scrollbar hidden) instead
    // of escalating to the page and dragging the whole layout sideways.
    <nav
      aria-label={label}
      className={cn(
        "flex min-w-0 items-center gap-1",
        wrap
          ? "flex-wrap"
          : "[scrollbar-width:none] overflow-x-auto [&::-webkit-scrollbar]:hidden",
        className
      )}
    >
      {items.map((it) => {
        const active = it.value === value
        return (
          <button
            key={it.value}
            type="button"
            onClick={() => onValueChange(it.value)}
            aria-current={active ? "page" : undefined}
            className={cn(
              "inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md px-3 text-[13px] font-medium whitespace-nowrap transition-colors",
              active
                ? "bg-muted text-foreground"
                : "text-muted-foreground hover:bg-muted/60 hover:text-foreground"
            )}
          >
            {it.label}
            {it.marker}
            {countText(it) && (
              <span className="text-[11px] text-muted-foreground/70 tabular-nums">
                {countText(it)}
              </span>
            )}
          </button>
        )
      })}
    </nav>
  )
}
