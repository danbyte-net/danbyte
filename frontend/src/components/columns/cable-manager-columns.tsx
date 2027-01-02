import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { CableManagerRow } from "@/lib/api"
import { KIND_LABEL } from "@/lib/rack-pathways"
import { dash } from "@/components/cells/dash"
import { SortHeader } from "@/components/data-table"
import { FillBadge } from "@/components/fill-badge"
import { Badge } from "@/components/ui/badge"

// The one source of truth for "a table of cable managers over several racks".

const NONE = "__none__"
const FACE: Record<string, string> = {
  front: "Front",
  rear: "Rear",
  full: "Full depth",
}

/** Where in its rack it is: "U39 · Rear", "Left · Front". */
export function managerPlace(m: CableManagerRow): string {
  const units =
    m.u_from == null
      ? ""
      : m.u_to != null && m.u_to !== m.u_from
        ? `U${m.u_from}-U${m.u_to}`
        : `U${m.u_from}`
  const side = m.side ? m.side[0].toUpperCase() + m.side.slice(1) : ""
  return [m.kind === "vertical" ? side : units, FACE[m.face]]
    .filter(Boolean)
    .join(" · ")
}

export function buildCableManagerColumns(): ColumnDef<
  CableManagerRow,
  unknown
>[] {
  return [
    {
      id: "name",
      accessorFn: (m) => m.name,
      header: "Name",
      cell: ({ row: { original: m } }) =>
        m.rack ? (
          <Link
            to="/racks/$id/pathways/$key"
            params={{ id: m.rack.id, key: m.key }}
            className="link font-medium"
          >
            {m.name}
          </Link>
        ) : (
          <span className="font-medium">{m.name}</span>
        ),
    },
    {
      id: "rack",
      accessorFn: (m) => (m.rack ?? m.rack_type)?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Rack" />,
      cell: ({ row: { original: m } }) =>
        m.rack ? (
          <Link to="/racks/$id" params={{ id: m.rack.id }} className="link">
            {m.rack.name}
          </Link>
        ) : m.rack_type ? (
          <span className="flex items-center gap-2 whitespace-nowrap">
            <Link
              to="/rack-types/$id"
              params={{ id: m.rack_type.id }}
              search={{ tab: "pathways" }}
              className="link"
            >
              {m.rack_type.name}
            </Link>
            <Badge variant="secondary">Rack type</Badge>
          </span>
        ) : (
          dash
        ),
    },
    {
      id: "site",
      accessorFn: (m) => m.site?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Site" />,
      cell: ({ row: { original: m } }) =>
        m.site ? (
          <Link to="/sites/$id" params={{ id: m.site.id }} className="link">
            {m.site.name}
          </Link>
        ) : (
          dash
        ),
      meta: {
        facet: {
          kind: "enum",
          label: "Site",
          get: (m: CableManagerRow) => m.site?.id ?? NONE,
          formatValue: (v, m) => ({
            label: v === NONE ? "No site" : (m.site?.name ?? v),
          }),
        },
      },
    },
    {
      id: "kind",
      accessorFn: (m) => KIND_LABEL[m.kind],
      header: ({ column }) => <SortHeader column={column} label="Kind" />,
      meta: {
        facet: {
          kind: "enum",
          label: "Kind",
          get: (m: CableManagerRow) => m.kind,
          formatValue: (v) => ({
            label: KIND_LABEL[v as CableManagerRow["kind"]],
          }),
        },
      },
    },
    {
      id: "units",
      accessorFn: managerPlace,
      header: ({ column }) => <SortHeader column={column} label="Where" />,
      cell: ({ getValue }) => (
        <span className="num whitespace-nowrap">
          {getValue<string>() || dash}
        </span>
      ),
    },
    {
      id: "accessory_type",
      accessorFn: (m) => m.accessory_type?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Model" />,
      cell: ({ row: { original: m } }) =>
        m.accessory_type ? (
          <Link
            to="/pluggables/$id"
            params={{ id: m.accessory_type.id }}
            className="link"
          >
            {m.accessory_type.name}
          </Link>
        ) : (
          dash
        ),
      meta: {
        facet: {
          kind: "enum",
          label: "Model",
          get: (m: CableManagerRow) => m.accessory_type?.id ?? NONE,
          formatValue: (v, m) => ({
            label: v === NONE ? "No model" : (m.accessory_type?.name ?? v),
          }),
        },
      },
    },
    {
      id: "cables",
      accessorFn: (m) => m.cables ?? 0,
      header: "Cables",
      cell: ({ row: { original: m } }) =>
        m.cables ? (
          <Link to="/cables" search={{ pathway: m.id }} className="link num">
            {m.cables}
          </Link>
        ) : m.cables === 0 ? (
          <span className="num">0</span>
        ) : (
          dash
        ),
    },
    {
      id: "full",
      accessorFn: (m) => m.full_pct ?? -1,
      header: "Fill",
      cell: ({ row: { original: m } }) =>
        m.full_pct == null ? dash : <FillBadge share={m.full_pct / 100} />,
    },
  ]
}
