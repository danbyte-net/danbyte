import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"
import { toast } from "sonner"

import { kindOf } from "@/lib/problems"
import type { Problem } from "@/lib/problems"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { actionsColumn } from "@/components/columns/actions-column"
import {
  AffectedCell,
  ProblemObjectLink,
  ProblemPersonName,
  ProblemStatusBadge,
} from "@/components/problems/badges"
import { useMoment, useProblemAction } from "@/components/problems/use-problems"
import { Button } from "@/components/ui/button"

export function Moment({ iso }: { iso: string }) {
  return <span className="num whitespace-nowrap">{useMoment()(iso)}</span>
}

/** Takes a new problem from its row. Not there for who may not, and once
 * somebody has it. */
function TakeButton({ problem: p }: { problem: Problem }) {
  const act = useProblemAction(p.id)
  if (p.status !== "new" || !p.can?.take) return null
  return (
    <Button
      size="xs"
      variant="outline"
      disabled={act.isPending}
      onClick={() =>
        act.mutate(
          { action: "take" },
          { onSuccess: () => toast.success(`You have ${p.number}`) }
        )
      }
    >
      {act.isPending ? "Taking…" : "Take"}
    </Button>
  )
}

/** Reported problems: the one definition of their columns. The server pages
 * and orders them. `take` adds the button. */
export function buildProblemColumns({
  take = false,
}: { take?: boolean } = {}): ColumnDef<Problem, unknown>[] {
  return [
    {
      id: "number",
      accessorKey: "number",
      header: "Number",
      enableSorting: false,
      cell: ({ row: { original: p } }) => (
        <Link
          to="/problems/$id"
          params={{ id: p.id }}
          className="link num font-medium"
        >
          {p.number}
        </Link>
      ),
    },
    {
      id: "status",
      accessorKey: "status",
      header: "Status",
      enableSorting: false,
      cell: ({ row: { original: p } }) => (
        <ProblemStatusBadge status={p.status} />
      ),
    },
    {
      id: "object",
      accessorFn: (p) => p.object.name,
      header: "Object",
      enableSorting: false,
      cell: ({ row: { original: p } }) => (
        <ProblemObjectLink object={p.object} />
      ),
    },
    {
      id: "text",
      accessorFn: (p) => p.text ?? "",
      header: "What is wrong",
      enableSorting: false,
      cell: ({ row: { original: p } }) =>
        p.text ? (
          <span className="line-clamp-2 max-w-xl whitespace-normal">
            {p.text}
          </span>
        ) : (
          dash
        ),
    },
    {
      id: "affected",
      accessorKey: "affected",
      header: "Affected",
      enableSorting: false,
      cell: ({ row: { original: p } }) => (
        <AffectedCell affected={p.affected} />
      ),
    },
    {
      id: "reports",
      accessorKey: "reports",
      header: "Reports",
      enableSorting: false,
      cell: ({ row: { original: p } }) => (
        <span className="num">{p.reports}</span>
      ),
    },
    {
      id: "team",
      accessorFn: (p) => p.team?.name ?? "",
      header: "Team",
      enableSorting: false,
      cell: ({ row: { original: p } }) =>
        p.team ? <ColorBadge name={p.team.name} color={p.team.color} /> : dash,
    },
    {
      id: "taken_by",
      accessorFn: (p) => p.taken_by?.name ?? "",
      header: "Taken by",
      enableSorting: false,
      cell: ({ row: { original: p } }) =>
        p.taken_by ? <ProblemPersonName person={p.taken_by} /> : dash,
    },
    {
      id: "created_at",
      accessorKey: "created_at",
      header: "Reported",
      enableSorting: false,
      cell: ({ row: { original: p } }) => <Moment iso={p.created_at} />,
    },
    {
      id: "site",
      accessorFn: (p) => p.object.site?.name ?? "",
      header: "Site",
      enableSorting: false,
      cell: ({ row: { original: p } }) =>
        p.object.site ? (
          <Link
            to="/sites/$id"
            params={{ id: p.object.site.id }}
            className="link"
          >
            {p.object.site.name}
          </Link>
        ) : (
          dash
        ),
    },
    {
      id: "kind",
      accessorFn: (p) => kindOf(p.object.object_type).one,
      header: "Kind",
      enableSorting: false,
    },
    ...(take
      ? [
          actionsColumn<Problem>({
            extra: (p) => <TakeButton problem={p} />,
          }),
        ]
      : []),
  ]
}
