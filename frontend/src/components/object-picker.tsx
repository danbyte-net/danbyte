import { useEffect, useMemo, useState } from "react"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { MapPin, SlidersHorizontal } from "lucide-react"

import { api, type Paginated } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import {
  allSites as allSitesUrl,
  atWorkingSite,
  useWorkingSite,
} from "@/lib/use-working-site"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Combobox, valueNote } from "@/components/ui/combobox"
import { MultiCombobox } from "@/components/ui/multi-combobox"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Field } from "@/components/forms/field"
import { FormSelect, type SelectOption } from "@/components/forms/select"

const PAGE_SIZE = 250
/** Options a server-searched combobox shows per search (#534); the
 * advanced search pages through the rest. */
export const COMBO_PAGE = 50

/** One dropdown in the advanced-search modal, mapped to a list query param. */
export interface PickerFilter {
  /** Query param sent to the object list endpoint (e.g. "site", "tag"). */
  key: string
  label: string
  /** Fixed choices, for a filter that isn't a lookup against another table -
   * "has a front image", "is a child device". Supply this *or* `endpoint`. */
  options?: { value: string; label: string }[]
  /** Options list endpoint (usually a ?picker=1 shape). */
  endpoint?: string
  /** Shared react-query key - reuse the app-wide one for this endpoint. */
  queryKey?: string
  /** Param value for an option (default: its id). Tags use the slug. */
  paramOf?: (o: never) => string
  /** Display label for an option (default: its name). */
  textOf?: (o: never) => string
}

export interface PickerColumn<T> {
  header: string
  cell: (row: T) => React.ReactNode
}

/** Everything type-specific about a picker - endpoints, filters, columns.
 * The generic core handles the combobox, the modal, paging, debouncing,
 * exclusion, and selected-value hydration. */
export interface ObjectPickerSpec<
  T extends { id: string },
  O extends { id: string } = { id: string; name: string },
> {
  /** Noun for labels/placeholders ("device", "rack", "VLAN"). */
  noun: string
  /** Compact combobox option list (the ?picker=1 shape). */
  pickerEndpoint: string
  /** Shared react-query key for the compact list. */
  pickerQueryKey: readonly unknown[]
  /** The list can be as long as a tenant's devices or addresses (#534): the
   * combobox then loads one page when it opens and searches the server
   * (`?search=`) as you type, instead of walking the whole list on mount. */
  serverSearch?: boolean
  /** Option → combobox label (default: o.name). */
  optionLabel?: (o: O) => string
  /** Option → extra combobox state (ghosting: disabled + trailing hint). */
  optionState?: (o: O) => { disabled?: boolean; hint?: string }
  /** Detail endpoint for hydrating a selected id the compact list lacks. */
  detailEndpoint: (id: string) => string
  detailQueryKey: (id: string) => readonly unknown[]
  detailLabel?: (row: T) => string
  /** Full list endpoint the modal queries (server-side filtering). */
  listEndpoint: string
  /** The list narrows to a custom field's scope (`?custom_field=`). Only
   * then is a `customFieldId` sent: a list that does not take it answers
   * an unknown parameter with a 400. */
  customFieldScope?: boolean
  /** Placeholder for the modal's free-text search. */
  searchHint?: string
  filters: PickerFilter[]
  columns: PickerColumn<T>[]
  /** Modal row → disabled state + note (e.g. "in <stack>"). */
  rowState?: (row: T) => { disabled?: boolean; note?: string }
}

export interface ObjectPickerProps {
  value: string | null
  onChange: (v: string | null) => void
  label: string
  /** Screen-reader-only label, for a picker in a header or toolbar. */
  labelHidden?: boolean
  required?: boolean
  hint?: string
  /** Explanation via the (i) info-icon popover beside the label. */
  info?: React.ReactNode
  error?: string
  disabled?: boolean
  /** Clear-to-null row label in the combobox (e.g. "No device"). */
  noneLabel?: string
  placeholder?: string
  searchPlaceholder?: string
  emptyText?: string
  /** Optional trailing control - e.g. a QuickAdd "+" button. */
  quickAdd?: React.ReactNode
  /** Ids hidden from both the combobox and the modal table. */
  excludeIds?: string[]
  /** Custom-field definition whose scope should restrict picker results. */
  customFieldId?: string
  /** Pre-seed the advanced dialog's filters (e.g. {role: "<id>"}), so a
   * context-aware caller (a CCTV floor tile) opens it already narrowed. */
  initialFilters?: Record<string, string>
  /** Query fragment (e.g. "role=<id>") whose matches sort FIRST in the
   * combobox - context-relevant options float to the top, everything else
   * stays reachable below. */
  preferQuery?: string
  /** Called with the picked option's display label alongside onChange - for
   * callers that keep their own id list and want the name without another
   * fetch (both the combobox and the advanced dialog deliver it). */
  onPickLabel?: (id: string, label: string) => void
  /** Bulk mode: the combobox and the advanced search let several rows be
   *  ticked and hand them over together; `value`/`onChange` are left alone.
   *  For lists that collect things - a widget's watched devices. */
  onPickMany?: (items: { id: string; label: string }[]) => void
  /** Bulk mode: the most that can be ticked at once (a widget's remaining
   *  room, say); select-all and further ticks stop there. */
  pickLimit?: number
  /** Offer every site's objects whatever the working site is - for a far end
   * (the other side of a cable) or a relation that crosses sites. */
  allSites?: boolean
}

/** The working site on a picker's requests: the chosen site's options, every
 * site's (`allSites`), or - with nothing chosen, or a URL that already names
 * a site - the URL as it is. */
function useSiteScope(all: boolean | undefined) {
  const { filtering } = useWorkingSite()
  const mode = !filtering ? "" : all ? "all" : "current"
  return {
    /** Query-key parts; none while nothing is chosen. */
    key: mode ? [`working-site:${mode}`] : [],
    url: (u: string) =>
      !mode || /[?&]site=/.test(u)
        ? u
        : mode === "all"
          ? allSitesUrl(u)
          : atWorkingSite(u),
  }
}

const plural = (noun: string) => (noun.endsWith("x") ? `${noun}es` : `${noun}s`)

/**
 * Generic object selector: a searchable combobox (compact ?picker=1 list)
 * plus a sliders button opening an advanced-search modal with server-side
 * filters and a paginated result table. Field-wrapper contract matches
 * FormCombobox, so call sites swap 1:1. Concrete pickers (DevicePicker,
 * RackPicker, VLANPicker, …) are thin specs over this core.
 */
export function ObjectPicker<
  T extends { id: string },
  O extends { id: string } = { id: string; name: string },
>({
  spec,
  value,
  onChange,
  label,
  labelHidden,
  required,
  hint,
  info,
  error,
  disabled,
  noneLabel,
  placeholder,
  searchPlaceholder,
  emptyText,
  quickAdd,
  excludeIds,
  customFieldId,
  initialFilters,
  preferQuery,
  onPickLabel,
  onPickMany,
  pickLimit,
  allSites,
}: ObjectPickerProps & { spec: ObjectPickerSpec<T, O> }) {
  const [advancedOpen, setAdvancedOpen] = useState(false)
  // Only a list that applies a custom field's scope is sent the field.
  const scopeField = spec.customFieldScope ? customFieldId : undefined
  const server = !!spec.serverSearch
  // The working site narrows the options; one click widens this picker
  // alone, so a relation to another site's object needs no site switch.
  const [wide, setWide] = useState(false)
  const { filtering } = useWorkingSite()
  const scope = useSiteScope(allSites || wide)
  const siteFooter =
    filtering && !allSites ? (
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="h-7 w-full justify-start gap-1.5 px-2 text-xs text-muted-foreground"
        onClick={() => setWide((w) => !w)}
      >
        <MapPin className="size-3.5" />
        {wide ? `Only ${filtering.name}` : "Show all sites"}
      </Button>
    ) : undefined
  // A server-searched list loads when its combobox opens, for what is typed.
  const [comboOpen, setComboOpen] = useState(false)
  const [typed, setTyped] = useState("")
  const [search, setSearch] = useState("")
  useEffect(() => {
    if (!server) return
    const t = setTimeout(() => setSearch(typed.trim()), 250)
    return () => clearTimeout(t)
  }, [typed, server])
  const sep = spec.pickerEndpoint.includes("?") ? "&" : "?"
  const searched = (extra: string) =>
    `${withCustomField(spec.pickerEndpoint, scopeField)}${sep}${extra}${
      search ? `&search=${encodeURIComponent(search)}` : ""
    }&page_size=${COMBO_PAGE}`

  const compact = useQuery({
    queryKey: server
      ? [
          ...spec.pickerQueryKey,
          scopeField ?? "",
          "search",
          search,
          ...scope.key,
        ]
      : [...spec.pickerQueryKey, scopeField ?? "", ...scope.key],
    queryFn: () =>
      server
        ? api<Paginated<O>>(scope.url(searched("page=1")))
        : apiAll<O>(
            scope.url(withCustomField(spec.pickerEndpoint, scopeField))
          ),
    enabled: !server || comboOpen,
    placeholderData: server ? keepPreviousData : undefined,
    staleTime: 10 * 60_000,
  })
  // Context-relevant subset (e.g. devices with the floor tile's role) - its
  // ids float to the top of the combobox.
  const preferred = useQuery({
    queryKey: [
      ...spec.pickerQueryKey,
      "prefer",
      preferQuery ?? "",
      ...(server ? [search] : []),
      ...scope.key,
    ],
    queryFn: () =>
      server
        ? api<Paginated<{ id: string }>>(scope.url(searched(preferQuery ?? "")))
        : apiAll<{ id: string }>(
            scope.url(`${spec.pickerEndpoint}${sep}${preferQuery}`)
          ),
    enabled: !!preferQuery && (!server || comboOpen),
    staleTime: 10 * 60_000,
  })
  const preferredIds = useMemo(
    () => new Set((preferred.data?.results ?? []).map((o) => o.id)),
    [preferred.data]
  )

  const exclude = useMemo(() => new Set(excludeIds ?? []), [excludeIds])
  const options = useMemo(() => {
    const all = (compact.data?.results ?? [])
      .filter((o) => !exclude.has(o.id))
      .map((o) => ({
        value: o.id,
        // Objects without a `name` (IPs, prefixes) must set optionLabel.
        label: spec.optionLabel
          ? spec.optionLabel(o)
          : ((o as { name?: string }).name ?? o.id),
        ...(spec.optionState ? spec.optionState(o) : {}),
      }))
    if (preferredIds.size === 0) return all
    // Stable partition: preferred first, original order kept within each half.
    return [
      ...all.filter((o) => preferredIds.has(o.value)),
      ...all.filter((o) => !preferredIds.has(o.value)),
    ]
  }, [compact.data, exclude, spec, preferredIds])

  // The compact list is only the first page - hydrate a selected id it lacks
  // (covers values picked via the modal or preloaded by the form).
  const missingSelected = !!value && !options.some((o) => o.value === value)
  const selected = useQuery({
    queryKey: spec.detailQueryKey(value ?? ""),
    queryFn: () => api<T>(spec.detailEndpoint(value!)),
    enabled: missingSelected,
    staleTime: 10 * 60_000,
  })
  const mergedOptions = useMemo(() => {
    if (!missingSelected || !selected.data) return options
    const row = selected.data
    const lbl = spec.detailLabel
      ? spec.detailLabel(row)
      : ((row as unknown as { name?: string }).name ?? row.id)
    return [{ value: row.id, label: lbl }, ...options]
  }, [options, missingSelected, selected.data, spec])

  return (
    <Field
      label={label}
      labelHidden={labelHidden}
      hint={valueNote(mergedOptions, value) ?? hint}
      info={info}
      error={error}
      required={required}
    >
      <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2 [&:has(>*:nth-child(3))]:grid-cols-[minmax(0,1fr)_auto_auto]">
        <div className="min-w-0">
          {onPickMany ? (
            <MultiCombobox
              options={mergedOptions.map((o) => ({
                value: o.value,
                label: o.label,
              }))}
              onAdd={(picked) =>
                onPickMany(picked.map((o) => ({ id: o.value, label: o.label })))
              }
              placeholder={placeholder ?? `Pick ${plural(spec.noun)}`}
              searchPlaceholder={
                searchPlaceholder ?? `Search ${plural(spec.noun)}…`
              }
              emptyText={emptyText ?? `No ${plural(spec.noun)}.`}
              max={pickLimit}
              disabled={disabled}
              listFooter={siteFooter}
              {...(server && {
                onOpenChange: setComboOpen,
                onSearchChange: setTyped,
                loading: compact.isFetching,
              })}
            />
          ) : (
            <Combobox
              value={value}
              onChange={(v) => {
                onChange(v)
                if (v && onPickLabel) {
                  const o = mergedOptions.find((x) => x.value === v)
                  if (o) onPickLabel(v, o.label)
                }
              }}
              options={mergedOptions}
              noneLabel={noneLabel}
              placeholder={placeholder ?? `Pick a ${spec.noun}`}
              searchPlaceholder={
                searchPlaceholder ?? `Search ${plural(spec.noun)}…`
              }
              emptyText={
                emptyText ??
                (filtering && !allSites && !wide
                  ? `No ${plural(spec.noun)} at ${filtering.name}.`
                  : `No ${plural(spec.noun)}.`)
              }
              disabled={disabled}
              listFooter={siteFooter}
              {...(server && {
                onOpenChange: setComboOpen,
                onSearchChange: setTyped,
                loading: compact.isFetching,
              })}
            />
          )}
        </div>
        <Button
          type="button"
          variant="outline"
          size="icon"
          className="shrink-0"
          disabled={disabled}
          aria-label={`Advanced ${spec.noun} search`}
          title="Advanced search…"
          onClick={() => setAdvancedOpen(true)}
        >
          <SlidersHorizontal />
        </Button>
        {quickAdd}
      </div>
      <ObjectSearchDialog<T>
        spec={spec as unknown as ObjectPickerSpec<T>}
        open={advancedOpen}
        onOpenChange={setAdvancedOpen}
        exclude={exclude}
        customFieldId={scopeField}
        allSites={allSites || wide}
        initialFilters={initialFilters}
        onSelect={(id, row) => {
          onChange(id)
          if (onPickLabel) {
            onPickLabel(
              id,
              spec.detailLabel
                ? spec.detailLabel(row)
                : ((row as { name?: string }).name ?? id)
            )
          }
          setAdvancedOpen(false)
        }}
        onSelectMany={
          onPickMany
            ? (rows) => {
                onPickMany(
                  rows.map((row) => ({
                    id: row.id,
                    label: spec.detailLabel
                      ? spec.detailLabel(row)
                      : ((row as { name?: string }).name ?? row.id),
                  }))
                )
                setAdvancedOpen(false)
              }
            : undefined
        }
        selectLimit={pickLimit}
      />
    </Field>
  )
}

function withCustomField(url: string, customFieldId?: string): string {
  if (!customFieldId) return url
  return `${url}${url.includes("?") ? "&" : "?"}custom_field=${encodeURIComponent(customFieldId)}`
}

// ─── Advanced search modal ──────────────────────────────────────────────────

function usePickerOptions(key: string, url: string, enabled: boolean) {
  return useQuery({
    queryKey: [key],
    queryFn: () => apiAll<{ id: string; name: string }>(url),
    enabled,
    staleTime: 10 * 60_000,
  })
}

/** One filter dropdown - its options come from the shared picker caches. */
function FilterSelect({
  filter,
  value,
  onChange,
  open,
}: {
  filter: PickerFilter
  value: string | null
  onChange: (v: string | null) => void
  open: boolean
}) {
  // A fixed-choice filter has nothing to fetch; the query stays disabled.
  const q = usePickerOptions(
    filter.queryKey ?? filter.key,
    filter.endpoint ?? "",
    open && !!filter.endpoint && !filter.options
  )
  const options: SelectOption[] =
    filter.options ??
    (q.data?.results ?? []).map((o): SelectOption => {
      const raw = o as never
      return {
        value: filter.paramOf ? filter.paramOf(raw) : o.id,
        label: filter.textOf ? filter.textOf(raw) : o.name,
      }
    })
  return (
    <FormSelect
      label={filter.label}
      value={value}
      onChange={onChange}
      noneLabel={`Any ${filter.label.toLowerCase()}`}
      placeholder={`Any ${filter.label.toLowerCase()}`}
      options={options}
    />
  )
}

function ObjectSearchDialog<T extends { id: string }>({
  spec,
  open,
  onOpenChange,
  onSelect,
  onSelectMany,
  selectLimit,
  exclude,
  customFieldId,
  initialFilters,
  allSites,
}: {
  spec: ObjectPickerSpec<T>
  open: boolean
  onOpenChange: (v: boolean) => void
  onSelect: (id: string, row: T) => void
  /** Bulk mode: rows tick instead of picking, and a footer button hands
   *  the set over (ticks survive paging and searching). */
  onSelectMany?: (rows: T[]) => void
  selectLimit?: number
  exclude: Set<string>
  customFieldId?: string
  initialFilters?: Record<string, string>
  allSites?: boolean
}) {
  const scope = useSiteScope(allSites)
  const [search, setSearch] = useState("")
  const [debounced, setDebounced] = useState("")
  const [filters, setFilters] = useState<Record<string, string | null>>(
    initialFilters ?? {}
  )
  const [page, setPage] = useState(1)
  const [picked, setPicked] = useState<Map<string, T>>(() => new Map())
  const multi = !!onSelectMany
  const togglePick = (row: T) =>
    setPicked((prev) => {
      const next = new Map(prev)
      if (next.has(row.id)) next.delete(row.id)
      else if (selectLimit === undefined || next.size < selectLimit)
        next.set(row.id, row)
      return next
    })
  const close = (v: boolean) => {
    if (!v) setPicked(new Map())
    onOpenChange(v)
  }
  // Re-seed when the context changes (a different tile role) - the dialog is
  // mounted once per picker, so initial state alone would go stale. Keyed by
  // VALUE (not object identity - callers pass fresh literals every render,
  // which would clobber the user's in-dialog filter edits).
  const initialKey = JSON.stringify(initialFilters ?? {})
  useEffect(() => {
    setFilters(JSON.parse(initialKey))
  }, [initialKey])

  // Debounce the free-text box so we don't fire a request per keystroke.
  useEffect(() => {
    const t = setTimeout(() => setDebounced(search.trim()), 300)
    return () => clearTimeout(t)
  }, [search])

  // Any filter change resets to the first page.
  useEffect(() => {
    setPage(1)
  }, [debounced, filters])

  const query = useMemo(() => {
    const p = new URLSearchParams()
    if (debounced) p.set("search", debounced)
    if (customFieldId) p.set("custom_field", customFieldId)
    for (const f of spec.filters) {
      const v = filters[f.key]
      if (v) p.set(f.key, v)
    }
    p.set("page", String(page))
    p.set("page_size", String(PAGE_SIZE))
    return p.toString()
  }, [customFieldId, debounced, filters, page, spec.filters])

  // The richer result columns need the standard list serializer, so this
  // deliberately does NOT pass ?picker=1 (that shape is only {id, name}).
  const results = useQuery({
    queryKey: [`${spec.noun}-picker-advanced`, query, ...scope.key],
    queryFn: () =>
      api<Paginated<T>>(
        scope.url(
          `${spec.listEndpoint}${spec.listEndpoint.includes("?") ? "&" : "?"}${query}`
        )
      ),
    enabled: open,
    placeholderData: keepPreviousData,
  })

  const rows = (results.data?.results ?? []).filter((r) => !exclude.has(r.id))
  // The rows a page-wide tick can take - disabled ones stay untouched.
  const pageable = multi ? rows.filter((r) => !spec.rowState?.(r).disabled) : []
  const count = results.data?.count ?? 0
  const hasPrev = !!results.data?.previous
  const hasNext = !!results.data?.next

  return (
    <Dialog open={open} onOpenChange={close}>
      {/* Inset to the page view (right of the fixed w-60 sidebar) on lg+ so
          the modal and its backdrop don't cover the sidebar. */}
      <DialogContent
        size="3xl"
        overlayClassName="lg:left-60"
        className="flex max-h-[85vh] flex-col gap-4 overflow-hidden lg:left-[calc(50%+7.5rem)]"
      >
        <DialogHeader>
          <DialogTitle>
            {multi ? `Find ${plural(spec.noun)}` : `Find a ${spec.noun}`}
          </DialogTitle>
        </DialogHeader>

        <Input
          autoFocus
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={spec.searchHint ?? "Search…"}
        />

        {spec.filters.length > 0 && (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {spec.filters.map((f) => (
              <FilterSelect
                key={f.key}
                filter={f}
                value={filters[f.key] ?? null}
                onChange={(v) =>
                  setFilters((prev) => ({ ...prev, [f.key]: v }))
                }
                open={open}
              />
            ))}
          </div>
        )}

        <div className="min-h-0 flex-1 overflow-auto rounded-lg border">
          <Table>
            <TableHeader className="sticky top-0 bg-muted">
              <TableRow>
                {multi && (
                  <TableHead className="w-8">
                    <Checkbox
                      aria-label="Tick every row on this page"
                      checked={
                        pageable.length > 0 &&
                        pageable.every((r) => picked.has(r.id))
                          ? true
                          : pageable.some((r) => picked.has(r.id))
                            ? "indeterminate"
                            : false
                      }
                      onCheckedChange={(v) =>
                        setPicked((prev) => {
                          const next = new Map(prev)
                          for (const r of pageable) {
                            if (!v) next.delete(r.id)
                            else if (
                              selectLimit === undefined ||
                              next.size < selectLimit
                            )
                              next.set(r.id, r)
                          }
                          return next
                        })
                      }
                    />
                  </TableHead>
                )}
                {spec.columns.map((c) => (
                  <TableHead key={c.header}>{c.header}</TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((row) => {
                const state = spec.rowState?.(row) ?? {}
                return (
                  <TableRow
                    key={row.id}
                    aria-disabled={state.disabled || undefined}
                    className={
                      state.disabled
                        ? "cursor-not-allowed opacity-50"
                        : "cursor-pointer"
                    }
                    data-state={picked.has(row.id) ? "selected" : undefined}
                    onClick={() => {
                      if (state.disabled) return
                      if (multi) togglePick(row)
                      else onSelect(row.id, row)
                    }}
                  >
                    {multi && (
                      <TableCell className="w-8">
                        <Checkbox
                          aria-label={`Tick ${row.id}`}
                          checked={picked.has(row.id)}
                          disabled={state.disabled}
                          onClick={(e) => e.stopPropagation()}
                          onCheckedChange={() => togglePick(row)}
                        />
                      </TableCell>
                    )}
                    {spec.columns.map((c, i) => (
                      <TableCell
                        key={c.header}
                        className={i === 0 ? "font-medium" : undefined}
                      >
                        {c.cell(row)}
                        {i === 0 && state.note && (
                          <span className="ml-1.5 text-[11px] font-normal text-muted-foreground">
                            {state.note}
                          </span>
                        )}
                      </TableCell>
                    ))}
                  </TableRow>
                )
              })}
              {!rows.length && (
                <TableRow>
                  <TableCell
                    colSpan={spec.columns.length + (multi ? 1 : 0)}
                    className="py-8 text-center text-muted-foreground"
                  >
                    {results.isLoading
                      ? "Loading…"
                      : `No ${plural(spec.noun)} match.`}
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </div>

        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span className={cn("num", results.isFetching && "opacity-60")}>
            {count} {spec.noun}
            {count === 1 ? "" : "s"}
            {multi && picked.size > 0 && ` · ${picked.size} ticked`}
          </span>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!hasPrev}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
            >
              Previous
            </Button>
            <span className="num">Page {page}</span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!hasNext}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </Button>
            {multi && (
              <Button
                type="button"
                size="sm"
                disabled={!picked.size}
                onClick={() => {
                  onSelectMany([...picked.values()])
                  setPicked(new Map())
                }}
              >
                Add{picked.size ? ` ${picked.size}` : ""}
              </Button>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
