import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"
import { ChevronRight, Download } from "lucide-react"

import { apiAll } from "@/lib/api-all"
import type { ChangeAction, ChangeLogEntry, FieldChange } from "@/lib/api"
import { downloadBlob, toCsv } from "@/lib/table-export"
import { DIFF_NEW, DIFF_OLD } from "@/components/diff-value"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { DataTable, SortHeader } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { QueryError } from "@/components/query-error"
import { TimeCell } from "@/components/cells/time-ago"
import { UserName } from "@/components/user-avatar"

const ACTION_VARIANT: Record<
  ChangeAction,
  "success" | "warning" | "destructive"
> = { create: "success", update: "warning", delete: "destructive" }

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
        value: (e) =>
          [
            e.cause,
            ...Object.entries(e.changes).map(
              ([f, c]) => `${f}: ${diffText(c)}`
            ),
          ]
            .filter(Boolean)
            .join("; "),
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

/** Field-level diff, revealed in place from the "Changes" cell - the same
 * treatment the global Change log uses. */
function ChangesCell({ e }: { e: ChangeLogEntry }) {
  const [open, setOpen] = useState(false)
  const fields = Object.entries(e.changes)
  // Why a derived write happened ("Requirement 'WMS to Broker': …").
  const cause = e.cause ? (
    <div className="text-xs text-muted-foreground">{e.cause}</div>
  ) : null
  if (fields.length === 0)
    return cause ?? <span className="text-muted-foreground">-</span>
  return (
    <div className="space-y-1.5">
      {cause}
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground"
      >
        <ChevronRight
          className={`h-3.5 w-3.5 transition-transform ${open ? "rotate-90" : ""}`}
        />
        {fields.length} field{fields.length === 1 ? "" : "s"}
      </button>
      {open && (
        <table className="text-xs">
          <tbody>
            {fields.map(([f, c]) => (
              <tr key={f}>
                <td className="py-0.5 pr-4 align-top font-mono text-muted-foreground">
                  {f}
                </td>
                <td className={`py-0.5 pr-2 align-top font-mono ${DIFF_OLD}`}>
                  <FieldVal
                    value={c.old}
                    label={c.old_label}
                    hidden={c.old_hidden}
                  />
                </td>
                <td className="py-0.5 pr-2 align-top text-muted-foreground">
                  →
                </td>
                <td className={`py-0.5 align-top font-mono ${DIFF_NEW}`}>
                  <FieldVal
                    value={c.new}
                    label={c.new_label}
                    hidden={c.new_hidden}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}

/** FK fields carry a server-resolved label (e.g. the VLAN name); show it with
 * the raw UUID kept muted beside it. */
function FieldVal({
  value,
  label,
  hidden,
}: {
  value: unknown
  label?: string
  hidden?: boolean
}) {
  // A related row the caller may not view: the server sends neither its
  // name nor its id.
  if (hidden) return <span className="text-muted-foreground">hidden</span>
  if (label) {
    return (
      <span>
        {label} <span className="text-muted-foreground/60">({fmt(value)})</span>
      </span>
    )
  }
  // A list of lines - a cabinet's rails before and after, one per rail -
  // reads one per line rather than as a JSON array.
  if (isLines(value))
    return (
      <>
        {value.map((line, i) => (
          <span key={i} className="block">
            {line}
          </span>
        ))}
      </>
    )
  return <>{fmt(value)}</>
}

const isLines = (v: unknown): v is string[] =>
  Array.isArray(v) && v.length > 0 && v.every((x) => typeof x === "string")

function fmt(v: unknown): string {
  if (v === null || v === undefined || v === "") return "∅"
  if (typeof v === "object") return JSON.stringify(v)
  return String(v)
}

/** Summarise a field diff for a flat CSV cell. */
function diffText(c: FieldChange): string {
  const old = c.old_hidden ? "hidden" : (c.old_label ?? fmt(c.old))
  const next = c.new_hidden ? "hidden" : (c.new_label ?? fmt(c.new))
  return `${old} → ${next}`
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
      Object.entries(e.changes)
        .map(([f, c]) => `${f}: ${diffText(c)}`)
        .join("; "),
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
