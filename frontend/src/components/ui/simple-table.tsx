import * as React from "react"

import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { ScrollFrame } from "@/components/table-scroll"
import { ChevronRight } from "lucide-react"

import { useSetMarks } from "@/lib/change-set"
import { cn } from "@/lib/utils"

export interface SimpleColumn<T> {
  /** Stable id (used as the React key for header/cells). */
  id: string
  header: React.ReactNode
  cell: (row: T, index: number) => React.ReactNode
  /** Absorb the extra horizontal space, shared when several columns do. */
  flex?: boolean
  /** Right-align the column (numbers, actions). */
  align?: "right"
  /** Extra classes for both the header cell and body cells. */
  className?: string
  /** For the cells only, not the header. */
  cellClassName?: string
  /** Stays at the right edge while the table scrolls sideways: the row's
   * buttons, as in DataTable. */
  stuck?: boolean
}

/**
 * A read-only table that reproduces the exact chrome of the shared
 * {@link DataTable} - rounded bordered container, canonical header/row/cell
 * styling, central hover - but *without* the toolbar (sort, Columns menu,
 * Export). Use it for embedded tables (device SNMP tab, reconcile inbox) so
 * they look identical to the list-page tables without dragging a per-card
 * toolbar into every section.
 */
export function SimpleTable<T>({
  columns,
  data,
  getRowKey,
  empty = "No results.",
  renderExpanded,
  canExpand,
  rowProps,
  bare = false,
  initialOpen = null,
  Row = TableRow,
}: {
  columns: SimpleColumn<T>[]
  data: T[]
  getRowKey: (row: T, index: number) => React.Key
  empty?: React.ReactNode
  /** Rows open: a chevron column appears, and the row's own content is
   * rendered under it when opened. One row open at a time. */
  renderExpanded?: (row: T, index: number) => React.ReactNode
  /** Which rows have something to open; all of them by default. */
  canExpand?: (row: T) => boolean
  /** Extra attributes of a row, e.g. a `data-` key. */
  rowProps?: (row: T) => Record<`data-${string}`, string>
  /** No frame of its own: for a table under an opened row. */
  bare?: boolean
  /** The key of the row that starts open, e.g. the one a link named. */
  initialOpen?: React.Key | null
  /** Draws the rows, for ones that can be dragged. Its `data-key` is the
   * row's key. */
  Row?: React.ComponentType<React.ComponentProps<typeof TableRow>>
}) {
  const [open, setOpen] = React.useState<React.Key | null>(initialOpen)
  const setMark = useSetMarks()
  // Several elastic columns share the width: at 100% each, the first would
  // take it all and push the others out of the table.
  const elastic = columns.filter((c) => c.flex).length
  const share = elastic > 1 ? { width: `${100 / elastic}%` } : undefined
  const span = columns.length + (renderExpanded ? 1 : 0)
  return (
    <ScrollFrame className={bare ? "" : "rounded-lg border border-border"}>
      <Table>
        <TableHeader>
          <TableRow>
            {renderExpanded && <TableHead className="w-8" />}
            {columns.map((c) => (
              <TableHead
                key={c.id}
                style={c.flex ? share : undefined}
                className={cn(
                  "text-xs",
                  c.flex ? "w-full" : "whitespace-nowrap",
                  c.align === "right" && "text-right",
                  c.stuck &&
                    "sticky right-0 z-20 bg-[color-mix(in_oklab,var(--muted)_40%,var(--background))] shadow-[inset_1px_0_0_var(--border)]",
                  c.className
                )}
              >
                {c.header}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {data.length ? (
            data.map((row, i) => {
              const key = getRowKey(row, i)
              const opens = renderExpanded && (canExpand?.(row) ?? true)
              const isOpen = opens && open === key
              return (
                <React.Fragment key={key}>
                  <Row
                    data-key={Row === TableRow ? undefined : key}
                    data-set-mark={setMark(
                      (row as { id?: unknown } | null)?.id
                    )}
                    {...rowProps?.(row)}
                    className={cn(
                      opens && "cursor-pointer",
                      // Marked from outside, e.g. by the bar above a table.
                      "data-hot:bg-muted/50"
                    )}
                    onClick={
                      opens ? () => setOpen(isOpen ? null : key) : undefined
                    }
                  >
                    {renderExpanded && (
                      <TableCell className="w-8 py-2 pr-0">
                        {opens && (
                          <ChevronRight
                            className={cn(
                              "h-3.5 w-3.5 text-muted-foreground transition-transform",
                              isOpen && "rotate-90"
                            )}
                          />
                        )}
                      </TableCell>
                    )}
                    {columns.map((c) => (
                      <TableCell
                        key={c.id}
                        style={c.flex ? share : undefined}
                        className={cn(
                          "py-2 text-sm",
                          c.flex
                            ? "w-full max-w-0 truncate"
                            : "whitespace-nowrap",
                          c.align === "right" && "text-right",
                          c.stuck &&
                            "stuck-cell sticky right-0 z-[1] shadow-[inset_1px_0_0_var(--border)]",
                          c.className,
                          c.cellClassName
                        )}
                      >
                        {c.cell(row, i)}
                      </TableCell>
                    ))}
                  </Row>
                  {isOpen && (
                    <TableRow className="hover:bg-transparent">
                      <TableCell colSpan={span} className="bg-muted/30 py-3">
                        {renderExpanded(row, i)}
                      </TableCell>
                    </TableRow>
                  )}
                </React.Fragment>
              )
            })
          ) : (
            <TableRow>
              <TableCell
                colSpan={span}
                className="h-16 text-center text-sm text-muted-foreground"
              >
                {empty}
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
    </ScrollFrame>
  )
}
