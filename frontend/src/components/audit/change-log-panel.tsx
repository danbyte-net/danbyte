import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"
import { Download } from "lucide-react"

import { apiAll } from "@/lib/api-all"
import type { ChangeLogEntry } from "@/lib/api"
import { downloadBlob, toCsv } from "@/lib/table-export"
import {
  ACTION_VARIANT,
  ChangesCell,
  entryLines,
} from "@/components/audit/entry-changes"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { DataTable, SortHeader } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { QueryError } from "@/components/query-error"
import { TimeCell } from "@/components/cells/time-ago"
import { UserName } from "@/components/user-avatar"

const COLUMNS: ColumnDef<ChangeLogEntry>[] = [
  {
    id: "when",
    accessorFn: (e) => e.timestamp,
    header: ({ column }) => <SortHeader column={column} label="When" />,
    cell: ({ row }) => (
      // Deep-link to the entry's detail page (full pre/post + diff).
      <Link
        to="/audit-log/$id"
        params={{ id: row.original.id }}
        className="link"
      >
        <TimeCell iso={row.original.timestamp} />
      </Link>
    ),
  },
  {
    id: "user",
    accessorFn: (e) => e.user_name || "system",
    header: ({ column }) => <SortHeader column={column} label="User" />,
    cell: ({ row }) => (
      <UserName
        name={row.original.user_name || "system"}
        avatar={row.original.user_avatar}
      />
    ),
  },
  {
    id: "action",
    accessorKey: "action",
    header: ({ column }) => <SortHeader column={column} label="Action" />,
    cell: ({ row }) => (
      <Badge
        variant={ACTION_VARIANT[row.original.action]}
        className="capitalize"
      >
        {row.original.action_display}
      </Badge>
    ),
  },
  {
    id: "changes",
    enableSorting: false,
    header: "Changes",
    cell: ({ row }) => <ChangesCell e={row.original} />,
    // The search box reads the diff, folded or not: field names and values.
    meta: {
      export: {
        value: (e) => [e.cause, ...entryLines(e)].filter(Boolean).join("; "),
      },
    },
  },
]

/** The changed object, for a history that holds rows of related objects
 * too (a device's dependencies). */
const OBJECT_COLUMN: ColumnDef<ChangeLogEntry> = {
  id: "object",
  accessorFn: (e) => e.object_repr,
  header: ({ column }) => <SortHeader column={column} label="Object" />,
  cell: ({ row }) => (
    <span className="line-clamp-1 block">
      <span className="text-muted-foreground">
        {row.original.object_label}{" "}
      </span>
      {row.original.object_repr}
    </span>
  ),
}

/**
 * Per-object change history - drop into a detail-page "Change log" tab. Renders
 * the same table look as the global Change log (When / User / Action / Changes
 * with an expandable field-level diff) and offers a CSV export of the object's
 * full history. Reads /api/changelog filtered to one object.
 *
 * ``relatedIds`` adds the history of related rows that live with the object
 * (a device's dependencies, #450) through ``?object_ids=``, with an Object
 * column naming each row.
 */
export function ChangeLogPanel({
  objectType,
  objectId,
  relatedIds,
  withObject = false,
}: {
  objectType: string
  objectId: string
  relatedIds?: string[]
  /** The history names other objects too: a group's holds who joined it. */
  withObject?: boolean
}) {
  const related = relatedIds ?? []
  const q = useQuery({
    queryKey: ["changelog", objectType, objectId, related],
    queryFn: () =>
      apiAll<ChangeLogEntry>(
        related.length
          ? `/api/changelog/?object_ids=${[objectId, ...related].join(",")}`
          : `/api/changelog/?object_type=${objectType}&object_id=${objectId}`
      ),
    // History should always reflect the latest writes - refetch whenever the
    // tab is opened rather than honouring the global 30s staleTime.
    staleTime: 0,
    refetchOnMount: "always",
  })
  const rows = q.data?.results ?? []

  if (q.isError) return <QueryError error={q.error} />

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <span className="text-[11px] text-muted-foreground">
          {rows.length} change{rows.length === 1 ? "" : "s"}
        </span>
        <Button
          size="sm"
          variant="outline"
          className="ml-auto"
          disabled={rows.length === 0}
          onClick={() => exportChangelogCsv(rows, objectType, objectId)}
        >
          <Download className="h-3.5 w-3.5" />
          Export CSV
        </Button>
      </div>

      {q.data && rows.length === 0 ? (
        <EmptyState title="No recorded changes for this object yet." />
      ) : (
        <DataTable
          data={rows}
          total={q.data?.count}
          columns={
            related.length || withObject
              ? [COLUMNS[0], OBJECT_COLUMN, ...COLUMNS.slice(1)]
              : COLUMNS
          }
          flexColumn="changes"
          embedded
          searchable
          searchPlaceholder="Search changes…"
        />
      )}
    </div>
  )
}

const CSV_COLUMNS = ["timestamp", "user", "action", "object", "changes"].map(
  (header) => ({ header })
)

/** The History tab's CSV, written by the shared toCsv() so a name or value
 * that starts like a formula stays text (#566). */
export function changelogCsv(rows: ChangeLogEntry[]): string {
  return toCsv(
    CSV_COLUMNS,
    rows.map((e) => [
      e.timestamp,
      e.user_name || "system",
      e.action,
      e.object_repr,
      entryLines(e).join("; "),
    ])
  )
}

function exportChangelogCsv(
  rows: ChangeLogEntry[],
  objectType: string,
  objectId: string
) {
  downloadBlob(
    `changelog-${objectType}-${objectId.slice(0, 8)}.csv`,
    "text/csv;charset=utf-8",
    changelogCsv(rows)
  )
}
