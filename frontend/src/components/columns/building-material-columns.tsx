import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { BuildingMaterial } from "@/lib/api"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { dash } from "@/components/cells/dash"
import { numidColumn } from "@/components/cells/numid"
import { ColorBadge } from "@/components/cells/color-badge"
import { timeAgoColumn } from "@/components/cells/time-ago"
import { actionsColumn } from "@/components/columns/actions-column"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"
import { MaterialSwatch } from "@/components/material-swatch"
import { materialColor, textureLabel } from "@/lib/building-materials"

// The one source of truth for "a table of building materials". The name renders as
// the material's colour badge, from its own data.

export interface BuildingMaterialColumnOpts<
  T extends BuildingMaterial = BuildingMaterial,
> {
  selection?: boolean
  humanIds?: boolean
  actions?: ActionsColumnOpts<T>
}

export function buildBuildingMaterialColumns<
  T extends BuildingMaterial = BuildingMaterial,
>(opts: BuildingMaterialColumnOpts<T> = {}): ColumnDef<T, unknown>[] {
  const cols: ColumnDef<T, unknown>[] = []
  if (opts.selection) cols.push(selectionColumn<T>())
  if (opts.humanIds) cols.push(numidColumn<T>({ get: (r) => r.numid }))
  cols.push(
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <Link
          to="/building-materials/$id"
          params={{ id: row.original.id }}
          className="hover:opacity-90"
        >
          <ColorBadge
            name={row.original.name}
            color={materialColor("", row.original) ?? undefined}
          />
        </Link>
      ),
    },
    {
      id: "texture",
      accessorKey: "texture",
      header: "Texture",
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-1.5 text-xs">
          <MaterialSwatch material={row.original} />
          {textureLabel(row.original.texture)}
        </span>
      ),
      meta: {
        facet: {
          kind: "enum",
          label: "Texture",
          get: (r: T) => r.texture,
          formatValue: (v) => ({ label: textureLabel(String(v)) }),
        },
      },
    },
    {
      id: "thickness_mm",
      accessorKey: "thickness_mm",
      header: ({ column }) => <SortHeader column={column} label="Thickness" />,
      cell: ({ row }) =>
        row.original.thickness_mm != null ? (
          <span className="num text-xs">{row.original.thickness_mm} mm</span>
        ) : (
          dash
        ),
    },
    {
      id: "walls",
      accessorKey: "wall_count",
      header: ({ column }) => <SortHeader column={column} label="Walls" />,
      cell: ({ row }) =>
        row.original.wall_count ? (
          <span className="num text-xs">{row.original.wall_count}</span>
        ) : (
          dash
        ),
      meta: {
        facet: {
          kind: "enum",
          label: "Walls",
          get: (r: T) => (r.wall_count > 0 ? "in" : "out"),
          formatValue: (v) => ({ label: v === "in" ? "In use" : "Unused" }),
        },
      },
    },
    {
      id: "description",
      accessorKey: "description",
      header: "Description",
      cell: ({ row }) => (
        <span className="line-clamp-1 block text-muted-foreground">
          {row.original.description || "-"}
        </span>
      ),
    },
    timeAgoColumn<T>({
      id: "updated",
      header: "Updated",
      get: (r) => r.updated_at,
      align: "right",
    })
  )
  if (opts.actions) cols.push(actionsColumn<T>(opts.actions))
  return cols
}
