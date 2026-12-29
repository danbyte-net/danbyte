import { useEffect, useMemo, useState } from "react"
import type { KeyboardEvent, ReactNode } from "react"
import { Check, ChevronsUpDown } from "lucide-react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { useFieldControlProps } from "@/components/ui/field-control"
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { heldEntry, localTo } from "@/lib/held-entries"
import type { HeldEntry } from "@/lib/held-entries"
import { cn } from "@/lib/utils"
import { ColorBadge } from "@/components/cells/color-badge"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { NamedIcon } from "@/components/dynamic-icon"
import { TruncatedText } from "@/components/ui/truncated-text"

const UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export interface ComboboxOption {
  value: string
  label: string
  /** Optional sub-category heading - options sharing a group render under it
   * (optgroup-style), in first-appearance order. Ungrouped options come first. */
  group?: string
  /** Catalog color: the option renders as its ColorBadge pill (roles,
   * statuses) instead of plain text - a status/role looks the same here as
   * everywhere else. Never rendered as a dot. */
  color?: string | null
  /** Render as a ColorBadge pill even when `color` is empty - a catalog
   * row with no color set still reads as its neutral pill (statuses). */
  badge?: boolean
  /** A Lucide icon name shown inside the pill (a sensitivity label's). */
  icon?: string | null
  /** Not selectable (still listed, dimmed) - e.g. an occupied rack unit. */
  disabled?: boolean
  /** Muted right-aligned annotation - e.g. the device occupying a unit. */
  hint?: string
  /** A muted second line under the name, and after it on the trigger - the
   * floor plan of a tray. */
  detail?: string
  /** A label chip after the name, here and on the trigger - e.g. `Custom`
   * on a tenant's own end-of-life product among the fetched ones. */
  chip?: string
  /** Says why the value is unusual ("Local to site-02"): a chip in the list,
   * and the field's hint while it is the value. */
  note?: string
  /** Shown before the label, here and on the trigger - a person's avatar. */
  leading?: ReactNode
  /** The tab this row is listed under, when the list has `tabs`. */
  tab?: string
}

const rowValue = (o: ComboboxOption) => `${o.label} ${o.value}`

export interface ComboboxProps {
  value: string | null
  onChange: (v: string | null) => void
  options: ComboboxOption[]
  placeholder?: string
  searchPlaceholder?: string
  emptyText?: string
  /** A row under the list, outside the search - e.g. widen a picker the
   * working site narrows to every site. */
  listFooter?: ReactNode
  /** When set, offers a clear-to-null row at the top with this label. */
  noneLabel?: string
  disabled?: boolean
  className?: string
  /** Name for a trigger with no Field label - a filter rail's picker. */
  "aria-label"?: string
  /** The list opened or closed - a server-searched list loads on open. */
  onOpenChange?: (open: boolean) => void
  /** The list closed and focus is about to return to the trigger. Prevent the
   * default to send it elsewhere. */
  onCloseAutoFocus?: (event: Event) => void
  /** Searched on the server (#534): the typed text goes here, and `options`
   * are shown as they come, not filtered again. */
  onSearchChange?: (search: string) => void
  /** Options on their way: the empty row says so. */
  loading?: boolean
  /** What the button says for a value that is not among the options. */
  valueLabel?: string
  /** Split the list by kind: a tab strip under the search, each tab listing
   * the options whose `tab` matches. Opens on the selected option's tab. A
   * tab's `emptyText` replaces the list's own when that tab has no rows. */
  tabs?: { value: string; label: string; emptyText?: string }[]
}

/** The note of the current value, for the field around the combobox. */
export function valueNote(
  options: readonly Pick<ComboboxOption, "value" | "note">[],
  value: string | null
): string | undefined {
  const option = options.find((o) => o.value === value)
  if (option) return option.note
  const held = heldEntry(value)
  return held && localTo(held.site)
}

// Searchable single-select (shadcn Combobox pattern: Button + Popover +
// Command). Drop-in for a Select when the option list is long enough to want
// type-to-filter - used for the device pickers.
export function Combobox({
  value,
  onChange,
  options: offered,
  placeholder = "Select…",
  searchPlaceholder = "Search…",
  emptyText = "No results.",
  listFooter,
  noneLabel,
  disabled,
  className,
  "aria-label": ariaLabel,
  onOpenChange,
  onCloseAutoFocus,
  onSearchChange,
  loading,
  valueLabel,
  tabs,
}: ComboboxProps) {
  const [open, setOpenState] = useState(false)
  const [search, setSearch] = useState("")
  // Searched on the server: Enter takes the first row of the answer to what
  // is typed, also when that answer is still on its way.
  const [active, setActive] = useState("")
  const [enter, setEnter] = useState(false)
  // A value local to another site is not among the options, and may stay:
  // it reads by its name, and can be put back while the form is open.
  const [kept, setKept] = useState<HeldEntry | undefined>()
  const now = offered.some((o) => o.value === value)
    ? undefined
    : heldEntry(value)
  if (now && now.id !== kept?.id) setKept(now)
  const options = useMemo(
    () =>
      kept && !offered.some((o) => o.value === kept.id)
        ? [
            ...offered,
            { value: kept.id, label: kept.name, note: localTo(kept.site) },
          ]
        : offered,
    [offered, kept]
  )
  const selected = options.find((o) => o.value === value)
  const [tabState, setTab] = useState<string | undefined>(undefined)
  const tab = tabs?.length
    ? tabs.some((t) => t.value === tabState)
      ? tabState
      : tabs[0].value
    : undefined
  const setOpen = (next: boolean) => {
    setOpenState(next)
    if (!next && onSearchChange) {
      setEnter(false)
      setSearch("")
      onSearchChange("")
    }
    // Reopening shows the picked row's tab, not the one last browsed.
    if (next && tabs?.length && selected?.tab) setTab(selected.tab)
    onOpenChange?.(next)
  }
  const tabEmpty = tabs?.find((t) => t.value === tab)?.emptyText
  // Inside a Field the trigger takes the label's id and name (#428).
  const fieldProps = useFieldControlProps(
    { "aria-label": ariaLabel },
    { withOwnText: true }
  )

  // Partition into sub-categories, preserving first-appearance order.
  // Ungrouped options (no `group`) collect under a heading-less section.
  const sections = useMemo(() => {
    const out: { heading?: string; items: ComboboxOption[] }[] = []
    const byGroup = new Map<string, ComboboxOption[]>()
    for (const o of options) {
      if (tab !== undefined && o.tab !== tab) continue
      const key = o.group ?? ""
      let items = byGroup.get(key)
      if (!items) {
        items = []
        byGroup.set(key, items)
        out.push({ heading: o.group, items })
      }
      items.push(o)
    }
    return out
  }, [options, tab])

  const first = sections[0]?.items.find((o) => !o.disabled)
  const firstRow = first && rowValue(first)
  // Each new answer starts at its first row.
  const answer = onSearchChange ? offered.map((o) => o.value).join() : ""
  useEffect(() => {
    if (answer) setActive(firstRow ?? "")
  }, [answer, firstRow])
  useEffect(() => {
    if (!enter || loading) return
    setEnter(false)
    if (first) pick(first.value)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enter, loading, first])

  function pick(v: string | null) {
    // Re-picking the current row is a no-op, as in a native select: a
    // dependent reset (site → location) must not fire on it.
    if (v !== value) onChange(v)
    setOpen(false)
  }

  return (
    <Popover open={open} onOpenChange={setOpen} modal>
      <PopoverTrigger asChild>
        <Button
          {...fieldProps}
          type="button"
          variant="outline"
          role="combobox"
          aria-expanded={open}
          disabled={disabled}
          className={cn(
            "h-9 w-full min-w-0 justify-between overflow-hidden font-normal",
            !selected && !(value && valueLabel) && "text-muted-foreground",
            className
          )}
        >
          {/* min-w-0: a flex child's min-width defaults to its content, so
              truncate alone never engages and a long label spills out. */}
          {selected && (selected.color || selected.badge) ? (
            <ColorBadge
              name={selected.label}
              color={selected.color || undefined}
              icon={
                selected.icon ? (
                  <NamedIcon name={selected.icon} className="h-3 w-3" />
                ) : undefined
              }
            />
          ) : selected?.chip || selected?.leading ? (
            <span className="flex min-w-0 items-center gap-1.5">
              {selected.leading}
              <TruncatedText>{selected.label}</TruncatedText>
              {selected.chip && (
                <Badge variant="secondary">{selected.chip}</Badge>
              )}
            </span>
          ) : selected?.detail ? (
            <TruncatedText title={`${selected.label} · ${selected.detail}`}>
              {selected.label}
              <span className="ml-2 text-muted-foreground">
                {selected.detail}
              </span>
            </TruncatedText>
          ) : selected ? (
            // The field is narrow, so a long value still truncates here -
            // hovering (or focusing) shows it in full.
            <TruncatedText>{selected.label}</TruncatedText>
          ) : (
            <span className="min-w-0 truncate">
              {(value && valueLabel) || placeholder}
            </span>
          )}
          <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        onCloseAutoFocus={onCloseAutoFocus}
        // min-w = trigger width, but the list may grow wider: an option's
        // full name always has to be readable (a truncated "Cisco Nexus
        // 931..." is useless when three types share that prefix).
        className="w-auto max-w-[min(38rem,calc(100vw-2rem))] min-w-(--radix-popover-trigger-width) p-0"
      >
        <Command
          shouldFilter={!onSearchChange}
          {...(onSearchChange && {
            value: active,
            onValueChange: setActive,
            onKeyDownCapture: (e: KeyboardEvent) => {
              if (e.key === "Enter" && loading && search) {
                e.preventDefault()
                e.stopPropagation()
                setEnter(true)
              }
            },
          })}
        >
          {onSearchChange ? (
            <CommandInput
              placeholder={searchPlaceholder}
              value={search}
              onValueChange={(v) => {
                setEnter(false)
                setSearch(v)
                onSearchChange(v)
              }}
              className="h-9"
            />
          ) : (
            <CommandInput placeholder={searchPlaceholder} className="h-9" />
          )}
          {tab !== undefined && tabs && (
            <SegmentedTabs
              items={tabs}
              value={tab}
              onValueChange={setTab}
              className="border-b border-border px-2 py-1"
            />
          )}
          <CommandList>
            <CommandEmpty>
              {loading ? "Loading…" : (tabEmpty ?? emptyText)}
            </CommandEmpty>
            {/* Not while searching on the server: it is no answer. */}
            {noneLabel && !(onSearchChange && search) && (
              <CommandGroup>
                <CommandItem
                  value={noneLabel}
                  onSelect={() => pick(null)}
                  className="gap-2"
                >
                  <Check
                    className={cn(
                      "h-3.5 w-3.5",
                      value === null ? "opacity-100" : "opacity-0"
                    )}
                  />
                  <span className="text-muted-foreground">{noneLabel}</span>
                </CommandItem>
              </CommandGroup>
            )}
            {sections.map((section, i) => (
              <CommandGroup
                key={section.heading ?? `__ungrouped-${i}`}
                heading={section.heading}
              >
                {section.items.map((o) => (
                  <CommandItem
                    key={o.value}
                    value={rowValue(o)}
                    // What the search actually matches. The label always; the
                    // raw value only when it is a meaningful slug ("sfpp") -
                    // never a UUID, which fuzzy/substring-matched short
                    // searches and made "SW07" list its siblings (#49).
                    keywords={
                      UUID_RE.test(o.value)
                        ? [o.label, o.hint ?? "", o.detail ?? ""]
                        : [o.label, o.value, o.hint ?? "", o.detail ?? ""]
                    }
                    disabled={o.disabled}
                    onSelect={() => pick(o.value)}
                    // The row's own mark would share the hint's room.
                    className={cn("gap-2", o.hint && "[&>svg:last-child]:ml-0")}
                  >
                    <Check
                      className={cn(
                        "h-3.5 w-3.5",
                        value === o.value ? "opacity-100" : "opacity-0"
                      )}
                    />
                    {o.color || o.badge ? (
                      <ColorBadge
                        name={o.label}
                        color={o.color || undefined}
                        icon={
                          o.icon ? (
                            <NamedIcon name={o.icon} className="h-3 w-3" />
                          ) : undefined
                        }
                      />
                    ) : (
                      <>
                        {o.leading && (
                          <span className="flex shrink-0 items-center">
                            {o.leading}
                          </span>
                        )}
                        <span className="grid whitespace-normal">
                          {o.label}
                          {o.detail && (
                            <span className="text-xs text-muted-foreground">
                              {o.detail}
                            </span>
                          )}
                        </span>
                      </>
                    )}
                    {(o.chip ?? o.note) && (
                      <Badge variant="secondary">{o.chip ?? o.note}</Badge>
                    )}
                    {o.hint && (
                      <span className="ml-auto shrink-0 text-[11px] text-muted-foreground">
                        {o.hint}
                      </span>
                    )}
                  </CommandItem>
                ))}
              </CommandGroup>
            ))}
          </CommandList>
          {listFooter && (
            <div className="border-t border-border p-1">{listFooter}</div>
          )}
        </Command>
      </PopoverContent>
    </Popover>
  )
}
