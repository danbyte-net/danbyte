import { createContext, useContext, useEffect, useMemo, useState } from "react"
import { Link } from "@tanstack/react-router"
import { ArrowUpRight, EyeOff } from "lucide-react"

import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { ColorBadge } from "@/components/cells/color-badge"
import { HidePanelButton, useFilterPanelSide } from "@/components/filter-panel"
import { listCapFacetNote, useListCap } from "@/lib/list-cap"
import { cn } from "@/lib/utils"

// Shared filter-rail building blocks. Every list page uses these:
//
//   <FilterRail active={count} onClear={clearAll}>
//     <FacetGroup label="Status" options={...} selected={...} onToggle={...} />
//     ...children
//   </FilterRail>
//
// Adding a new list page = drop FilterRail + N FacetGroups in the aside.

export interface FacetOption {
  value: string
  label: string
  count: number
  /** Optional swatch color. When set, the label renders as a colored chip. */
  color?: string
  textColor?: string
  /** A page about this value - shown beside the option while it is ticked
   * (a tag's "all objects" view). */
  link?: FacetOptionLink
}

export interface FacetOptionLink {
  to: string
  params?: Record<string, string>
  search?: Record<string, string>
  label: string
}

/** The tag page's Tagged objects tab - everything carrying the tag, across
 * object types. */
export function tagObjectsLink(id: number | string): FacetOptionLink {
  return {
    to: "/tags/$id",
    params: { id: String(id) },
    search: { tab: "objects" },
    label: "All objects with this tag",
  }
}

/** A Tags facet's options from the rows: keyed by slug, most-used first, in
 * the tag's colour, with the link to everything else carrying it. */
export function tagFacetOptions<T>(
  rows: T[],
  getTags: (row: T) => {
    id: number | string
    slug: string
    name: string
    color?: string
    text_color?: string
  }[]
): FacetOption[] {
  const out = new Map<string, FacetOption>()
  for (const r of rows)
    for (const t of getTags(r)) {
      const cur = out.get(t.slug)
      if (cur) cur.count++
      else
        out.set(t.slug, {
          value: t.slug,
          label: t.name,
          count: 1,
          color: t.color || undefined,
          textColor: t.text_color || undefined,
          link: tagObjectsLink(t.id),
        })
    }
  return [...out.values()].sort((a, b) => b.count - a.count)
}

// Toggles one value in/out of a Set without mutating the original.
export function toggleInSet<T>(
  current: Set<T>,
  value: T,
  setter: (s: Set<T>) => void
) {
  const next = new Set(current)
  if (next.has(value)) next.delete(value)
  else next.add(value)
  setter(next)
}

// ─── Hidden facets (#285) ───────────────────────────────────────────────
//
// A user can hide whole facets on a list they never filter by. The list
// shell provides where that is stored (a per-list pref, like column
// layouts); without a provider - an embedded rail, a test - nothing is
// hideable and every facet shows. A hidden facet that still has a selection
// keeps showing, so no filter ever applies out of sight.

export interface FacetVisibility {
  hidden: string[]
  setHidden: (hidden: string[]) => void
}

const FacetVisibilityContext = createContext<FacetVisibility | null>(null)

export const FacetVisibilityProvider = FacetVisibilityContext.Provider

/** Labels of the facets on the current rail, so the rail can name the
 * hidden ones it offers to show again. */
const FacetLabelsContext = createContext<
  ((id: string, label: string) => void) | null
>(null)

function useFacetVisible(id: string, label: string, active: boolean) {
  const vis = useContext(FacetVisibilityContext)
  const register = useContext(FacetLabelsContext)
  useEffect(() => {
    register?.(id, label)
  }, [register, id, label])
  const hidden = !!vis?.hidden.includes(id) && !active
  const onHide = vis
    ? () => vis.setHidden([...vis.hidden.filter((h) => h !== id), id])
    : undefined
  return { hidden, onHide }
}

/** A facet's heading row: its name, a "clear" when it has a selection, and
 * a hide control when the list can store one. */
export function FacetHeading({
  label,
  onClear,
  onHide,
}: {
  label: string
  onClear?: () => void
  onHide?: () => void
}) {
  return (
    <div className="group/facet mb-1.5 flex items-center gap-1.5">
      <h3 className="text-[10px] font-semibold tracking-wide whitespace-nowrap text-muted-foreground uppercase">
        {label}
      </h3>
      {onHide && (
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label={`Hide ${label}`}
              onClick={onHide}
              className="text-muted-foreground opacity-0 group-hover/facet:opacity-100 hover:text-foreground focus-visible:opacity-100"
            >
              <EyeOff className="h-3 w-3" />
            </button>
          </TooltipTrigger>
          <TooltipContent side="right" variant="default">
            Hide filter
          </TooltipContent>
        </Tooltip>
      )}
      {onClear && (
        <button
          type="button"
          onClick={onClear}
          className="ml-auto text-[10px] text-muted-foreground hover:text-foreground"
        >
          clear
        </button>
      )}
    </div>
  )
}

/** Wraps one facet so it can be hidden. Render the facet as `children(onHide)`
 * - null while hidden. */
export function HideableFacet({
  id,
  label,
  active,
  children,
}: {
  id: string
  label: string
  /** Has a selection - stays visible even when hidden. */
  active: boolean
  children: (onHide?: () => void) => React.ReactNode
}) {
  const { hidden, onHide } = useFacetVisible(id, label, active)
  if (hidden) return null
  return <>{children(onHide)}</>
}

/** `active` and `onClear` for a page that keeps one `Set` per facet
 * (`useUrlSet`): how many hold something, and emptying them all. */
export function facetSets(
  ...facets: [selected: Set<string>, set: (next: Set<string>) => void][]
): { active: number; onClear: () => void } {
  const on = facets.filter(([selected]) => selected.size > 0)
  return {
    active: on.length,
    onClear: () => on.forEach(([, set]) => set(new Set())),
  }
}

/**
 * The filter panel beside a table. `active` and `onClear` are not optional:
 * the panel can be hidden (#589), and the Filters button then has to say how
 * many filters are on and offer to clear them.
 */
export function FilterRail({
  active,
  onClear,
  head,
  children,
}: {
  /** How many filters are on. */
  active: number
  /** Clear them all, in one step. */
  onClear: () => void
  /** Replaces the "Filters" heading (the prefix list's Filters / Tree). */
  head?: React.ReactNode
  children: React.ReactNode
}) {
  const { hidden, overlay, headed } = useFilterPanelSide({
    kind: "filters",
    active,
    onClear,
  })
  const vis = useContext(FacetVisibilityContext)
  // A capped list page: the counts below are over the rows that arrived.
  const cap = useListCap()
  const [labels, setLabels] = useState<Record<string, string>>({})
  const register = useMemo(
    () => (id: string, label: string) =>
      setLabels((l) => (l[id] === label ? l : { ...l, [id]: label })),
    []
  )
  // Only facets this rail renders: a stored id for a facet the list no
  // longer has is not offered back.
  const hiddenHere = (vis?.hidden ?? []).filter((id) => id in labels)
  return (
    <aside
      aria-label="Filters"
      className={cn(
        "flex-col gap-4 overflow-y-auto bg-background p-4",
        overlay
          ? "flex min-h-0 w-full"
          : cn(
              "hidden h-full w-64 shrink-0 border-r border-border",
              !hidden && "lg:flex"
            )
      )}
    >
      {(headed || head) && (
        <RailHead kind="filters" active={active} onClear={onClear}>
          {head ?? <h2 className="text-xs font-medium">Filters</h2>}
        </RailHead>
      )}
      {cap && (
        <p className="num text-[11px] text-amber-800 dark:text-amber-300">
          {listCapFacetNote(cap)}
        </p>
      )}
      <FacetLabelsContext.Provider value={register}>
        {children}
      </FacetLabelsContext.Provider>
      {vis && hiddenHere.length > 0 && (
        <div className="mt-auto border-t border-border pt-2">
          <div className="mb-1 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
            Hidden filters
          </div>
          <div className="flex flex-wrap gap-1">
            {hiddenHere.map((id) => (
              <button
                key={id}
                type="button"
                onClick={() =>
                  vis.setHidden(vis.hidden.filter((h) => h !== id))
                }
                className="rounded-md border border-border px-1.5 py-0.5 text-[11px] text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                {labels[id]}
              </button>
            ))}
          </div>
        </div>
      )}
    </aside>
  )
}

/** A panel's head: its name or its mode switch, a clear while filters are on,
 * and the « that hides it. */
export function RailHead({
  kind,
  active,
  onClear,
  children,
}: {
  kind: "filters" | "tree"
  active: number
  onClear: () => void
  children: React.ReactNode
}) {
  // shrink-0: the panel is a flex column, and once its facets overflow it
  // would squeeze the head to nothing.
  return (
    <div className="flex min-h-6 shrink-0 items-center gap-2">
      {children}
      {active > 0 && (
        <button
          type="button"
          onClick={onClear}
          aria-label="Clear all filters"
          className="text-[10px] text-muted-foreground hover:text-foreground"
        >
          clear
        </button>
      )}
      <HidePanelButton kind={kind} />
    </div>
  )
}

/** Above this many options a facet gets a search box and shows only the
 * first {@link FACET_TOP} until "Show all". */
export const FACET_SEARCH_MIN = 10
export const FACET_TOP = 8

export interface FacetGroupProps {
  label: string
  options: FacetOption[]
  selected: Set<string>
  onToggle: (v: string) => void
  /** Empties the facet at once, where toggling each value would not (a page
   * whose setter writes the whole list). */
  onClear?: () => void
  /** Stable id for hiding this facet; defaults to the label. */
  facetId?: string
}

export function FacetGroup({
  label,
  options,
  selected,
  onToggle,
  onClear,
  facetId,
}: FacetGroupProps) {
  if (options.length === 0) return null
  return (
    <HideableFacet
      id={facetId ?? label}
      label={label}
      active={selected.size > 0}
    >
      {(onHide) => (
        <FacetList
          label={label}
          options={options}
          selected={selected}
          onToggle={onToggle}
          onClear={onClear}
          onHide={onHide}
        />
      )}
    </HideableFacet>
  )
}

function FacetList({
  label,
  options,
  selected,
  onToggle,
  onClear,
  onHide,
}: FacetGroupProps & { onHide?: () => void }) {
  const [q, setQ] = useState("")
  const [all, setAll] = useState(false)
  // A box answers its click at once; the list it filters may take a moment to
  // hand the new selection back. A click holds until that selection arrives.
  const [clicked, setClicked] = useState<{
    over: Set<string>
    values: Record<string, boolean>
  } | null>(null)
  const isOn = (v: string) =>
    (clicked?.over === selected ? clicked.values[v] : undefined) ??
    selected.has(v)
  const toggle = (v: string) => {
    const values = clicked?.over === selected ? clicked.values : {}
    setClicked({ over: selected, values: { ...values, [v]: !isOn(v) } })
    onToggle(v)
  }
  const long = options.length > FACET_SEARCH_MIN
  const needle = q.trim().toLowerCase()
  const matching = needle
    ? options.filter((o) => o.label.toLowerCase().includes(needle))
    : options
  // Options arrive most-used first. A ticked option beyond the cut always
  // shows, so a selection is never out of sight.
  const shown =
    !long || all || needle
      ? matching
      : matching.filter((o, i) => i < FACET_TOP || selected.has(o.value))
  const more = matching.length - shown.length
  return (
    <div>
      <FacetHeading
        label={label}
        onHide={onHide}
        onClear={
          selected.size > 0
            ? (onClear ?? (() => selected.forEach((v) => onToggle(v))))
            : undefined
        }
      />
      {long && (
        <Input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search…"
          aria-label={`Search ${label}`}
          className="mb-1 h-7 px-2 text-xs"
        />
      )}
      <ul className="space-y-0.5">
        {shown.map((opt) => (
          <li key={opt.value}>
            <label className="flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 text-xs hover:bg-muted/50">
              <Checkbox
                checked={isOn(opt.value)}
                onCheckedChange={() => toggle(opt.value)}
                aria-label={opt.label}
              />
              {opt.color ? (
                <ColorBadge name={opt.label} color={opt.color} />
              ) : (
                <span className="flex-1">{opt.label}</span>
              )}
              <span className="ml-auto text-[11px] text-muted-foreground">
                {opt.count}
              </span>
              {opt.link && selected.has(opt.value) && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Link
                      to={opt.link.to}
                      params={opt.link.params as never}
                      search={opt.link.search as never}
                      aria-label={opt.link.label}
                      onClick={(e) => e.stopPropagation()}
                      className="text-muted-foreground hover:text-foreground"
                    >
                      <ArrowUpRight className="h-3 w-3" />
                    </Link>
                  </TooltipTrigger>
                  <TooltipContent side="right" variant="default">
                    {opt.link.label}
                  </TooltipContent>
                </Tooltip>
              )}
            </label>
          </li>
        ))}
        {needle && matching.length === 0 && (
          <li className="px-1.5 py-1 text-xs text-muted-foreground">
            No matches
          </li>
        )}
      </ul>
      {long && !needle && (more > 0 || all) && (
        <button
          type="button"
          onClick={() => setAll((a) => !a)}
          className="mt-0.5 px-1.5 text-[11px] text-muted-foreground hover:text-foreground"
        >
          {all ? "Show fewer" : `Show all ${matching.length}`}
        </button>
      )}
    </div>
  )
}
