import { useMemo, useRef, useState } from "react"
import type { ReactNode } from "react"
import { Check, ChevronsUpDown } from "lucide-react"

import { Button } from "@/components/ui/button"
import { ColorBadge } from "@/components/cells/color-badge"
import { SegmentedTabs } from "@/components/segmented-tabs"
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
import { cn } from "@/lib/utils"

export interface MultiComboboxOption {
  value: string
  label: string
  /** Shown before the label (an avatar, a kind icon). */
  icon?: ReactNode
  /** A coloured catalog row (a role, a tag): set, even to null, and the row
   * is its ColorBadge, as in its table. */
  color?: string | null
  /** The tab this row is listed under, when the list has `tabs`. */
  tab?: string
}

export interface MultiComboboxProps {
  options: MultiComboboxOption[]
  /** Everything ticked, handed over together when the footer button is
   *  pressed. The list clears and closes afterwards. */
  onAdd: (picked: MultiComboboxOption[]) => void
  placeholder?: string
  searchPlaceholder?: string
  emptyText?: string
  /** A row under the list, outside the search - e.g. widen a picker the
   * working site narrows to every site. */
  listFooter?: ReactNode
  /** Verb on the footer button - "Add" by default. */
  verb?: string
  /** Most that can be ticked at once; further rows are left unticked. */
  max?: number
  disabled?: boolean
  className?: string
  /** The list opened or closed - a server-searched list loads on open. */
  onOpenChange?: (open: boolean) => void
  /** Searched on the server (#534): the typed text goes here and `options`
   * are shown as they come. Ticks made under an earlier search stay. */
  onSearchChange?: (search: string) => void
  /** Options on their way: the empty row says so. */
  loading?: boolean
  /** Split the list by kind: a tab strip under the search, each tab listing
   * the options whose `tab` matches. Ticks are kept across tabs; select-all
   * covers the open tab. */
  tabs?: { value: string; label: string }[]
}

/** The Combobox's shape - one full-width trigger, a searchable list - for
 *  picking several rows at once: a box per row, select-all over what the
 *  search shows, and one button that hands the set over. The list stays open
 *  across ticks, so adding twelve devices is one search, not twelve. */
export function MultiCombobox({
  options,
  onAdd,
  placeholder = "Select…",
  searchPlaceholder = "Search…",
  emptyText = "No results.",
  listFooter,
  verb = "Add",
  max,
  disabled,
  className,
  onOpenChange,
  onSearchChange,
  loading,
  tabs,
}: MultiComboboxProps) {
  const [open, setOpen] = useState(false)
  const [tabState, setTab] = useState<string | undefined>(undefined)
  const tab = tabs?.length
    ? tabs.some((t) => t.value === tabState)
      ? tabState
      : tabs[0].value
    : undefined
  const [query, setQueryState] = useState("")
  const [picked, setPicked] = useState<Set<string>>(() => new Set())
  // Every option seen since the list opened: a server search replaces
  // `options`, and a row ticked under the last search must still be added.
  const seen = useRef(new Map<string, MultiComboboxOption>())
  for (const o of options) seen.current.set(o.value, o)
  const setQuery = (v: string) => {
    setQueryState(v)
    onSearchChange?.(v)
  }

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase()
    const inTab =
      tab === undefined ? options : options.filter((o) => o.tab === tab)
    return q && !onSearchChange
      ? inTab.filter((o) => o.label.toLowerCase().includes(q))
      : inTab
  }, [options, query, onSearchChange, tab])
  const allShown = shown.length > 0 && shown.every((o) => picked.has(o.value))
  const full = max !== undefined && picked.size >= max
  const fieldProps = useFieldControlProps({}, { withOwnText: true })

  function toggle(value: string) {
    setPicked((prev) => {
      const next = new Set(prev)
      if (next.has(value)) next.delete(value)
      else if (max === undefined || next.size < max) next.add(value)
      return next
    })
  }
  function toggleAll() {
    setPicked((prev) => {
      const next = new Set(prev)
      if (allShown) for (const o of shown) next.delete(o.value)
      else
        for (const o of shown) {
          if (max !== undefined && next.size >= max) break
          next.add(o.value)
        }
      return next
    })
  }
  function close(next: boolean) {
    setOpen(next)
    if (!next) {
      setPicked(new Set())
      setQuery("")
      seen.current = new Map()
    }
    onOpenChange?.(next)
  }
  function add() {
    onAdd(
      [...picked]
        .map((v) => seen.current.get(v))
        .filter((o): o is MultiComboboxOption => !!o)
    )
    close(false)
  }

  return (
    <Popover open={open} onOpenChange={close} modal>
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
            !picked.size && "text-muted-foreground",
            className
          )}
        >
          <span className="min-w-0 truncate">
            {picked.size ? `${picked.size} ticked` : placeholder}
          </span>
          <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className="w-auto max-w-[min(38rem,calc(100vw-2rem))] min-w-(--radix-popover-trigger-width) p-0"
      >
        <Command shouldFilter={false}>
          <CommandInput
            placeholder={searchPlaceholder}
            value={query}
            onValueChange={setQuery}
            className="h-9"
          />
          {tabs && tabs.length > 0 && tab !== undefined && (
            <SegmentedTabs
              items={tabs}
              value={tab}
              onValueChange={setTab}
              className="border-b border-border px-2 py-1"
            />
          )}
          {shown.length > 1 && (
            <div className="flex items-center justify-between border-b border-border px-3 py-1">
              <button
                type="button"
                onClick={toggleAll}
                className="text-[11px] text-muted-foreground hover:text-foreground"
              >
                {allShown ? "Clear" : "Select"} all {shown.length}
                {query.trim() ? " shown" : ""}
              </button>
              {full && (
                <span className="num text-[11px] text-muted-foreground">
                  {max} at most
                </span>
              )}
            </div>
          )}
          <CommandList className="max-h-72">
            <CommandEmpty>{loading ? "Loading…" : emptyText}</CommandEmpty>
            <CommandGroup>
              {shown.map((o) => {
                const on = picked.has(o.value)
                return (
                  <CommandItem
                    key={o.value}
                    value={o.value}
                    onSelect={() => toggle(o.value)}
                    disabled={!on && full}
                  >
                    <span
                      aria-hidden
                      className={cn(
                        "mr-2 flex size-4 shrink-0 items-center justify-center rounded-[4px] border border-input",
                        on
                          ? "border-primary bg-primary text-primary-foreground"
                          : "opacity-60"
                      )}
                    >
                      {on && <Check className="size-3" />}
                    </span>
                    {o.icon && (
                      <span className="mr-2 flex shrink-0 items-center">
                        {o.icon}
                      </span>
                    )}
                    {o.color !== undefined ? (
                      <ColorBadge name={o.label} color={o.color ?? undefined} />
                    ) : (
                      <span className="min-w-0 truncate">{o.label}</span>
                    )}
                  </CommandItem>
                )
              })}
            </CommandGroup>
          </CommandList>
          {listFooter && (
            <div className="border-t border-border p-1">{listFooter}</div>
          )}
          <div className="flex items-center justify-end gap-2 border-t border-border p-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => close(false)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={!picked.size}
              onClick={add}
            >
              {verb}
              {picked.size ? ` ${picked.size}` : ""}
            </Button>
          </div>
        </Command>
      </PopoverContent>
    </Popover>
  )
}
