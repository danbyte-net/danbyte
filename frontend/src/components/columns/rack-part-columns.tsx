import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { AccessoryType, RackPathwaySubkind } from "@/lib/api"
import { SUBKIND_LABEL } from "@/lib/rack-pathways"
import { dash } from "@/components/cells/dash"
import { packLabel } from "@/components/columns/pluggable-columns"
import { SortHeader } from "@/components/data-table"
import { RackPartThumb } from "@/components/rack-part"

// The one source of truth for "a table of cable manager models".

export function buildRackPartColumns(): ColumnDef<AccessoryType, unknown>[] {
  return [
    {
      id: "picture",
      header: "Front",
      enableSorting: false,
      cell: ({ row }) => <RackPartThumb part={row.original} />,
    },
    {
      id: "name",
      accessorFn: (a) => a.name,
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <Link
          to="/pluggables/$id"
          params={{ id: row.original.id }}
          className="link font-mono font-medium"
        >
          {row.original.name}
        </Link>
      ),
    },
    {
      id: "vendor",
      accessorFn: (a) => a.vendor,
      header: ({ column }) => <SortHeader column={column} label="Vendor" />,
    },
    {
      id: "height",
      accessorFn: (a) => a.u_height ?? 0,
      header: ({ column }) => <SortHeader column={column} label="Height" />,
      cell: ({ row }) => (
        <span className="num">
          {row.original.u_height ? `${row.original.u_height}U` : "Vertical"}
        </span>
      ),
    },
    {
      id: "type",
      accessorFn: (a) =>
        a.pathway?.kind
          ? SUBKIND_LABEL[a.pathway.kind as RackPathwaySubkind]
          : "",
      header: ({ column }) => <SortHeader column={column} label="Type" />,
      cell: ({ getValue }) => getValue<string>() || dash,
    },
    {
      id: "lid",
      accessorFn: (a) => (a.pathway?.has_lid ? "Yes" : "No"),
      header: ({ column }) => <SortHeader column={column} label="Lid" />,
    },
    {
      id: "in_use",
      accessorFn: (a) => a.in_use ?? 0,
      header: ({ column }) => <SortHeader column={column} label="In use" />,
      cell: ({ row: { original: a } }) =>
        a.in_use ? (
          <Link
            to="/cable-managers"
            search={{ accessory_type: a.id }}
            className="link num"
          >
            {a.in_use}
          </Link>
        ) : (
          <span className="num">0</span>
        ),
    },
    {
      id: "pack",
      accessorFn: (a) => packLabel(a.pack_import),
      header: "Pack",
      cell: ({ getValue }) => getValue<string>() || dash,
    },
  ]
}
