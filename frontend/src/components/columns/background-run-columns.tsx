import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { BackgroundRun } from "@/lib/api"
import {
  isRunActive,
  progressText,
  runKind,
  RunStateBadge,
  tally,
} from "@/components/background-run"
import { TimeCell } from "@/components/cells/time-ago"
import { PersonLink } from "@/components/user-avatar"

const muted = "text-xs text-muted-foreground"

/** What the row says it came to. */
export function runResult(run: BackgroundRun): string {
  if (run.state === "queued") return run.waiting
  if (run.state === "running" && run.total === null) return "Reading the file…"
  if (isRunActive(run)) {
    const failed = run.counts.failed ?? 0
    const at = `${run.checking ? "Checking " : ""}${progressText(run)}`
    return failed ? `${at}, ${failed.toLocaleString()} failed` : at
  }
  if (run.state === "failed") return run.stopped_at || run.detail
  if (run.state === "cancelled") return `${progressText(run)} done`
  return tally(run.counts, run.dry_run) || "Nothing to do"
}

/** Imports and exports that ran by themselves. `others`: some rows were
 * started by someone else, so the table says by whom. */
export function backgroundRunColumns(
  others: boolean
): ColumnDef<BackgroundRun>[] {
  const cols: ColumnDef<BackgroundRun>[] = [
    {
      id: "title",
      header: "Objects",
      accessorKey: "title",
      cell: ({ row }) => (
        <Link
          to="/import/runs/$runId"
          params={{ runId: row.original.id }}
          className="link"
        >
          {row.original.title}
        </Link>
      ),
    },
    {
      id: "kind",
      header: "What",
      accessorFn: runKind,
      cell: ({ getValue }) => getValue<string>(),
    },
    {
      id: "state",
      header: "Status",
      accessorKey: "state",
      cell: ({ row }) => <RunStateBadge run={row.original} />,
    },
    {
      id: "result",
      header: "Result",
      accessorFn: runResult,
      cell: ({ getValue }) => <span className="num">{getValue<string>()}</span>,
    },
    {
      id: "file",
      header: "File",
      accessorFn: (r) => r.input_name || r.output_name,
      cell: ({ getValue }) => (
        <span className={muted}>{getValue<string>()}</span>
      ),
    },
  ]
  if (others)
    cols.push({
      id: "started_by",
      header: "Started by",
      accessorKey: "started_by",
      cell: ({ row }) => (
        <PersonLink
          name={row.original.started_by}
          id={row.original.started_by_id}
          className={muted}
        />
      ),
    })
  cols.push({
    id: "created_at",
    header: "Started",
    accessorKey: "created_at",
    cell: ({ row }) => <TimeCell iso={row.original.created_at} />,
  })
  return cols
}
