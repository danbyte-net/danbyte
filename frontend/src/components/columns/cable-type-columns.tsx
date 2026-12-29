import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { CableType } from "@/lib/api"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { PlannedChangeMarker } from "@/components/planning/planned-change-badge"
import { LocalityBadge } from "@/components/locality-badge"
import { dash } from "@/components/cells/dash"
import { numidColumn } from "@/components/cells/numid"
import { manufacturerColumn } from "@/components/cells/manufacturer-cell"
import { timeAgoColumn } from "@/components/cells/time-ago"
import { actionsColumn } from "@/components/columns/actions-column"
import type { ActionsColumnOpts } from "@/components/columns/actions-column"

// The one source of truth for "a table of cable types".

function mmColumn<T extends CableType>(
  id: string,
  label: string,
  field: string,
  get: (r: T) => number | null
): ColumnDef<T, unknown> {
  return {
    id,
    accessorFn: (r) => get(r) ?? undefined,
    header: ({ column }) => <SortHeader column={column} label={label} />,
    cell: ({ row }) => {
      const v = get(row.original)
      return v == null ? dash : <span className="num text-xs">{v} mm</span>
    },
    meta: { field },
  }
}

export type CableTypeColumnId =
  | "numid"
  | "name"
  | "manufacturer"
  | "medium"
  | "diameter"
  | "bend"
  | "cables"
  | "site"
  | "description"
  | "updated"

const CANONICAL_ORDER: CableTypeColumnId[] = [
  "numid",
  "name",
  "manufacturer",
  "medium",
  "diameter",
  "bend",
  "cables",
  "site",
  "description",
  "updated",
]

export interface CableTypeColumnOpts<T extends CableType = CableType> {
  /** Drop columns. */
  omit?: CableTypeColumnId[]
  /** Keep only these columns (canonical order still applies). */
  include?: CableTypeColumnId[]
  /** Leading checkbox column for bulk selection. */
  selection?: boolean
  /** The "Local to" column - only under site separation. */
  locality?: boolean
  /** Leading "#" numid column - gate on `useMe().humanIds`. */
  humanIds?: boolean
  /** Trailing RowActions column. */
  actions?: ActionsColumnOpts<T>
}

export function buildCableTypeColumns<T extends CableType = CableType>(
  opts: CableTypeColumnOpts<T> = {}
): ColumnDef<T, unknown>[] {
  const omit = new Set(opts.omit ?? [])
  if (!opts.humanIds) omit.add("numid")
  if (!opts.locality) omit.add("site")
  const keep = (id: CableTypeColumnId) =>
    !omit.has(id) && (!opts.include || opts.include.includes(id))

  const byId: Record<CableTypeColumnId, () => ColumnDef<T, unknown>> = {
    numid: () => numidColumn<T>({ get: (r) => r.numid }),
    name: () => ({
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-1.5">
          <Link
            to="/cable-types/$id"
            params={{ id: row.original.id }}
            className="link font-medium"
          >
            {row.original.name}
          </Link>
          <PlannedChangeMarker
            objectType="api.cabletype"
            objectId={row.original.id}
          />
        </span>
      ),
    }),
    manufacturer: () => manufacturerColumn<T>({ get: (r) => r.manufacturer }),
    medium: () => ({
      id: "medium",
      accessorKey: "medium_display",
      header: ({ column }) => <SortHeader column={column} label="Medium" />,
      cell: ({ row }) => (
        <span className="text-xs">{row.original.medium_display}</span>
      ),
      meta: { field: "medium" },
    }),
    diameter: () =>
      mmColumn<T>(
        "diameter",
        "Diameter",
        "outer_diameter_mm",
        (r) => r.outer_diameter_mm
      ),
    bend: () =>
      mmColumn<T>("bend", "Bend radius", "min_bend_mm", (r) => r.min_bend_mm),
    cables: () => ({
      id: "cables",
      accessorKey: "cable_count",
      header: ({ column }) => <SortHeader column={column} label="Cables" />,
      cell: ({ row }) => (
        <span className="num text-xs">{row.original.cable_count}</span>
      ),
    }),
    site: () => ({
      id: "site",
      accessorFn: (r) => r.owning_site?.name ?? "",
      header: "Local to",
      cell: ({ row }) => (
        <LocalityBadge owningSite={row.original.owning_site} />
      ),
      meta: { field: "owning_site" },
    }),
    description: () => ({
      id: "description",
      accessorKey: "description",
      header: "Description",
      cell: ({ row }) => (
        <span className="line-clamp-1 block text-muted-foreground">
          {row.original.description || "-"}
        </span>
      ),
    }),
    updated: () =>
      timeAgoColumn<T>({
        id: "updated",
        header: "Updated",
        get: (r) => r.updated_at,
        align: "right",
      }),
  }

  const cols: ColumnDef<T, unknown>[] = []
  if (opts.selection) cols.push(selectionColumn<T>())
  for (const id of CANONICAL_ORDER) if (keep(id)) cols.push(byId[id]())
  if (opts.actions) cols.push(actionsColumn<T>(opts.actions))
  return cols
}
