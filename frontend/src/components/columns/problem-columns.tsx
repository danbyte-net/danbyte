import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import { kindOf } from "@/lib/problems"
import type { Problem } from "@/lib/problems"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import {
  AffectedCell,
  ProblemObjectLink,
  ProblemPersonName,
  ProblemStatusBadge,
} from "@/components/problems/badges"
import { useMoment } from "@/components/problems/use-problems"

export function Moment({ iso }: { iso: string }) {
  return <span className="num whitespace-nowrap">{useMoment()(iso)}</span>
}

/** Reported problems: the one definition of their columns. The server pages
 * and orders them. */
export function buildProblemColumns(): ColumnDef<Problem, unknown>[] {
  return [
    {
      id: "number",
      accessorKey: "number",
      header: "Number",
      enableSorting: false,
      cell: ({ row: { original: p } }) => (
        <Link
          to="/monitoring/problems/$id"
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
  ]
}
