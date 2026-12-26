import { Fragment } from "react"
import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { DeliveryState, PlannedKind, PlannedRow } from "@/lib/api"
import { OBJECT_DETAIL_ROUTES } from "@/lib/object-routes"
import { Checkbox } from "@/components/ui/checkbox"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { DeliveryStateBadge } from "@/components/delivery-bits"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { PersonLink, UserName } from "@/components/user-avatar"

// The one source of truth for "a table of planned things"
// (docs/features/planning.md#planned): the Planned page, a site's and an
// object's Planning tab and the dashboard widget all build here.

export type PlannedColumnId =
  "date" | "kind" | "title" | "what" | "state" | "site" | "person" | "actions"

const ORDER: PlannedColumnId[] = [
  "date",
  "kind",
  "title",
  "what",
  "state",
  "site",
  "person",
  "actions",
]

export const PLANNED_KIND_LABEL: Record<PlannedKind, string> = {
  change: "Change",
  delivery: "Delivery",
  maintenance: "Maintenance",
  task: "Task",
}

export interface PlannedColumnOpts {
  omit?: PlannedColumnId[]
  /** Tick boxes on rows that can be applied together (open changes). */
  selection?: boolean
  formatDate: (v: string) => string
  /** Apply / Cancel on a change row; omitted = no action column. */
  onApply?: (row: PlannedRow) => void
  onCancel?: (row: PlannedRow) => void
  /** Accept / Reject on a link between sites, for the site it waits for. */
  onAccept?: (row: PlannedRow) => void
  onReject?: (row: PlannedRow) => void
  canApply?: boolean
  busyId?: string | null
}

/** Where a row leads. */
export function PlannedTitle({ row }: { row: PlannedRow }) {
  const cls = "link font-medium"
  if (row.kind === "change" && row.change) {
    const c = row.change
    const route = OBJECT_DETAIL_ROUTES[c.object_type]
    if (c.object_id && route)
      return (
        <Link
          to={route.replace("$id", c.object_id)}
          search={{ tab: "planning" } as never}
          className={cls}
        >
          {row.title}
        </Link>
      )
    return <span className="font-medium">{row.title}</span>
  }
  if (row.kind === "task" && row.task)
    return (
      <Link
        to="/planning/$boardId/tasks/$taskId"
        params={{ boardId: row.task.board, taskId: row.id }}
        className={cls}
      >
        {row.title}
      </Link>
    )
  if (row.kind === "delivery")
    return (
      <Link to="/deliveries/$id" params={{ id: row.id }} className={cls}>
        {row.title}
      </Link>
    )
  return (
    <Link to="/maintenance/$id/edit" params={{ id: row.id }} className={cls}>
      {row.title}
    </Link>
  )
}

/** One short line saying what the row is about. */
export function plannedWhat(row: PlannedRow): string {
  if (row.change) {
    const c = row.change
    const lines = c.display
      .slice(0, 2)
      .map((d) =>
        c.kind === "create"
          ? `${d.label || d.field}: ${d.to || "-"}`
          : `${d.label || d.field}: ${d.from || "-"} → ${d.to || "-"}`
      )
    const more = c.display.length > 2 ? " …" : ""
    return [c.object_name, lines.join("; ") + more].filter(Boolean).join(" · ")
  }
  if (row.delivery) return `${row.delivery.from_name} → ${row.delivery.to_name}`
  if (row.task) return row.task.board_name
  if (row.maintenance) return row.maintenance.provider_name
  return ""
}

function StateCell({ row }: { row: PlannedRow }) {
  const link = row.change?.link
  if (link)
    return (
      <Badge variant="warning" className="whitespace-nowrap">
        Waits for {link.far_site.name}
      </Badge>
    )
  if (row.delivery)
    return <DeliveryStateBadge state={row.delivery.state as DeliveryState} />
  if (!row.state) return dash
  return (
    <ColorBadge name={row.state.name} color={row.state.color || undefined} />
  )
}

/** Tick boxes on open changes only: those are what can be applied together. */
function changeSelection(): ColumnDef<PlannedRow, unknown> {
  return {
    id: "select",
    enableSorting: false,
    enableHiding: false,
    header: ({ table }) => {
      const rows = table
        .getRowModel()
        .rows.filter((r) => r.original.kind === "change")
      const picked = rows.filter((r) => r.getIsSelected()).length
      return (
        <Checkbox
          checked={
            rows.length > 0 && picked === rows.length
              ? true
              : picked > 0
                ? "indeterminate"
                : false
          }
          disabled={rows.length === 0}
          onCheckedChange={(v) => rows.forEach((r) => r.toggleSelected(!!v))}
          aria-label="Select all changes"
        />
      )
    },
    cell: ({ row }) =>
      row.original.kind === "change" ? (
        <Checkbox
          checked={row.getIsSelected()}
          onCheckedChange={(v) => row.toggleSelected(!!v)}
          aria-label="Select row"
        />
      ) : null,
  }
}

/** A link between sites: the site it waits for accepts or rejects it, the
 * proposing site withdraws it. */
function LinkActions({
  row,
  opts,
}: {
  row: PlannedRow
  opts: PlannedColumnOpts
}) {
  const link = row.change?.link
  if (!link) return null
  const busy = opts.busyId === row.id
  if (link.can_accept)
    return (
      <span className="flex justify-end gap-1">
        <Button
          writes="POST /api/planning/planned-changes/{}/accept/"
          size="xs"
          variant="outline"
          disabled={busy}
          onClick={() => opts.onAccept?.(row)}
        >
          Accept
        </Button>
        <Button
          writes="POST /api/planning/planned-changes/{}/reject/"
          size="xs"
          variant="ghost"
          disabled={busy}
          onClick={() => opts.onReject?.(row)}
        >
          Reject
        </Button>
      </span>
    )
  if (link.can_withdraw)
    return (
      <span className="flex justify-end">
        <Button
          writes="POST /api/planning/planned-changes/{}/cancel/"
          size="xs"
          variant="ghost"
          disabled={busy}
          onClick={() => opts.onCancel?.(row)}
        >
          Withdraw
        </Button>
      </span>
    )
  return null
}

export function buildPlannedColumns(
  opts: PlannedColumnOpts
): ColumnDef<PlannedRow, unknown>[] {
  const omit = new Set(opts.omit ?? [])
  if (!opts.onApply) omit.add("actions")
  const { formatDate } = opts
  const byId: Record<PlannedColumnId, () => ColumnDef<PlannedRow, unknown>> = {
    date: () => ({
      id: "date",
      header: "Date",
      enableSorting: false,
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
          <span className="num">
            {row.original.date ? formatDate(row.original.date) : "-"}
          </span>
          {row.original.late && <Badge variant="destructive">Late</Badge>}
        </span>
      ),
    }),
    kind: () => ({
      id: "kind",
      header: "Kind",
      enableSorting: false,
      cell: ({ row }) => (
        <Badge variant="outline">{PLANNED_KIND_LABEL[row.original.kind]}</Badge>
      ),
    }),
    title: () => ({
      id: "title",
      header: "Title",
      enableSorting: false,
      cell: ({ row }) => <PlannedTitle row={row.original} />,
      meta: { export: { value: (r: PlannedRow) => r.title } },
    }),
    what: () => ({
      id: "what",
      header: "What",
      enableSorting: false,
      cell: ({ row }) => {
        const text = plannedWhat(row.original)
        return text ? (
          // w-0 + min-w-full: the column takes what is left over and the
          // text truncates, instead of widening the table past its frame.
          <span className="block w-0 max-w-[28rem] min-w-full truncate text-muted-foreground">
            {text}
          </span>
        ) : (
          dash
        )
      },
    }),
    state: () => ({
      id: "state",
      header: "State",
      enableSorting: false,
      cell: ({ row }) => <StateCell row={row.original} />,
    }),
    site: () => ({
      id: "site",
      header: "Site",
      enableSorting: false,
      cell: ({ row }) =>
        row.original.site ? (
          <Link
            to="/sites/$id"
            params={{ id: row.original.site.id }}
            className="link whitespace-nowrap"
          >
            {row.original.site.name}
          </Link>
        ) : (
          dash
        ),
    }),
    person: () => ({
      id: "person",
      header: "Person",
      enableSorting: false,
      cell: ({ row }) =>
        row.original.person ? (
          <UserName
            name={row.original.person.display_name}
            id={row.original.person.id}
            className="whitespace-nowrap"
          />
        ) : row.original.task?.assignees.length ? (
          <span className="whitespace-nowrap">
            {row.original.task.assignees.map((name, i) => (
              <Fragment key={i}>
                {i > 0 && ", "}
                <PersonLink name={name} username={name} />
              </Fragment>
            ))}
          </span>
        ) : (
          dash
        ),
    }),
    actions: () => ({
      id: "actions",
      header: "",
      enableSorting: false,
      enableHiding: false,
      cell: ({ row }) =>
        row.original.change?.link ? (
          <LinkActions row={row.original} opts={opts} />
        ) : row.original.kind === "change" && opts.canApply ? (
          <span className="flex justify-end gap-1">
            <Button
              writes="POST /api/planning/planned-changes/{}/apply/"
              size="xs"
              variant="outline"
              disabled={opts.busyId === row.original.id}
              onClick={() => opts.onApply?.(row.original)}
            >
              Apply
            </Button>
            <Button
              writes="POST /api/planning/planned-changes/{}/cancel/"
              size="xs"
              variant="ghost"
              disabled={opts.busyId === row.original.id}
              onClick={() => opts.onCancel?.(row.original)}
            >
              Cancel
            </Button>
          </span>
        ) : null,
    }),
  }
  const cols = ORDER.filter((id) => !omit.has(id)).map((id) => byId[id]())
  if (opts.selection) return [changeSelection(), ...cols]
  return cols
}
