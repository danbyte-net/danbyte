import { memo, useEffect, useLayoutEffect, useMemo, useRef } from "react"
import type {
  ComponentType,
  CSSProperties,
  MouseEvent as ReactMouseEvent,
  ReactNode,
  RefObject,
} from "react"
import { flexRender } from "@tanstack/react-table"
import type { Cell, Column, Row } from "@tanstack/react-table"

import { TableCell } from "@/components/ui/table"
import type { PinLayout } from "@/lib/column-pins"
import { cn } from "@/lib/utils"

// ─── One data row of DataTable ───────────────────────────────────────────
//
// A row renders again only when something it shows changed: its own data, the
// columns, its tick, its class or style. A tick therefore renders one row, not
// the page. The rule for a caller: whatever a row shows comes from the row's
// data, from the columns (a new array when what they close over changed) or
// from `rowClassName` / `rowStyle`, which are read for every row on every
// render of the table. A ref or a variable changed in place is not seen.

/** The columns whose cells follow the row's tick; the rest keep what they
 * rendered when it changes. */
const FOLLOWS_TICK = new Set(["select"])

export interface RowHandlers<T> {
  onRowClick?: (row: T, event: ReactMouseEvent<HTMLTableRowElement>) => void
  onRowHover?: (row: T | null) => void
}

export interface DataTableRowProps<T> {
  row: Row<T>
  /** The columns shown, in order. */
  columns: Column<T>[]
  selected: boolean
  /** What the change set being shown does to it (useSetMarks). */
  mark?: string
  className?: string
  style?: CSSProperties
  flexColumn?: string
  pins: PinLayout
  /** The pinned column that carries the divider. */
  stuck: string | null
  /** The table's current handlers, read when the event fires. */
  handlers: RefObject<RowHandlers<T>>
  clickable: boolean
  hoverable: boolean
  isRowClick: (e: ReactMouseEvent<HTMLTableRowElement>) => boolean
}

/** Whether two rows show the same thing: the same object in the same place.
 * A list built again around unchanged objects hands out new rows for them. */
function sameRow<T>(a: Row<T>, b: Row<T>): boolean {
  return (
    a === b ||
    (a.original === b.original &&
      a.id === b.id &&
      a.index === b.index &&
      a.depth === b.depth &&
      a.subRows.length === 0 &&
      b.subRows.length === 0)
  )
}

function sameStyle(a?: CSSProperties, b?: CSSProperties): boolean {
  if (a === b) return true
  if (!a || !b) return false
  const keys = Object.keys(a) as (keyof CSSProperties)[]
  return (
    keys.length === Object.keys(b).length && keys.every((k) => a[k] === b[k])
  )
}

function sameProps<T>(
  a: DataTableRowProps<T>,
  b: DataTableRowProps<T>
): boolean {
  return (
    a.columns === b.columns &&
    sameRow(a.row, b.row) &&
    a.selected === b.selected &&
    a.className === b.className &&
    sameStyle(a.style, b.style) &&
    a.flexColumn === b.flexColumn &&
    a.pins === b.pins &&
    a.stuck === b.stuck &&
    a.handlers === b.handlers &&
    a.clickable === b.clickable &&
    a.mark === b.mark &&
    a.hoverable === b.hoverable &&
    a.isRowClick === b.isRowClick
  )
}

/** Mark a row while something in it is open (a menu, a branch of a tree), for
 * its tint. `TableRow` asks with `:has()`; on a row that makes the browser
 * restyle all its cells, and every row after it, at each tick. */
function markOpen(tr: Element) {
  tr.toggleAttribute(
    "data-open-in",
    !!tr.querySelector('[aria-expanded="true"]')
  )
}

/** Keeps the mark right while a cell opens and closes things on its own.
 * `ref` is on the table's body. */
export function useOpenRows(ref: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const body = ref.current
    if (!body || typeof MutationObserver === "undefined") return
    const observer = new MutationObserver((changes) => {
      const rows = new Set<Element>()
      for (const c of changes) {
        const tr = (c.target as Element).closest("tr")
        if (tr) rows.add(tr)
      }
      rows.forEach(markOpen)
    })
    observer.observe(body, {
      subtree: true,
      attributeFilter: ["aria-expanded"],
    })
    return () => observer.disconnect()
  }, [ref])
}

/** A row's own background goes in as a variable: styles.css paints it on the
 * row and its stuck cells alike, and hover and selection still win. */
function rowStyleProps(style?: CSSProperties): CSSProperties | undefined {
  if (!style?.backgroundColor) return style
  const { backgroundColor, ...rest } = style
  return { ...rest, "--row-color": backgroundColor } as CSSProperties
}

/** Sticky props for a pinned column's cell; none for the rest. */
export function pinProps(id: string, pins: PinLayout, stuck: string | null) {
  return id in pins.left
    ? {
        "data-pinned": "",
        "data-pin-last": stuck === id ? "" : undefined,
        style: { left: pins.left[id] },
      }
    : {}
}

/** What a column draws in one cell. The renderer is called, not mounted as a
 * component: columns built again (a facet ticked, a status that arrived) hand
 * out new functions, and mounting those would throw away and rebuild every
 * cell's DOM. So a `cell` function calls no hooks; a cell that needs one
 * returns a component. */
function CellContent<T>({ cell }: { cell: Cell<T, unknown> }): ReactNode {
  const render = cell.column.columnDef.cell
  if (typeof render === "function" && !isClassComponent(render))
    return render(cell.getContext()) as ReactNode
  return flexRender(render, cell.getContext())
}

function isClassComponent(fn: unknown): fn is ComponentType {
  return !!(fn as { prototype?: { isReactComponent?: unknown } }).prototype
    ?.isReactComponent
}

function renderCell<T>(
  cell: Cell<T, unknown>,
  flexColumn: string | undefined,
  pins: PinLayout,
  stuck: string | null
) {
  const id = cell.column.id
  if (id === "select")
    // `TableCell` asks `:has([role=checkbox])` for its padding, which makes the
    // browser restyle the rest of the row when the box is ticked; this column
    // is known to hold one. The box keeps its size, so its mark lays out
    // alone, not the whole table.
    return (
      <td
        key={cell.id}
        data-slot="table-cell"
        {...pinProps(id, pins, stuck)}
        className={cn(
          "w-px p-2 pr-0 align-middle text-sm whitespace-nowrap [&_[role=checkbox]]:[contain:size_layout]",
          id in pins.left && "stuck-cell sticky z-[1]"
        )}
      >
        <CellContent cell={cell} />
      </td>
    )
  return (
    <TableCell
      key={cell.id}
      {...pinProps(id, pins, stuck)}
      className={
        "py-2 text-sm " +
        // Never truncate. The flex column still absorbs extra
        // width, but shows its content in full; if that makes
        // the table wider than its container, the wrapper
        // scrolls horizontally instead of clipping cells.
        (flexColumn && id === flexColumn
          ? "w-full whitespace-nowrap "
          : "whitespace-nowrap ") +
        // Chrome columns hug their content (see the header
        // note), and the actions sit at the row's right edge.
        (id === "actions" ? "w-px text-right " : "") +
        // Keep the row-actions column pinned to the right edge
        // (see the header note) so it never scrolls out of reach.
        (id === "actions"
          ? "stuck-cell sticky right-0 shadow-[inset_1px_0_0_var(--border)]"
          : "") +
        // Pinned: sticky at its offset; styles.css paints
        // the row's own stripe / hover / selected tint over
        // an opaque base so nothing shows through.
        (id in pins.left ? " stuck-cell sticky z-[1]" : "")
      }
    >
      <CellContent cell={cell} />
    </TableCell>
  )
}

function DataTableRowInner<T>({
  row: liveRow,
  columns,
  selected,
  className,
  style,
  mark,
  flexColumn,
  pins,
  stuck,
  handlers,
  clickable,
  hoverable,
  isRowClick,
}: DataTableRowProps<T>) {
  // The row the cells were made from, kept while it shows the same thing: a
  // tick after a refetch then renders the tick alone.
  const kept = useRef({ row: liveRow, columns })
  if (kept.current.columns !== columns || !sameRow(kept.current.row, liveRow))
    kept.current = { row: liveRow, columns }
  const row = kept.current.row

  const cells = useMemo(
    () =>
      row
        .getVisibleCells()
        .map((cell) => renderCell(cell, flexColumn, pins, stuck)),
    [row, columns, flexColumn, pins, stuck]
  )
  // The same elements come back for the cells a tick leaves alone, which is
  // what lets React skip them.
  const shown = useMemo(
    () =>
      row
        .getVisibleCells()
        .map((cell, i) =>
          FOLLOWS_TICK.has(cell.column.id)
            ? renderCell(cell, flexColumn, pins, stuck)
            : cells[i]
        ),
    [cells, selected]
  )

  const ref = useRef<HTMLTableRowElement>(null)
  useLayoutEffect(() => {
    if (ref.current) markOpen(ref.current)
  })

  return (
    <tr
      ref={ref}
      data-slot="table-row"
      // Not `data-state`: rules elsewhere hang on that one, and the browser
      // restyles everything in the row and every row after it when it changes.
      data-ticked={selected ? "" : undefined}
      data-set-mark={mark}
      // `isolate`: the browser keeps each row's painting apart, so a tick
      // paints one row. Inside a sideways scroller it otherwise paints every
      // row of the page, on screen or not.
      className={cn(
        "isolate border-b hover:bg-muted/50 data-[open-in]:bg-muted/50 data-[ticked]:bg-muted",
        className,
        clickable && "cursor-pointer"
      )}
      data-tinted={style?.backgroundColor ? "" : undefined}
      style={rowStyleProps(style)}
      onMouseEnter={
        hoverable
          ? () => handlers.current.onRowHover?.(row.original)
          : undefined
      }
      onClick={
        clickable
          ? (e) => {
              if (isRowClick(e)) handlers.current.onRowClick?.(row.original, e)
            }
          : undefined
      }
    >
      {shown}
    </tr>
  )
}

export const DataTableRow = memo(
  DataTableRowInner,
  sameProps
) as typeof DataTableRowInner
