import {
  createContext,
  useContext,
  useDeferredValue,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import type { ReactNode } from "react"
import { createPortal } from "react-dom"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useSetMarks } from "@/lib/change-set"
import { cn } from "@/lib/utils"
import { useDateFormat } from "@/lib/datetime"
import {
  type ColumnDef,
  type ColumnFiltersState,
  type ExpandedState,
  type SortingState,
  type Updater,
  type VisibilityState,
  type RowSelectionState,
  type Table as TanstackTable,
  flexRender,
  getCoreRowModel,
  getExpandedRowModel,
  getFilteredRowModel,
  getGroupedRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
} from "@tanstack/react-table"
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronDown,
  ChevronRight,
  Download,
  Pin,
  PinOff,
} from "lucide-react"

import { ColumnsMenu } from "@/components/column-menu"
import { ColumnResizeHandle } from "@/components/column-resize-handle"
import {
  DataTableRow,
  pinProps,
  useOpenRows,
} from "@/components/data-table-row"
import type { RowHandlers } from "@/components/data-table-row"
import { TableScrollProxy, useTableScroll } from "@/components/table-scroll"
import type { ColumnGroup } from "@/components/column-menu"
import {
  collectRowKeys,
  customFieldColumns,
  inlineChoiceLabel,
  listFieldColumns,
  mergeAutoColumns,
  unreadableFields,
} from "@/components/columns/auto-columns"
import type { ChoiceLabel } from "@/components/columns/auto-columns"
import { api } from "@/lib/api"
import type { DcimChoices } from "@/lib/api"
import { useDeviceFieldVisibility, useListFields } from "@/lib/list-fields"
import { tableApi } from "@/lib/tables"
import { useTablePreference } from "@/lib/use-table-preference"
import {
  NO_PIN_LAYOUT,
  UNPINNABLE,
  lastStuck,
  pinLayout,
  pinnedColumns,
  samePinLayout,
  togglePin,
  type PinLayout,
} from "@/lib/column-pins"
import { canResize, cutCellsCss, stretchColumn } from "@/lib/column-widths"
import type { ColumnWidths } from "@/lib/column-widths"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { rowsNearScreen } from "@/lib/rows-near-screen"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { coerce, exportTable, type ExportFormat } from "@/lib/table-export"
import { listCapExportNote, useListCap } from "@/lib/list-cap"
import { useTablePanelButton } from "@/components/filter-panel"
import { useListToolbar } from "@/lib/list-toolbar"
import { naturalSortingFn } from "@/lib/natural-sort"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

interface DataTableProps<T> {
  columns: ColumnDef<T, unknown>[]
  data: T[]
  /** How many rows exist on the server, when `data` is one capped page of
   * them (an embedded list fetches `page_size=500`). More than `data` holds
   * and the table says so, rather than looking complete at exactly 500.
   * Ignored under `serverPagination`, which pages through everything. */
  total?: number
  /** Field to group rows by (creates a section header per unique value). */
  groupBy?: string
  /** Label used for the columns dropdown. Defaults to "Columns". */
  columnsLabel?: string
  /** Custom renderer for the group-section banner. Receives the group's
   * first leaf row so the consumer can pull fields like vrf.color / rd
   * out of the row shape. Falls back to plain "value (N rows)". */
  renderGroupHeader?: (info: {
    value: unknown
    count: number
    sampleRow: T
  }) => React.ReactNode
  /** Fired whenever the row selection changes - receives the array of
   * originals so the parent can wire bulk-action bars without thinking
   * about TanStack's keyed selection state. */
  onSelectedRowsChange?: (rows: T[]) => void
  /** The parent's copy of the selection - what `onSelectedRowsChange` last
   * handed it. When the parent empties it (a bulk bar's Clear, a finished
   * bulk action) the ticks clear to match; when it keeps some, those stay. */
  selectedRows?: readonly T[]
  /** What the search box starts with, for a link that names what to find. */
  initialSearch?: string
  /** Fired when the rows on screen change - the current page after search,
   * filters and sorting (group header rows left out) - so a page can fetch
   * per-row extras for what is shown instead of the whole list. */
  onPageRowsChange?: (rows: T[]) => void
  /** Initial column-visibility map. Useful for hiding columns that are
   * only kept around for grouping (e.g. vrfName behind a VRF group
   * header). */
  initialColumnVisibility?: VisibilityState
  /** ID of the column that should absorb extra horizontal space (CLAUDE.md
   * elastic-column pattern). The header gets `w-full`, the cell gets
   * `w-full max-w-0 truncate`. */
  flexColumn?: string
  /** Keep the header row in view while the rows scroll. The table's own frame
   * becomes the scroller - both ways - so give the DataTable a parent that
   * bounds its height (a `flex min-h-0 flex-1 flex-col` pane): the frame then
   * shrinks to fit, the rows scroll under the header, and the horizontal
   * scrollbar sits at the pane's bottom edge instead of after the last row. */
  stickyHeader?: boolean
  /** Opt this table into saved column preferences (order + visibility),
   * persisted per user via /api/prefs/columns/<tableId>/. Must match an id
   * in `lib/tables.ts`. When set, the Columns menu gains reorder + reset and
   * honours an admin "forced" lock. Omit to keep the table stateless. */
  tableId?: string
  /** Force zebra striping on/off. Omit to follow the user's `table_stripes`
   * display preference (Preferences). */
  striped?: boolean
  /** Hide the Export menu (CSV / HTML / Print). Export is on by default for
   * every table; opt out for trivial/embedded tables. */
  enableExport?: boolean
  /** Fetch every row the current filters match, for export. Server-paginated
   * tables must supply this or the download holds only the visible page. */
  exportAll?: () => Promise<T[]>
  /** File base name for exports. Defaults to `tableId` or "export". */
  exportName?: string
  /** Heading shown on the exported HTML / print page. Defaults to the file
   * name. */
  exportTitle?: string
  /** Optional per-row tailwind classes. Read for every row on every render of
   * the table, so a row follows it at once. A background belongs in `rowStyle`,
   * which reaches the pinned cells and the row actions too. */
  rowClassName?: (original: T) => string | undefined
  /** Rows that only show something between the real ones (the prefix list's
   * free rows): never selectable, never exported, not counted. */
  isPlaceholderRow?: (original: T) => boolean
  /** Optional per-row inline style - use for tints derived from user-chosen
   * colors (arbitrary hex) that can't be expressed as a Tailwind class. Row
   * hover/selection still win (styles.css, `data-tinted`). */
  rowStyle?: (original: T) => React.CSSProperties | undefined
  /** Opt-in: the pointer is over this row, or (`null`) over none - it left
   * the rows, or is on a group banner. A page uses it to point at the row's
   * object elsewhere, e.g. a rack on a floor plan. */
  onRowHover?: (row: T | null) => void
  /** Opt-in: a click on the row itself. A click on a link, checkbox, button,
   * input or other control in a cell stays that control's, and so does a
   * text selection or a click inside a menu or dialog a cell opened. */
  onRowClick?: (row: T, event: React.MouseEvent<HTMLTableRowElement>) => void
  /** Embedded in a detail-page tab / pane - suppress the Export + Columns
   * toolbar (those belong on full list pages). The selection count still
   * appears when rows are ticked; with nothing selected the toolbar bar is
   * omitted entirely so there's no empty spacer above the table. */
  embedded?: boolean
  /** Grouped views page like any list: the page counts the rows after
   * expansion, group banners interleaved (#479). Pass `false` only for a
   * grouped table that must show its whole hierarchy and stays small. */
  pagedWhenGrouped?: boolean
  /** Never page or show the row-count footer: a fixed short list, like a
   * top ten, where "10 rows" and a page size are chrome. */
  unpaged?: boolean
  /** Show a filter box above the table. Embedded panes (device components,
   * detail tabs) suppress the Export/Columns toolbar but still want to find a
   * row in a long list - this is that box, and it filters every shown column.
   * It filters the rows `data` holds: a capped list (`total`) says so under
   * the table, and a `serverPagination` table must search on the server
   * instead. */
  searchable?: boolean
  /** Placeholder for the filter box. */
  searchPlaceholder?: string
  /** Server-paginated lists (the API hands back one page at a time - audit log,
   * jobs) pass their page state here so the table's own pager drives the
   * *server* page. Without it those pages hand-rolled a second Prev/Next row
   * under the table and showed two pagers. Client-side paging is off in this
   * mode: the fetched page is rendered in full. */
  serverPagination?: {
    /** 1-based current page. */
    page: number
    pageCount: number
    /** Total matching rows on the server (not just this page). */
    totalRows: number
    onPageChange: (page: number) => void
    /** Rows per page, when the caller lets the pager's Rows control set it
     * (the user's "Default page size" preference). */
    pageSize?: number
    onPageSizeChange?: (size: number) => void
    /** Every id the list's filters match, for "Select all N" across pages.
     * Without it the header checkbox ticks the page only. */
    selectAll?: () => Promise<string[]>
    /** The filters the rows answer to. A selection spans pages while this
     * stays the same, and clears when it changes - a row that no longer
     * matches leaves the selection, as on a client-side list. */
    selectionScope?: string
  }
  /** New rows are on their way for the filters, sort or page just picked: the
   * old ones stay, dimmed. */
  refreshing?: boolean
  /** Server-sorted lists hand their sort state in, so a `SortHeader` click
   * asks the server for a different order instead of shuffling the page it
   * has. The header keeps its arrow and its click; only who does the sorting
   * changes. Omit for client-side sorting. */
  serverSorting?: {
    sorting: SortingState
    onSortingChange: (sorting: SortingState) => void
    /** Which columns the server sorts by - catalog columns included. A
     * column it cannot sort shows a plain header. Omit and catalog columns
     * do not sort while hand-written ones keep their headers. */
    sortable?: (id: string) => boolean
  }
  /** A server-paged list's slim rows carry only its own columns' fields: the
   * table offers every catalog column regardless of the rows, and reports
   * the catalog fields shown so the page can ask the server for them. */
  onAutoFieldsChange?: (keys: string[]) => void
  /** Catalog columns (#243): every field the list's rows carry and every
   * custom field, offered hidden in the Columns menu. On by default for a
   * `tableId` registered with an `api` in lib/tables.ts. `false` opts out;
   * `api` points at a list path directly (a table without a registry entry);
   * `get` finds the list row inside a wrapped row; `exclude` names fields a
   * page leaves out on purpose. */
  autoColumns?:
    | false
    | {
        api?: string | null
        get?: (row: T) => unknown
        exclude?: string[]
      }
  /** Columns can be pinned to the left edge from the Columns menu (on by
   * default). `false` for a table where a pinned column makes no sense - a
   * two-column list that never scrolls sideways. */
  pinnable?: boolean
}

const NO_PINS: string[] = []

// Headless data table for every list page in Danbyte. Hands the column
// definitions in - TanStack Table handles sort + filter + group +
// selection + visibility. The shadcn primitives provide the visual layer.
export interface PagerWordsValue {
  back: string
  forward: string
}
/** The page buttons' words. A wizard whose own footer says Back and
 * Continue renames them so the two never read alike. */
export const PagerWords = createContext<PagerWordsValue>({
  back: "Prev",
  forward: "Next",
})

export function DataTable<T>({
  columns: ownColumns,
  data,
  total,
  groupBy,
  columnsLabel = "Columns",
  renderGroupHeader,
  onSelectedRowsChange,
  selectedRows,
  initialSearch = "",
  onPageRowsChange,
  initialColumnVisibility,
  flexColumn,
  stickyHeader,
  tableId,
  striped,
  enableExport = true,
  exportAll,
  exportName,
  exportTitle,
  rowClassName,
  isPlaceholderRow,
  rowStyle,
  onRowHover,
  onRowClick,
  embedded,
  pagedWhenGrouped,
  unpaged,
  searchable,
  searchPlaceholder,
  serverPagination,
  refreshing,
  serverSorting,
  onAutoFieldsChange,
  autoColumns,
  pinnable = true,
}: DataTableProps<T>) {
  const setMark = useSetMarks()
  const pagerWords = useContext(PagerWords)
  const [localSorting, setLocalSorting] = useState<SortingState>([])
  const sorting = serverSorting ? serverSorting.sorting : localSorting
  const setSorting = (updater: Updater<SortingState>) => {
    const next = typeof updater === "function" ? updater(sorting) : updater
    if (serverSorting) serverSorting.onSortingChange(next)
    else setLocalSorting(next)
  }
  const [columnFilters, setColumnFilters] = useState<ColumnFiltersState>([])
  const [globalFilter, setGlobalFilter] = useState(initialSearch)
  // Show/hide ticks made in this session on a table without saved layouts.
  const [sessionVisibility, setSessionVisibility] = useState<VisibilityState>(
    {}
  )
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({})
  const [grouping] = useState(groupBy ? [groupBy] : [])

  // ─── Display preferences ───────────────────────────────────────────────
  // Row striping follows the user's global `table_stripes` preference unless
  // a `striped` prop overrides it for this specific table.
  const { values: displayPrefs, setPref } = useUserPrefs()
  const { formatDateTime } = useDateFormat()
  const capped = serverPagination
    ? null
    : truncationNotice(total, data.length, !!globalFilter.trim())
  // A capped list page (ListPageShell's `page`): the Download covers the rows
  // that arrived, so it says so (#412). A table that fetches everything for
  // export (`exportAll`) is not cut off.
  const listCap = useListCap()
  // A list page's toolbar row (ListPageShell, #507): the page's main table
  // moves its selection, Download and Columns up beside the search box
  // rather than drawing a second row of controls under it.
  const listToolbar = useListToolbar()
  // Beside a filter panel without a toolbar of its own, the table draws the
  // button that shows and hides it: next to its search box, else in its bar.
  const panelButton = useTablePanelButton()
  const tableKey = useId()
  const rootRef = useRef<HTMLDivElement>(null)
  const claim = listToolbar?.claim
  useLayoutEffect(() => {
    if (!claim || embedded || !rootRef.current) return
    return claim(tableKey, rootRef.current)
  }, [claim, embedded, tableKey])
  const toolbarSlot =
    listToolbar && listToolbar.owner === tableKey ? listToolbar.slot : null
  const exportNote =
    listCap && !exportAll && !serverPagination
      ? listCapExportNote(listCap)
      : null
  const stripes = striped ?? displayPrefs.table_stripes === true

  // ─── Pagination ────────────────────────────────────────────────────────
  // Client-side paging driven by the user's "Default page size" preference
  // (Preferences). Grouped views page too, unless the table opts
  // out with `pagedWhenGrouped={false}`: an unpaged grouped list of
  // thousands of rows froze the Prefixes page (#479). `0` means "show all".
  const prefPageSize = Number(displayPrefs.page_size) || 25
  const paged =
    !serverPagination &&
    !unpaged &&
    prefPageSize > 0 &&
    (!groupBy || pagedWhenGrouped !== false)
  const [pagination, setPagination] = useState({
    pageIndex: 0,
    pageSize: paged ? prefPageSize : 100000,
  })
  useEffect(() => {
    setPagination((p) => ({
      ...p,
      pageIndex: 0,
      pageSize: paged ? prefPageSize : 100000,
    }))
  }, [prefPageSize, paged])

  // ─── Saved column preferences ──────────────────────────────────────────
  const pref = useTablePreference(tableId)

  // ─── Catalog columns (#243) ────────────────────────────────────────────
  // Every field the list's rows carry, and every custom field, as a hidden
  // column the Columns menu offers. Fetched lazily - when the menu is about to
  // open, or when the saved layout shows a column no factory wrote - so a
  // table nobody customises costs no extra request.
  const autoApi =
    embedded || autoColumns === false
      ? null
      : autoColumns?.api !== undefined
        ? autoColumns.api
        : tableApi(tableId)
  const ownIds = useMemo(
    () => new Set(ownColumns.map((c) => c.id).filter(Boolean) as string[]),
    [ownColumns]
  )
  const savedAutoShown = pref.order.some(
    (id) => !ownIds.has(id) && !pref.hidden.includes(id)
  )
  // Slim server rows name only the table's own fields: the catalog is offered
  // whole, and what is shown is asked of the server (onAutoFieldsChange).
  const serverRows = !!onAutoFieldsChange
  const serverSortable = serverSorting?.sortable
  const [catalogWanted, setCatalogWanted] = useState(false)
  const catalogQuery = useListFields(autoApi, catalogWanted || savedAutoShown)
  const catalog = catalogQuery.data
  const deviceFields = useDeviceFieldVisibility(
    !!catalog?.fields.some((f) => f.setting)
  )
  const dcimQuery = useQuery({
    queryKey: ["dcim-choices"],
    queryFn: () => api<DcimChoices>("/api/dcim/choices/"),
    enabled: !!catalog?.fields.some((f) => f.choices),
    staleTime: 60 * 60_000,
  })
  const qc = useQueryClient()
  // Pages pass `get` inline; a ref keeps the built columns stable.
  const getRow = useRef<(row: T) => unknown>((r) => r)
  getRow.current = (autoColumns && autoColumns.get) || ((r: T): unknown => r)
  // Offer a field only when the rows carry its top-level key; remembered so a
  // filter that empties the table does not make columns vanish.
  const seenKeys = useRef(new Set<string>())
  const rowKeySig = catalog
    ? [...collectRowKeys(data, (r) => getRow.current(r), seenKeys.current)]
        .sort()
        .join(" ")
    : ""
  // …and only while its values read as something: a field whose every value
  // so far renders no text (a set of figures) would be a column of dashes.
  const readable = useRef(new Set<string>())
  const unreadable = useRef(new Set<string>())
  const unreadableSig = catalog
    ? unreadableFields(
        catalog.fields,
        data,
        (r) => getRow.current(r),
        readable.current,
        unreadable.current
      ).join(" ")
    : ""
  // Whether, not the object: a page hands in a new one on every render.
  const serverSorted = !!serverSorting
  const autoCols = useMemo<ColumnDef<T, unknown>[]>(() => {
    if (!catalog) return []
    const keys = new Set(rowKeySig.split(" "))
    const blank = new Set(unreadableSig.split(" "))
    const get = (r: T) => getRow.current(r)
    const dcim = dcimQuery.data as Record<string, unknown> | undefined
    const choiceLabel: ChoiceLabel = (f, v) => {
      if (f.options) return inlineChoiceLabel(f, v)
      const list = f.choices ? dcim?.[f.choices] : undefined
      const hit = Array.isArray(list)
        ? (list as { value: string | number; label: string }[]).find(
            (o) => String(o.value) === v
          )
        : undefined
      return hit?.label ?? v
    }
    const fields = catalog.fields.filter(
      (f) =>
        (serverRows || keys.has(f.key.split(".")[0])) &&
        !blank.has(f.key) &&
        !(f.setting && deviceFields[f.setting] === false)
    )
    // A server-sorted table sorts its catalog columns where the server can;
    // the wrap below turns the rest into plain headers.
    const autoSortable = !serverSorted || !!serverSortable
    return [
      ...listFieldColumns<T>(fields, {
        get,
        sortable: autoSortable,
        choiceLabel,
      }),
      ...(serverRows || keys.has("custom_fields")
        ? customFieldColumns<T>(catalog.custom_fields, {
            get,
            defaultHidden: true,
            sortable: autoSortable,
            queryClient: qc,
          })
        : []),
    ]
  }, [
    catalog,
    rowKeySig,
    unreadableSig,
    deviceFields,
    dcimQuery.data,
    serverSorted,
    serverSortable,
    serverRows,
    qc,
  ])
  const excludeSig = (autoColumns && autoColumns.exclude?.join(" ")) || ""
  const columns = useMemo(() => {
    const merged = mergeAutoColumns(
      ownColumns,
      autoCols,
      excludeSig ? excludeSig.split(" ") : []
    )
    if (!serverSortable) return merged
    // The server sorts what it says it can; any other column gets a plain
    // header rather than an arrow that would reorder nothing.
    return merged.map((c): ColumnDef<T, unknown> =>
      c.id && c.enableSorting !== false && !serverSortable(c.id)
        ? ({
            ...c,
            enableSorting: false,
            header:
              typeof c.header === "function"
                ? resolveColumnLabel(c.id, c)
                : c.header,
          } as ColumnDef<T, unknown>)
        : c
    )
  }, [ownColumns, autoCols, excludeSig, serverSortable])

  // Natural leaf-column ids (in definition order) and the subset the user is
  // allowed to manage (hide / reorder). Pinned columns (select, actions) have
  // enableHiding === false and stay put.
  const { allIds, manageableIds } = useMemo(() => {
    const all: string[] = []
    const manageable: string[] = []
    for (const c of columns) {
      const id = (c as { id?: string }).id
      if (!id) continue
      all.push(id)
      if ((c as { enableHiding?: boolean }).enableHiding !== false)
        manageable.push(id)
    }
    return { allIds: all, manageableIds: manageable }
  }, [columns])

  // Visibility is derived, never copied into state once: a session tick, else
  // the saved layout, else the column's default. The saved `order` is the set
  // of columns a layout knows about - an id in it and not in `hidden` is
  // shown, so ticking a hidden-by-default column sticks; an id the layout has
  // never seen (a column added since) takes its default. A layout saved as
  // `hidden` only (older rows) still hides exactly those.
  const visibilityNow = useMemo<VisibilityState>(() => {
    const known = new Set(tableId && pref.loaded ? pref.order : [])
    const hidden = new Set(tableId && pref.loaded ? pref.hidden : [])
    const vis: VisibilityState = {}
    for (const c of columns) {
      const id = c.id
      if (!id) continue
      vis[id] =
        id in sessionVisibility
          ? sessionVisibility[id]
          : known.has(id)
            ? !hidden.has(id)
            : hidden.has(id)
              ? false
              : !(
                  initialColumnVisibility?.[id] === false ||
                  c.meta?.defaultHidden
                )
    }
    return vis
  }, [
    columns,
    sessionVisibility,
    tableId,
    pref.loaded,
    pref.order,
    pref.hidden,
    initialColumnVisibility,
  ])
  // Pages pass `initialColumnVisibility` inline, and a new map or order that
  // says the same thing must not rebuild every cell: both keep their identity
  // until they differ.
  const columnVisibility = useSame(visibilityNow, sameVisibility)

  // The catalog columns on show, for a server-paged list to ask for their
  // fields (slim rows carry only the table's own).
  const shownAutoSig = useMemo(() => {
    if (!serverRows) return ""
    const auto = new Set(autoCols.map((c) => c.id))
    return columns
      .filter((c) => c.id && auto.has(c.id) && columnVisibility[c.id] !== false)
      .map((c) => c.id as string)
      .sort()
      .join(" ")
  }, [serverRows, autoCols, columns, columnVisibility])
  const autoFieldsRef = useRef(onAutoFieldsChange)
  autoFieldsRef.current = onAutoFieldsChange
  useEffect(() => {
    autoFieldsRef.current?.(shownAutoSig ? shownAutoSig.split(" ") : [])
  }, [shownAutoSig])

  // The saved order, re-derived whenever the column set changes - data-gated
  // columns (monitoring, range) and catalog columns mount after their fetch,
  // and an order computed without them would exile them past the pinned
  // actions column. pref.order tracks edits optimistically, so this is live.
  const orderNow = useMemo(
    () =>
      tableId && pref.order.length
        ? applyManageableOrder(
            allIds,
            manageableIds,
            pref.order,
            (id) => columnVisibility[id] !== false
          )
        : [],
    [tableId, pref.order, allIds, manageableIds, columnVisibility]
  )
  const columnOrder = useSame(orderNow, sameOrder)

  // A show/hide toggle from TanStack (the plain Columns dropdown): a session
  // tick, and on a saved-layout table also written through as a layout.
  const onColumnVisibilityChange = (updater: Updater<VisibilityState>) => {
    const next =
      typeof updater === "function" ? updater(columnVisibility) : updater
    const changed: VisibilityState = {}
    for (const [id, v] of Object.entries(next))
      if (columnVisibility[id] !== v) changed[id] = v
    setSessionVisibility((prev) => ({ ...prev, ...changed }))
    if (!tableId || pref.isForced) return
    const seq = manageableSeq(columnOrder, allIds, manageableIds)
    const vis = { ...columnVisibility, ...changed }
    pref.setLayout({
      order: seq,
      hidden: seq.filter((id) => vis[id] === false),
    })
  }
  // Commit a full layout from the Columns menu in ONE atomic write - order +
  // hidden together. (The old per-toggle auto-save could race itself and drop
  // changes / re-check boxes; staging a draft and saving once fixes that.)
  // Saved ids that are not mounted right now - a catalog column before the
  // catalog loaded, a data-gated column - are carried through, not dropped.
  const applyLayout = (
    order: string[],
    hidden: string[],
    pinnedIds?: string[]
  ) => {
    if (pref.isForced) return
    const mounted = new Set(manageableIds)
    const nextOrder = carryUnmounted(order, pref.order, mounted)
    const nextHidden = [
      ...hidden,
      ...pref.hidden.filter((id) => !mounted.has(id) && !hidden.includes(id)),
    ]
    // Pins of columns not mounted right now are carried, like the order.
    const nextPinned = pinnedIds && [
      ...pinnedIds,
      ...pref.pinned.filter(
        (id) => !mounted.has(id) && !pinnedIds.includes(id)
      ),
    ]
    setSessionVisibility({})
    if (tableId)
      pref.setLayout({
        order: nextOrder,
        hidden: nextHidden,
        ...(nextPinned ? { pinned: nextPinned } : {}),
      })
  }
  const resetLayout = () => {
    setSessionVisibility({})
    setWidthsNow(null)
    pref.reset()
  }
  const groupFor = (id: string): ColumnGroup =>
    columns.find((c) => c.id === id)?.meta?.group ?? "columns"
  // Default to every group expanded so the child rows show on first
  // render - collapsing is interactive but a fresh page should reveal
  // its data, not hide it. When the data changes (filter applied, new
  // groups appear), reset back to "all expanded" - otherwise an old
  // expanded-id map silently collapses any group whose id wasn't in it.
  const [expanded, setExpanded] = useState<ExpandedState>(true)
  useEffect(() => {
    setExpanded(true)
  }, [data])

  // A selection follows the object, not its position: when every row has
  // its own distinct `id`, rows are keyed by it, so a filter, a refetch or a
  // deleted neighbour never moves a tick onto another row (#176). Rows
  // without one keep TanStack's index keys.
  const keyById = useMemo(() => hasDistinctIds(data), [data])

  // TanStack only searches columns with an accessor; a searchable table gives
  // its cell-only columns one that reads their text (see searchAccessor).
  const tableColumns = useMemo(
    () => (searchable ? columns.map(searchAccessor) : columns),
    [columns, searchable]
  )
  const defsById = useMemo(
    () => new Map(tableColumns.map((c) => [c.id, c])),
    [tableColumns]
  )

  // ─── Pinned columns ────────────────────────────────────────────────────
  // Pins live in the saved layout next to order + hidden (session state on a
  // table without one). A pinned column keeps its place in the table and
  // sticks to the left edge only once scrolling would carry it past it,
  // after the pinned columns before it (pinLayout, below). The row tick sticks
  // too whenever anything is pinned. Nothing is reordered, so exports and
  // prints keep the table's own column order.
  const [sessionPins, setSessionPins] = useState<string[]>([])
  const pinned = !pinnable ? NO_PINS : tableId ? pref.pinned : sessionPins
  const [frameWidth, setFrameWidth] = useState(0)
  const canPin = (id: string) =>
    pinnable && !UNPINNABLE.has(id) && manageableIds.includes(id)
  const hasSelect = allIds.includes("select")
  const pinKey = pinned.join(" ")
  const manageableKey = manageableIds.join(" ")
  const pinnedSet = useMemo(() => {
    const manageable = new Set(manageableKey.split(" "))
    return pinnedColumns(pinKey ? pinKey.split(" ") : [], {
      hasSelect,
      isShown: (id) => columnVisibility[id] !== false,
      canPin: (id) => manageable.has(id),
      frameWidth,
    })
  }, [pinKey, manageableKey, hasSelect, columnVisibility, frameWidth])
  const setPins = (next: string[]) => {
    if (!tableId) setSessionPins(next)
    else if (!pref.isForced) pref.setLayout({ pinned: next })
  }

  // ─── Column widths ─────────────────────────────────────────────────────
  // Dragged at the edge of a header (ColumnResizeHandle), and part of the
  // saved layout. `widthsNow` is what was just set: all there is on a table
  // without a saved layout, else only until the saved one says the same.
  const [widthsNow, setWidthsNow] = useState<ColumnWidths | null>(null)
  const widths = widthsNow ?? pref.widths
  useEffect(() => setWidthsNow(null), [pref.widths])
  const canSetWidths = pref.loaded && !pref.isForced
  const setWidth = (id: string, width: number | null) => {
    if (width === null && !(id in widths)) return
    const next = { ...widths }
    if (width === null) delete next[id]
    else next[id] = width
    setWidthsNow(next)
    if (tableId) pref.setLayout({ widths: next })
  }
  // While a width is dragged nothing is measured or rendered: a new place for
  // a pinned column would draw every row again at each move.
  const draggingWidth = useRef(false)

  const bodyRef = useRef<HTMLTableSectionElement>(null)
  useOpenRows(bodyRef)
  // "Select all" on a long page: the rows on screen take their tick at once,
  // the ones out of sight right behind them.
  const nearRows = useRef<[number, number] | null>(null)
  const laterSelection = useDeferredValue(rowSelection)
  const isTicked = (id: string, at: number) => {
    const near = nearRows.current
    const now = !near || (at >= near[0] && at <= near[1])
    return !!(now ? rowSelection : laterSelection)[id]
  }

  const table = useReactTable({
    data,
    getRowId: keyById ? rowIdOf : undefined,
    columns: tableColumns,
    state: {
      sorting,
      columnFilters,
      globalFilter,
      columnVisibility,
      columnOrder,
      rowSelection,
      grouping,
      expanded,
      pagination,
    },
    onSortingChange: setSorting,
    manualSorting: !!serverSorting,
    // Text sorts in natural order ("DIMM 2" before "DIMM 10") unless a column
    // sets its own sortingFn; numbers and dates still sort by value.
    defaultColumn: { sortingFn: naturalSortingFn },
    onColumnFiltersChange: setColumnFilters,
    onColumnVisibilityChange: onColumnVisibilityChange,
    onRowSelectionChange: (updater) => {
      nearRows.current = rowsNearScreen(bodyRef.current)
      setRowSelection((prev) => {
        if (typeof updater !== "function") return updater
        try {
          return updater(prev)
        } catch {
          // A tick on a row that has just left the list, while the rows that
          // replace it are still being drawn: there is nothing to tick.
          return prev
        }
      })
    },
    onExpandedChange: setExpanded,
    onPaginationChange: setPagination,
    enableRowSelection: isPlaceholderRow
      ? (row) => !isPlaceholderRow(row.original)
      : true,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    onGlobalFilterChange: setGlobalFilter,
    // The search box matches the words a row shows - object references by
    // name, not by being skipped (see cellSearchText).
    getColumnCanGlobalFilter: columnSearchable,
    globalFilterFn: (row, columnId, value) =>
      matchesSearch(
        cellSearchText(row, columnId, defsById.get(columnId)),
        value
      ),
    getGroupedRowModel: getGroupedRowModel(),
    getExpandedRowModel: getExpandedRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    autoResetPageIndex: false,
    autoResetExpanded: false,
    // When grouping, treat sub-rows as the items to render after the
    // group header - without this, expanded() doesn't reach them.
    getSubRows: (row) =>
      (row as unknown as { subRows?: unknown[] }).subRows as
        never[] | undefined,
  })

  // A list that shrank (rows accepted, a filter ticked) must not leave the
  // pager past its last page - "Page 3 of 2" with no rows.
  const finalPage = Math.max(0, table.getPageCount() - 1)
  useEffect(() => {
    if (!serverPagination && pagination.pageIndex > finalPage)
      setPagination((p) => ({ ...p, pageIndex: finalPage }))
  }, [serverPagination, pagination.pageIndex, finalPage])

  // Footer figures, in one place for the pager's "is there anything to page"
  // question and the row count's grammar.
  const rowTotal =
    serverPagination?.totalRows ??
    (isPlaceholderRow
      ? table
          .getFilteredRowModel()
          .rows.filter((r) => !isPlaceholderRow(r.original)).length
      : table.getFilteredRowModel().rows.length)
  const pageTotal = serverPagination?.pageCount ?? table.getPageCount()

  // A ticked row that leaves the list - deleted, refetched away, or hidden by
  // the list's filters or this table's own search box - leaves the selection
  // too, so a bulk action never reaches a row nobody can see. Rows on other
  // pages stay: that is what "Select all N" ticks.
  // A server-paged table holds one page: a tick on another page is kept (the
  // selection spans pages) and clears with the filters instead (below).
  useEffect(() => {
    if (serverPagination) return
    setRowSelection((prev) => {
      const keys = Object.keys(prev)
      if (keys.length === 0) return prev
      const shown = table.getFilteredRowModel().rowsById
      const grouped = table.getGroupedRowModel().rowsById
      const kept = keys.filter((k) => k in shown || k in grouped)
      if (kept.length === keys.length) return prev
      return Object.fromEntries(kept.map((k) => [k, true]))
    })
    // table is stable; prune when the rows or the filters change
  }, [data, globalFilter, columnFilters])

  // The parent emptied its copy of the selection: clear the ticks to match.
  // Only that edge counts - a caller that passes a fresh [] on every render
  // must never wipe a tick it has not been told about yet.
  const parentHadSelection = useRef(false)
  const lastEmitted = useRef<T[] | null>(null)
  useEffect(() => {
    if (!selectedRows) return
    const had = parentHadSelection.current
    parentHadSelection.current = selectedRows.length > 0
    if (had && selectedRows.length === 0)
      setRowSelection((prev) => (Object.keys(prev).length ? {} : prev))
    // Fewer than it was handed: what a bulk action could not do stays ticked.
    const handed = lastEmitted.current
    if (keyById && selectedRows.length && handed)
      if (selectedRows.length < handed.length)
        setRowSelection(
          Object.fromEntries(selectedRows.map((r) => [rowIdOf(r, 0), true]))
        )
  }, [selectedRows])

  // Server pages: the filters changed, so the ticks on other pages may no
  // longer match - start over, as a client-side list drops filtered rows.
  const scope = serverPagination?.selectionScope
  const firstScope = useRef(true)
  useEffect(() => {
    if (firstScope.current) {
      firstScope.current = false
      return
    }
    setRowSelection((prev) => (Object.keys(prev).length ? {} : prev))
  }, [scope])
  // Rows seen on any page, so a selection spanning pages hands its rows up.
  const seenRows = useRef(new Map<string, T>())
  if (serverPagination && keyById)
    for (const r of data) seenRows.current.set(rowIdOf(r, 0), r)

  const selectedCount = Object.keys(rowSelection).length
  // The header checkbox ticks the page in front of you. When that is only
  // part of the list, the bar says so and offers the rest.
  const spansPages = paged && pageTotal > 1
  const allRowsSelected = spansPages && table.getIsAllRowsSelected()
  const pageSelected =
    spansPages && !allRowsSelected && pageSelectionState(table) === true
  // Server pages: "Select all N" asks the server for every matching id.
  const serverAll = serverPagination?.selectAll
  const [selectingAll, setSelectingAll] = useState(false)
  const serverAllSelected =
    !!serverAll && selectedCount > 0 && selectedCount >= rowTotal
  const serverPageSelected =
    !!serverAll &&
    !serverAllSelected &&
    rowTotal > data.length &&
    data.length > 0 &&
    // Grouped (the prefix list's VRFs): the page's data rows, not banners.
    pageSelectionState(table) === true
  const selectEverything = async () => {
    if (!serverAll) return
    setSelectingAll(true)
    try {
      const ids = await serverAll()
      setRowSelection(Object.fromEntries(ids.map((id) => [id, true])))
    } finally {
      setSelectingAll(false)
    }
  }

  // Bubble the actual row originals up so parents don't have to map keys.
  // Only when the selection actually CHANGED: a parent typically stores this
  // in state, so emitting a fresh array on every `data` identity change turns
  // an unstable upstream memo into an infinite render loop (React #185 - it
  // took down the tenants page). The equality guard keeps every table immune.
  useEffect(() => {
    if (!onSelectedRowsChange) return
    // Across server pages the selection is its keys: a row seen on some page
    // hands up itself, one ticked by "Select all" its id.
    const leaves =
      serverPagination && keyById
        ? Object.keys(rowSelection).map(
            (id) => seenRows.current.get(id) ?? ({ id } as T)
          )
        : table
            .getSelectedRowModel()
            .flatRows.filter((r) => !r.getIsGrouped())
            .map((r) => r.original as T)
    const prev = lastEmitted.current
    if (
      prev &&
      prev.length === leaves.length &&
      prev.every((row, i) => row === leaves[i])
    )
      return
    lastEmitted.current = leaves
    onSelectedRowsChange(leaves)
    // table is stable; re-emit when selection or data changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rowSelection, data])

  // The rows on screen, re-emitted only when they change (same guard).
  const lastPage = useRef<T[] | null>(null)
  useEffect(() => {
    if (!onPageRowsChange) return
    const pageRows = table
      .getRowModel()
      .rows.filter((r) => !r.getIsGrouped())
      .map((r) => r.original as T)
    const prev = lastPage.current
    if (
      prev &&
      prev.length === pageRows.length &&
      prev.every((row, i) => row === pageRows[i])
    )
      return
    lastPage.current = pageRows
    onPageRowsChange(pageRows)
  })

  const hscroll = useTableScroll(stickyHeader)

  // Where each pinned column sticks: measured from its header cell after
  // every render (a column resizing, showing or hiding moves the ones after
  // it), and again whenever the frame or the table changes size.
  const [pins, setPinLayoutState] = useState<PinLayout>(NO_PIN_LAYOUT)
  const [, setMeasure] = useState(0)
  useEffect(() => {
    const frame = hscroll.frameRef.current
    if (!frame) return
    setFrameWidth(frame.clientWidth)
    if (typeof ResizeObserver === "undefined") return
    const ro = new ResizeObserver(() => {
      if (draggingWidth.current) return
      setFrameWidth(frame.clientWidth)
      setMeasure((n) => n + 1)
    })
    ro.observe(frame)
    const t = frame.querySelector("table")
    if (t) ro.observe(t)
    return () => ro.disconnect()
  }, [hscroll.frameRef])
  useLayoutEffect(() => {
    if (draggingWidth.current) return
    const frame = hscroll.frameRef.current
    let next = NO_PIN_LAYOUT
    if (frame && pinnedSet.size) {
      // The leaf header row, in display order.
      const rows = frame.querySelectorAll("thead tr")
      const last = rows[rows.length - 1]
      const cols = last
        ? [...last.querySelectorAll<HTMLElement>("th[data-col]")].map((th) => ({
            id: th.dataset.col ?? "",
            width: th.getBoundingClientRect().width,
          }))
        : []
      next = pinLayout(cols, pinnedSet, frame.clientWidth)
    }
    setPinLayoutState((prev) => (samePinLayout(prev, next) ? prev : next))
  })
  // Which pinned column is stuck furthest right right now - only it carries
  // the divider, and only while it is actually stuck.
  const [stuck, setStuck] = useState<string | null>(null)
  useEffect(() => {
    const scroller = hscroll.frameRef.current?.querySelector<HTMLElement>(
      "[data-slot=table-container]"
    )
    if (!scroller || !Object.keys(pins.left).length) {
      setStuck(null)
      return
    }
    const update = () => setStuck(lastStuck(pins, scroller.scrollLeft))
    update()
    scroller.addEventListener("scroll", update, { passive: true })
    return () => scroller.removeEventListener("scroll", update)
  }, [pins, hscroll.frameRef])
  const visibleColumns = table.getVisibleLeafColumns()
  const shownIds = visibleColumns.map((c) => c.id)
  const stretch = stretchColumn(shownIds, widths, flexColumn)
  const cutCss = cutCellsCss(
    `table[data-widths="${tableKey}"]`,
    shownIds.flatMap((id, i) => (canResize(id) && id in widths ? [i] : []))
  )
  const firstResizable = shownIds.find(canResize)
  const liveRows = table.getRowModel().rows
  // Another page of rows (a filter, a sort, the next page) is drawn behind the
  // old one, in steps the browser can answer a click between: a thousand rows
  // arriving never hold the page. Anything else is drawn at once: a short
  // table, a column shown or moved, and the same rows with new contents, where
  // a cell may hold an input that is being typed in.
  const live = useMemo(
    () => ({ rows: liveRows, columns: visibleColumns }),
    [liveRows, visibleColumns]
  )
  const deferred = useDeferredValue(live)
  const behind =
    Math.max(liveRows.length, deferred.rows.length) > 50 &&
    sameIds(deferred.columns, visibleColumns) &&
    !sameIds(deferred.rows, liveRows)
  const body = behind ? deferred : live

  const rowHandlers = useRef<RowHandlers<T>>({})
  rowHandlers.current = { onRowClick, onRowHover }

  return (
    // min-w-0: a table placed straight into a flex row may shrink below its
    // columns' width - the frame below then scrolls instead of the row growing.
    <div
      ref={rootRef}
      className={cn(
        "flex min-w-0 flex-col gap-2",
        stickyHeader && "min-h-0 flex-1"
      )}
    >
      {searchable && (
        <div data-list-tools className="flex items-center gap-2">
          {panelButton}
          <Input
            value={globalFilter}
            onChange={(e) => {
              setGlobalFilter(e.target.value)
              // Matches start on page one, not past the end of a shorter list.
              table.setPageIndex(0)
            }}
            placeholder={searchPlaceholder ?? "Search…"}
            className="h-8 max-w-xs text-[13px]"
            aria-label="Filter rows"
          />
        </div>
      )}
      {/* Compact bar above the table - only shows up at all if there's
          something to say. Selection count on the left when rows are
          ticked, Columns dropdown on the right. The full row of "36
          rows" duplicating the page-header badge is gone. Embedded tables
          drop the Export + Columns controls (they belong on list pages), so
          the bar only appears there when rows are selected. It wraps rather
          than overflowing, so a narrow pane never cuts Download / Columns off. */}
      {(!embedded || selectedCount > 0 || (panelButton && !searchable)) && (
        <ToolbarBar slot={toolbarSlot}>
          {!searchable && panelButton}
          <span className="flex items-center gap-2 text-xs text-muted-foreground empty:hidden">
            {selectedCount > 0 && (
              <span className="font-medium text-foreground">
                {selectedCount} selected
              </span>
            )}
            {pageSelected && (
              <Button
                variant="link"
                size="sm"
                className="h-auto p-0 text-xs text-foreground"
                onClick={() => table.toggleAllRowsSelected(true)}
              >
                Select all {rowTotal}
              </Button>
            )}
            {allRowsSelected && (
              <Button
                variant="link"
                size="sm"
                className="h-auto p-0 text-xs text-foreground"
                onClick={() => table.toggleAllRowsSelected(false)}
              >
                Clear
              </Button>
            )}
            {serverPageSelected && (
              <Button
                variant="link"
                size="sm"
                className="h-auto p-0 text-xs text-foreground"
                disabled={selectingAll}
                onClick={() => void selectEverything()}
              >
                {selectingAll ? "Selecting…" : `Select all ${rowTotal}`}
              </Button>
            )}
            {serverAllSelected && (
              <Button
                variant="link"
                size="sm"
                className="h-auto p-0 text-xs text-foreground"
                onClick={() => setRowSelection({})}
              >
                Clear
              </Button>
            )}
          </span>
          {!embedded && (
            <div className="ml-auto flex items-center gap-1">
              {enableExport && (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-6 px-2 text-xs"
                      title="Download a pretty snapshot of this view (not re-importable). For editable data, use Import / Export."
                    >
                      <Download className="mr-1 h-3 w-3" />
                      Download
                      {selectedCount > 0 && (
                        <span className="ml-1 text-muted-foreground">
                          ({selectedCount})
                        </span>
                      )}
                      <ChevronDown className="ml-1 h-3 w-3" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" className="min-w-44">
                    {exportNote && selectedCount === 0 && (
                      <DropdownMenuLabel className="num font-normal whitespace-nowrap text-amber-800 dark:text-amber-300">
                        {exportNote}
                      </DropdownMenuLabel>
                    )}
                    {(
                      [
                        ["html", "HTML page (shareable)"],
                        ["xlsx", "Excel (.xlsx)"],
                        ["csv", "CSV (spreadsheet)"],
                        ["print", "Print / Save as PDF"],
                      ] as [ExportFormat, string][]
                    ).map(([fmt, label]) => (
                      <DropdownMenuItem
                        key={fmt}
                        onSelect={() => {
                          const base = exportName || tableId || "export"
                          const opts = {
                            name: base,
                            title: exportTitle || prettifyName(base),
                            generatedAt: formatDateTime(new Date()),
                            note:
                              exportNote && selectedCount === 0
                                ? exportNote
                                : undefined,
                          }
                          // A selection always wins; otherwise a server-paged
                          // table exports everything its filters match.
                          const all =
                            exportAll && selectedCount === 0
                              ? exportAll
                              : undefined
                          // Shown columns that need data first (object
                          // references export as names, not ids).
                          const prepares = table
                            .getVisibleLeafColumns()
                            .map((c) => c.columnDef.meta?.prepareExport)
                            .filter((f) => !!f)
                          if (!all && !prepares.length && !isPlaceholderRow) {
                            exportTable(table, fmt, opts)
                            return
                          }
                          void (async () => {
                            const rows = all
                              ? await all()
                              : isPlaceholderRow
                                ? exportSourceRows(table).filter(
                                    (r) => !isPlaceholderRow(r)
                                  )
                                : undefined
                            const source = rows ?? exportSourceRows(table)
                            await Promise.all(prepares.map((f) => f(source)))
                            exportTable(table, fmt, opts, rows)
                          })()
                        }}
                      >
                        {label}
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
              {tableId ? (
                // Preference-aware: drag to reorder + tick to show, saved as one
                // atomic layout. Reset falls back to the tenant default; the
                // whole thing is read-only when an admin has forced the layout.
                <ColumnsMenu
                  label={columnsLabel}
                  isForced={pref.isForced}
                  hasUserRow={pref.hasUserRow}
                  seq={manageableSeq(columnOrder, allIds, manageableIds)}
                  labelFor={(id) =>
                    resolveColumnLabel(id, table.getColumn(id)?.columnDef)
                  }
                  isHidden={(id) => columnVisibility[id] === false}
                  groupFor={groupFor}
                  loading={!!autoApi && catalogWanted && catalogQuery.isLoading}
                  onIntent={() => autoApi && setCatalogWanted(true)}
                  onApply={applyLayout}
                  onReset={resetLayout}
                  pinned={pinned}
                  canPin={pinnable ? canPin : undefined}
                  defaultName={pref.presetName}
                />
              ) : (
                <DropdownMenu
                  onOpenChange={(o) => o && autoApi && setCatalogWanted(true)}
                >
                  <DropdownMenuTrigger asChild>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-6 px-2 text-xs"
                    >
                      {columnsLabel}
                      <ChevronDown className="ml-1 h-3 w-3" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent
                    align="end"
                    className="max-h-[55vh] w-56 overflow-y-auto"
                  >
                    {table
                      .getAllColumns()
                      .filter((c) => c.getCanHide())
                      .map((c) => {
                        const label = resolveColumnLabel(c.id, c.columnDef)
                        const isPinned = pinned.includes(c.id)
                        return (
                          <div key={c.id} className="flex items-center">
                            <DropdownMenuCheckboxItem
                              className="min-w-0 flex-1"
                              checked={c.getIsVisible()}
                              onCheckedChange={(v) => c.toggleVisibility(!!v)}
                            >
                              <span className="truncate">{label}</span>
                            </DropdownMenuCheckboxItem>
                            {canPin(c.id) && c.getIsVisible() && (
                              <Tooltip>
                                <TooltipTrigger asChild>
                                  <DropdownMenuItem
                                    aria-label={`${isPinned ? "Unpin" : "Pin"} ${label}`}
                                    className={cn(
                                      "h-7 w-7 shrink-0 justify-center p-0",
                                      isPinned
                                        ? "text-foreground"
                                        : "text-muted-foreground"
                                    )}
                                    onSelect={(e) => {
                                      e.preventDefault()
                                      setPins(togglePin(pinned, c.id))
                                    }}
                                  >
                                    {isPinned ? (
                                      <PinOff className="h-3.5 w-3.5" />
                                    ) : (
                                      <Pin className="h-3.5 w-3.5" />
                                    )}
                                  </DropdownMenuItem>
                                </TooltipTrigger>
                                <TooltipContent side="left" variant="default">
                                  {isPinned ? "Unpin" : "Pin left"}
                                </TooltipContent>
                              </Tooltip>
                            )}
                          </div>
                        )
                      })}
                    {Object.keys(widths).length > 0 && (
                      <>
                        <DropdownMenuSeparator />
                        <DropdownMenuItem onSelect={() => setWidthsNow(null)}>
                          Reset widths
                        </DropdownMenuItem>
                      </>
                    )}
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
            </div>
          )}
        </ToolbarBar>
      )}

      {/* Table.
          `overflow-x-auto` lets a wide table (full, non-truncated cells) scroll
          horizontally instead of clipping; it still clips the row hover
          background to the rounded corners (overflow-y computes to auto), so the
          `bg` doesn't leak past the border-radius on first/last rows. It can
          only scroll when it is narrower than the table: every flex item
          between here and the page needs `min-w-0`, or the chain grows to the
          table's width and the page clips it with no scrollbar at all.
          With `stickyHeader` the frame may shrink below the table's height,
          and the table container inside it (the element that scrolls, and so
          the one a sticky header sticks to) shrinks with it.
          A table wider than the frame gets a floating scrollbar under it
          (sticky to the viewport's bottom edge) and edge shadows on the
          sides with more columns - see table-scroll.tsx. */}
      <div
        ref={hscroll.frameRef}
        data-pins={stuck ? "" : undefined}
        className={cn(
          "relative overflow-x-auto rounded-lg border border-border",
          stickyHeader &&
            "flex min-h-0 flex-col [&>[data-slot=table-container]]:min-h-0"
        )}
      >
        {refreshing && (
          // A veil, not an opacity on the rows, which would paint every one of
          // them again. After a moment, so a quick answer does not flash.
          <div
            data-slot="table-veil"
            className="pointer-events-none absolute inset-0 z-[5] animate-in bg-background/40 delay-150 duration-100 fill-mode-both fade-in"
          />
        )}
        {cutCss && <style>{cutCss}</style>}
        <Table
          data-stripes={stripes ? "on" : "off"}
          data-widths={cutCss ? tableKey : undefined}
        >
          {/* The header tint is mixed into an opaque colour, never an alpha:
              rows and columns that scroll under a sticky header (or under the
              pinned actions cell) must not show through it. */}
          <TableHeader
            className={
              stickyHeader
                ? "sticky top-0 z-10 bg-[color-mix(in_oklab,var(--muted)_40%,var(--background))] shadow-[inset_0_-1px_0_var(--border)]"
                : undefined
            }
          >
            {table.getHeaderGroups().map((hg) => (
              <TableRow key={hg.id}>
                {hg.headers.map((h) => {
                  const id = h.column.id
                  const leaf = !h.isPlaceholder && h.subHeaders.length === 0
                  const resizable = leaf && canSetWidths && canResize(id)
                  const width =
                    leaf && canResize(id) && id in widths
                      ? widths[id]
                      : undefined
                  const pin = pinProps(id, pins, stuck)
                  const nameId = `${tableKey}-${h.id}`
                  return (
                    <TableHead
                      key={h.id}
                      data-col={id}
                      {...pin}
                      // A set width: styles.css holds the column to it. "fill" is
                      // one that also takes the free space.
                      {...(width !== undefined && {
                        "data-sized": id === stretch ? "fill" : "",
                        style: {
                          ...pin.style,
                          "--cw": `${width}px`,
                        } as React.CSSProperties,
                      })}
                      // The handle's name is not part of the column's.
                      aria-labelledby={resizable ? nameId : undefined}
                      className={
                        "text-xs " +
                        ((flexColumn && id === flexColumn) ||
                        (leaf && id === stretch)
                          ? "w-full "
                          : "whitespace-nowrap ") +
                        // The chrome columns hug their content. `w-px` + nowrap
                        // is the shrink-to-fit idiom: without it an auto-layout
                        // table pools its slack in the trailing column, which
                        // left a wide empty band in front of the row actions on
                        // every table that doesn't name a flexColumn.
                        (id === "actions" || id === "select" ? "w-px " : "") +
                        // Pin the row-actions column to the right edge so Edit/
                        // Delete stay reachable on wide tables (many columns) that
                        // scroll horizontally, instead of vanishing off the edge.
                        (id === "actions"
                          ? "sticky right-0 z-20 bg-[color-mix(in_oklab,var(--muted)_40%,var(--background))] shadow-[inset_1px_0_0_var(--border)]"
                          : "") +
                        // A pinned column sticks to the left at its measured
                        // offset (pinProps), over an opaque header tint.
                        (id in pins.left
                          ? // Clipped: a sort button hangs over the left edge, and in a
                            // stuck cell it would cover the handle before it.
                            " sticky z-20 overflow-clip bg-[color-mix(in_oklab,var(--muted)_40%,var(--background))]"
                          : "") +
                        (resizable && !(id in pins.left) ? " relative" : "")
                      }
                    >
                      {h.isPlaceholder ? null : leaf && canResize(id) ? (
                        <span id={nameId} className="contents">
                          {flexRender(
                            h.column.columnDef.header,
                            h.getContext()
                          )}
                        </span>
                      ) : (
                        flexRender(h.column.columnDef.header, h.getContext())
                      )}
                      {resizable && (
                        <ColumnResizeHandle
                          label={resolveColumnLabel(id, h.column.columnDef)}
                          width={width}
                          tabStop={id === firstResizable}
                          onDragging={(on) => {
                            draggingWidth.current = on
                          }}
                          onResize={(w) => setWidth(id, w)}
                        />
                      )}
                    </TableHead>
                  )
                })}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody
            ref={bodyRef}
            aria-busy={refreshing || undefined}
            onMouseLeave={onRowHover ? () => onRowHover(null) : undefined}
          >
            {body.rows.length ? (
              body.rows.map((row, at) => {
                // Grouped header row: rendered when the row is a grouping
                // pseudo-row (one per unique groupBy value). Skip rendering
                // it as data - we paint a banner row instead.
                if (row.getIsGrouped()) {
                  const groupVal = row.getValue(grouping[0])
                  const sampleRow = (row.subRows[0]?.original ??
                    null) as T | null
                  return (
                    <TableRow
                      key={row.id}
                      className="bg-muted/30 hover:bg-muted/40"
                      onMouseEnter={
                        onRowHover ? () => onRowHover(null) : undefined
                      }
                    >
                      <TableCell
                        colSpan={table.getVisibleLeafColumns().length}
                        className="py-2"
                      >
                        <button
                          type="button"
                          onClick={row.getToggleExpandedHandler()}
                          className="sticky left-2 inline-flex items-center gap-2 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase hover:text-foreground"
                        >
                          {row.getIsExpanded() ? (
                            <ChevronDown className="h-3 w-3" />
                          ) : (
                            <ChevronRight className="h-3 w-3" />
                          )}
                          {renderGroupHeader && sampleRow ? (
                            renderGroupHeader({
                              value: groupVal,
                              count: isPlaceholderRow
                                ? row.subRows.filter(
                                    (r) => !isPlaceholderRow(r.original)
                                  ).length
                                : row.subRows.length,
                              sampleRow,
                            })
                          ) : (
                            <>
                              {typeof groupVal === "string"
                                ? groupVal
                                : String(groupVal ?? "-")}
                              <span className="ml-1 tracking-normal text-muted-foreground/70 normal-case">
                                {row.subRows.length}{" "}
                                {row.subRows.length === 1 ? "row" : "rows"}
                              </span>
                            </>
                          )}
                        </button>
                      </TableCell>
                    </TableRow>
                  )
                }
                return (
                  <DataTableRow<T>
                    key={row.id}
                    row={row}
                    columns={body.columns}
                    selected={isTicked(row.id, at)}
                    mark={setMark(
                      (row.original as { id?: unknown } | null)?.id
                    )}
                    className={rowClassName?.(row.original)}
                    style={rowStyle?.(row.original)}
                    flexColumn={flexColumn}
                    pins={pins}
                    stuck={stuck}
                    handlers={rowHandlers}
                    clickable={!!onRowClick}
                    hoverable={!!onRowHover}
                    isRowClick={isRowClick}
                  />
                )
              })
            ) : (
              <TableRow>
                <TableCell
                  colSpan={table.getVisibleLeafColumns().length}
                  className="h-24 text-center text-sm text-muted-foreground"
                >
                  No results.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
      <TableScrollProxy scroll={hscroll} className="-mt-2" />

      {/* One capped page of a longer list says so - a detail tab that fetches
          500 rows otherwise looks complete at exactly 500. */}
      {capped && (
        <p className="num px-1 text-[11px] text-muted-foreground">{capped}</p>
      )}

      {/* Pager - shown on every flat (non-grouped) list, even single-page ones,
          so the row count + rows-per-page control are always available (the
          selector persists to Preferences). In `serverPagination`
          mode the same row drives the server's page instead, and the
          rows-per-page control is dropped (the caller owns the page size). */}
      {/* An embedded, server-paged table with one page has nothing to
          page and nothing to say - "3 rows" under three rows is chrome. */}
      {(paged || serverPagination) &&
        !(embedded && serverPagination && pageTotal <= 1) && (
          <div className="flex items-center justify-between gap-2 text-xs whitespace-nowrap text-muted-foreground">
            <span className="num truncate">
              {rowTotal} {rowTotal === 1 ? "row" : "rows"}
            </span>
            <div className="flex shrink-0 items-center gap-2">
              {(!serverPagination || serverPagination.onPageSizeChange) && (
                <span className="flex items-center gap-1">
                  Rows
                  <Select
                    value={String(serverPagination?.pageSize ?? prefPageSize)}
                    onValueChange={(v) => {
                      const n = Number(v)
                      if (serverPagination?.onPageSizeChange) {
                        serverPagination.onPageSizeChange(n)
                        return
                      }
                      table.setPageSize(n)
                      setPref("page_size", n)
                    }}
                  >
                    <SelectTrigger
                      size="sm"
                      className="h-6 w-20 text-xs"
                      aria-label="Rows"
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {[25, 50, 100, 250, 1000].map((n) => (
                        <SelectItem key={n} value={String(n)}>
                          {n}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </span>
              )}
              {/* One page needs no pager: "Page 1 of 1 · Prev · Next" under
                a three-row table is chrome with nothing to do. */}
              {pageTotal > 1 && (
                <span className="num">
                  Page{" "}
                  {serverPagination?.page ??
                    table.getState().pagination.pageIndex + 1}{" "}
                  of {pageTotal}
                </span>
              )}
              {pageTotal > 1 && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-6 px-2 text-xs"
                  onClick={() =>
                    serverPagination
                      ? serverPagination.onPageChange(serverPagination.page - 1)
                      : table.previousPage()
                  }
                  disabled={
                    serverPagination
                      ? serverPagination.page <= 1
                      : !table.getCanPreviousPage()
                  }
                >
                  {pagerWords.back}
                </Button>
              )}
              {pageTotal > 1 && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-6 px-2 text-xs"
                  onClick={() =>
                    serverPagination
                      ? serverPagination.onPageChange(serverPagination.page + 1)
                      : table.nextPage()
                  }
                  disabled={
                    serverPagination
                      ? serverPagination.page >= serverPagination.pageCount
                      : !table.getCanNextPage()
                  }
                >
                  {pagerWords.forward}
                </Button>
              )}
            </div>
          </div>
        )}
    </div>
  )
}

/** What to say under a table holding one capped page of a longer list, or
 * null when it holds the lot. `total` is what the server reported; `shown`
 * is what arrived. */
/** The table's control bar: its own row, or - for a list page's main table -
 * portaled into the page's toolbar row beside the search box. */
function ToolbarBar({
  slot,
  children,
}: {
  slot: HTMLElement | null
  children: ReactNode
}) {
  if (slot) return createPortal(children, slot)
  return (
    <div
      data-list-tools
      className="flex min-h-6 flex-wrap items-center justify-between gap-x-2 gap-y-1"
    >
      {children}
    </div>
  )
}

export function truncationNotice(
  total: number | undefined,
  shown: number,
  searching = false
): string | null {
  if (total == null || !Number.isFinite(total) || total <= shown) return null
  // The search box filters the rows that arrived, so with a capped list it
  // says so rather than let a miss read as "not there".
  if (searching)
    return `Searching the first ${shown.toLocaleString()} of ${total.toLocaleString()} - open the full list to search the rest.`
  return `Showing the first ${shown.toLocaleString()} of ${total.toLocaleString()} - filter or open the full list to see the rest.`
}

// ─── Search box ─────────────────────────────────────────────────────────

/** Columns that hold controls, never data. */
const SEARCH_SKIP = new Set(["select", "actions"])

/** Whether the search box looks at a column: every shown data column, whatever
 * its first row holds (TanStack's default skips a column whose first value is
 * empty or an object - a device list whose first row has no serial would never
 * match a serial). */
export function columnSearchable(column: {
  id: string
  getIsVisible: () => boolean
}): boolean {
  return !SEARCH_SKIP.has(column.id) && column.getIsVisible()
}

/** A cell-only column (no accessor) given one, so the search box can read it:
 * its `meta.export` text, else the row field the column is named after. It
 * stays unsortable unless it said otherwise, and `meta.searchOnly` keeps the
 * export from writing it as a new column. Columns with an accessor, control
 * columns and id-less columns pass through untouched. */
export function searchAccessor<T>(def: ColumnDef<T, unknown>): ColumnDef<T> {
  const id = def.id
  if (!id || SEARCH_SKIP.has(id) || "columns" in def) return def
  if ("accessorKey" in def || "accessorFn" in def) return def
  const exported = def.meta?.export?.value
  return {
    ...def,
    accessorFn: (r: T) =>
      exported
        ? exported(r)
        : r && typeof r === "object"
          ? (r as Record<string, unknown>)[id]
          : undefined,
    enableSorting: def.enableSorting ?? false,
    meta: { ...def.meta, searchOnly: true },
  }
}

/** The words a cell offers the search box - what the export writes for it: a
 * column's `meta.export` text, else its value with object references read as
 * their names. */
export function cellSearchText<T>(
  row: { original: T; getValue: (columnId: string) => unknown },
  columnId: string,
  def: ColumnDef<T, unknown> | undefined
): string {
  const exported = def?.meta?.export?.value
  if (exported) return coerce(exported(row.original))
  return coerce(row.getValue(columnId))
}

/** Case-insensitive substring match; an empty query matches everything. */
export function matchesSearch(text: string, query: unknown): boolean {
  const q = String(query ?? "")
    .trim()
    .toLowerCase()
  if (!q) return true
  return text.toLowerCase().includes(q)
}

// Turn a file-base name ("ip-ranges") into a heading ("Ip Ranges") for the
// export page when no explicit exportTitle is given.
function prettifyName(s: string): string {
  return s.replace(/[_-]/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())
}

// Words a column id spells in lower case that read as acronyms.
const ACRONYMS: Record<string, string> = {
  ip: "IP",
  ips: "IPs",
  vm: "VM",
  vms: "VMs",
  vlan: "VLAN",
  vlans: "VLANs",
  vrf: "VRF",
  vrfs: "VRFs",
  sla: "SLA",
  dhcp: "DHCP",
  dns: "DNS",
  mac: "MAC",
  mtu: "MTU",
  rd: "RD",
  cidr: "CIDR",
  cid: "CID",
  id: "ID",
  asn: "ASN",
  vcpus: "vCPUs",
  oob: "OOB",
  u: "U",
}

// Prettify a column id for the Columns menu: split on `_`/`-`, sentence case,
// acronyms kept ("primary_ip" → "Primary IP", "vlan_id" → "VLAN ID").
function prettifyColumnId(id: string): string {
  return id
    .split(/[_-]/)
    .filter(Boolean)
    .map((w, i) => {
      const lower = w.toLowerCase()
      if (ACRONYMS[lower]) return ACRONYMS[lower]
      return i === 0 ? w.charAt(0).toUpperCase() + w.slice(1) : lower
    })
    .join(" ")
}

// Resolve the human-readable label shown for a column in the Columns menu, in
// priority order: explicit `meta.label` → plain-string `header` → prettified id.
export function resolveColumnLabel(
  id: string,
  columnDef?: { header?: unknown; meta?: { label?: string } }
): string {
  const metaLabel = columnDef?.meta?.label
  if (typeof metaLabel === "string" && metaLabel.trim()) return metaLabel
  if (typeof columnDef?.header === "string" && columnDef.header.trim())
    return columnDef.header
  return prettifyColumnId(id)
}

// ─── Row clicks ──────────────────────────────────────────────────────────

/** The controls a cell can hold: a click on one is the control's own. */
const ROW_CONTROL = [
  "a",
  "button",
  "input",
  "select",
  "textarea",
  "label",
  "summary",
  "[contenteditable='true']",
  "[data-row-click='ignore']",
  ...[
    "button",
    "checkbox",
    "combobox",
    "link",
    "menuitem",
    "option",
    "radio",
    "switch",
    "tab",
  ].map((r) => `[role='${r}']`),
].join(",")

/**
 * Whether a click on a row (`currentTarget`) is the row's own, for
 * `onRowClick`: not on a link, checkbox, button or other control in a cell,
 * not the end of a text selection, and not from a menu or dialog a cell
 * opened (React bubbles those through their portal, from outside the row).
 */
export function isRowClick(e: {
  target: EventTarget | null
  currentTarget: EventTarget | null
  defaultPrevented?: boolean
}): boolean {
  const row = e.currentTarget
  const target = e.target
  if (e.defaultPrevented) return false
  if (!(row instanceof Element) || !(target instanceof Node)) return false
  if (!row.contains(target)) return false
  const el = target instanceof Element ? target : target.parentElement
  const control = el?.closest(ROW_CONTROL)
  if (control && control !== row && row.contains(control)) return false
  const selection = window.getSelection()
  if (selection && !selection.isCollapsed && selection.toString().trim())
    return false
  return true
}

// ─── Column-order helpers ────────────────────────────────────────────────
// Reordering only shuffles the *manageable* columns; pinned ones (select,
// actions) keep their natural slots. `applyManageableOrder` rebuilds the full
// TanStack columnOrder from a desired manageable sequence; `manageableSeq`
// extracts the current manageable sequence back out for the menu.

/** Slot ids the sequence has never seen (new feature columns) at their
 * *designed* position - right after the nearest preceding column the sequence
 * knows - instead of appending them at the far end, where a saved layout from
 * before the column existed would banish it off-screen. A saved layout lists
 * its shown columns before its hidden ones, so the anchor is the nearest
 * *shown* predecessor when `isShown` says which those are - a hidden one sits
 * in the tail and would drag the new column past everything on screen. */
function insertUnknownAtDesignedPosition(
  norm: string[],
  manageableIds: string[],
  isShown?: (id: string) => boolean
): void {
  for (const id of manageableIds) {
    if (norm.includes(id)) continue
    const defIdx = manageableIds.indexOf(id)
    let insertAt = -1
    for (const wantShown of isShown ? [true, false] : [false]) {
      for (let j = defIdx - 1; j >= 0; j--) {
        const prev = manageableIds[j]
        const at = norm.indexOf(prev)
        if (at !== -1 && (!wantShown || isShown!(prev))) {
          insertAt = at + 1
          break
        }
      }
      if (insertAt !== -1) break
    }
    norm.splice(Math.max(insertAt, 0), 0, id)
  }
}

export function applyManageableOrder(
  allIds: string[],
  manageableIds: string[],
  seq: string[],
  isShown?: (id: string) => boolean
): string[] {
  const mset = new Set(manageableIds)
  const norm = seq.filter((id) => mset.has(id))
  insertUnknownAtDesignedPosition(norm, manageableIds, isShown)
  let i = 0
  return allIds.map((id) => (mset.has(id) ? norm[i++] : id))
}

/** `order` from the Columns menu, with the saved ids it could not show (not
 * mounted right now) put back after the nearest saved predecessor it kept. */
export function carryUnmounted(
  order: string[],
  saved: string[],
  mounted: Set<string>
): string[] {
  const out = [...order]
  saved.forEach((id, i) => {
    if (mounted.has(id) || out.includes(id)) return
    let at = -1
    for (let j = i - 1; j >= 0 && at === -1; j--) at = out.indexOf(saved[j])
    out.splice(at + 1, 0, id)
  })
  return out
}

/** The rows an export writes when it is not handed any: the selection, else
 * everything the filters match. */
function exportSourceRows<T>(table: {
  getSelectedRowModel: () => {
    flatRows: { original: T; getIsGrouped: () => boolean }[]
  }
  getFilteredRowModel: () => {
    flatRows: { original: T; getIsGrouped: () => boolean }[]
  }
}): T[] {
  const selected = table
    .getSelectedRowModel()
    .flatRows.filter((r) => !r.getIsGrouped())
  const source = selected.length
    ? selected
    : table.getFilteredRowModel().flatRows.filter((r) => !r.getIsGrouped())
  return source.map((r) => r.original)
}

function manageableSeq(
  columnOrder: string[],
  allIds: string[],
  manageableIds: string[]
): string[] {
  const mset = new Set(manageableIds)
  const base = columnOrder.length ? columnOrder : allIds
  const seq = base.filter((id) => mset.has(id))
  insertUnknownAtDesignedPosition(seq, manageableIds)
  return seq
}

// Re-export the canonical sort-header button helper so call-sites have
// one less import.
export function SortHeader({
  column,
  label,
}: {
  column: {
    toggleSorting: (asc?: boolean) => void
    getIsSorted: () => false | "asc" | "desc"
  }
  label: string
}) {
  const sorted = column.getIsSorted()
  // The active direction reads on the header itself - without it a sort
  // that reorders only a few rows looks like a click that did nothing.
  const Icon =
    sorted === "asc" ? ArrowUp : sorted === "desc" ? ArrowDown : ArrowUpDown
  return (
    <Button
      variant="ghost"
      size="sm"
      className={cn("-ml-3 h-7 px-2 text-xs", sorted && "text-foreground")}
      aria-sort={
        sorted === "asc"
          ? "ascending"
          : sorted === "desc"
            ? "descending"
            : undefined
      }
      onClick={() => column.toggleSorting(sorted === "asc")}
    >
      {/* Cut when the column is narrower; the arrow stays. */}
      <span className="truncate">{label}</span>
      <Icon
        className={cn(
          "ml-1 h-3 w-3 shrink-0",
          sorted ? "opacity-100" : "opacity-60"
        )}
      />
    </Button>
  )
}

/** True when every row has its own `id` (a string or number) and no two
 * share one - the rows can be keyed by it instead of by position. */
export function hasDistinctIds(rows: readonly unknown[]): boolean {
  if (rows.length === 0) return false
  const seen = new Set<string>()
  for (const r of rows) {
    const id = (r as { id?: unknown } | null)?.id
    if (typeof id !== "string" && typeof id !== "number") return false
    const key = String(id)
    if (seen.has(key)) return false
    seen.add(key)
  }
  return true
}

/** `next`, or the value before it while the two are `same`. */
function useSame<V>(next: V, same: (a: V, b: V) => boolean): V {
  const ref = useRef(next)
  if (ref.current !== next && !same(ref.current, next)) ref.current = next
  return ref.current
}

function sameVisibility(a: VisibilityState, b: VisibilityState): boolean {
  const ids = Object.keys(a)
  return (
    ids.length === Object.keys(b).length &&
    ids.every((id) => id in b && a[id] === b[id])
  )
}

/** The same rows, or columns, in the same places, whatever they hold. */
function sameIds(a: { id: string }[], b: { id: string }[]): boolean {
  return (
    a === b || (a.length === b.length && a.every((x, i) => x.id === b[i].id))
  )
}

function sameOrder(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((id, i) => id === b[i])
}

// Top-level rows by their own id; sub-rows as TanStack keys them.
function rowIdOf<T>(row: T, index: number, parent?: { id: string }): string {
  return parent
    ? `${parent.id}.${index}`
    : String((row as { id: string | number }).id)
}

// The data rows on the current page of a grouped table. A group banner is
// not one: ticking it would tick its whole group, rows on other pages too.
function groupedPageRows<T>(table: TanstackTable<T>) {
  return table
    .getRowModel()
    .rows.filter((r) => !r.getIsGrouped() && r.getCanSelect())
}

// The header checkbox state for the page in front of you.
function pageSelectionState<T>(
  table: TanstackTable<T>
): boolean | "indeterminate" {
  if (!table.getState().grouping.length)
    return (
      table.getIsAllPageRowsSelected() ||
      (table.getIsSomePageRowsSelected() && "indeterminate")
    )
  const rows = groupedPageRows(table)
  const ticked = rows.filter((r) => r.getIsSelected()).length
  if (rows.length > 0 && ticked === rows.length) return true
  return ticked > 0 ? "indeterminate" : false
}

// Tick or clear the page's rows; on a grouped table only its data rows.
function togglePageRows<T>(table: TanstackTable<T>, value: boolean) {
  if (!table.getState().grouping.length) {
    table.toggleAllPageRowsSelected(value)
    return
  }
  const ids = groupedPageRows(table).map((r) => r.id)
  table.setRowSelection((old) => {
    const next = { ...old }
    for (const id of ids) {
      if (value) next[id] = true
      else delete next[id]
    }
    return next
  })
}

// Selection cell helpers
export const selectionColumn = <T,>(): ColumnDef<T> => ({
  id: "select",
  enableSorting: false,
  enableHiding: false,
  header: ({ table }) => (
    <Checkbox
      checked={pageSelectionState(table)}
      onCheckedChange={(v) => togglePageRows(table, !!v)}
      aria-label="Select all"
    />
  ),
  cell: ({ row }) => (
    <Checkbox
      checked={row.getIsSelected()}
      onCheckedChange={(v) => row.toggleSelected(!!v)}
      aria-label="Select row"
    />
  ),
})
