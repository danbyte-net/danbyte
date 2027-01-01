import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"

import { formatBytes } from "@/lib/api"
import type { LibraryPack, LibraryPackStatus, LibraryType } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { InfoTip } from "@/components/ui/info-tip"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { dash } from "@/components/cells/dash"
import { SortHeader } from "@/components/data-table"

// The public device library (DCIM → Device library → Browse library): the
// one column factory for its packs and the one for its types.

export function LibraryStatusBadge({ status }: { status: LibraryPackStatus }) {
  if (status === "installed") return <Badge variant="success">Installed</Badge>
  if (status === "update_available")
    return <Badge variant="warning">Update available</Badge>
  return dash
}

/** The verb on a pack's button, or null when it is installed and current. */
export function libraryActionLabel(status: LibraryPackStatus): string | null {
  if (status === "installed") return null
  return status === "update_available" ? "Update" : "Install"
}

/** The pack a type's "Get pack" installs: the first of its packs with an
 * update, else the first not installed; null when all are current. */
export function devicePackTarget(
  device: Pick<LibraryType, "packs">,
  packs: ReadonlyMap<string, LibraryPack>
): LibraryPack | null {
  const mine = device.packs
    .map((id) => packs.get(id))
    .filter((p): p is LibraryPack => !!p)
  return (
    mine.find((p) => p.status === "update_available") ??
    mine.find((p) => p.status === "not_installed") ??
    null
  )
}

export interface LibraryColumnOpts {
  /** Shows the Install/Update buttons. */
  canInstall: boolean
  onInstall: (pack: LibraryPack) => void
  /** The pack whose install is starting: its button reads "Starting…". */
  pendingId?: string | null
}

function InstallButton({
  pack,
  label,
  opts,
}: {
  pack: LibraryPack
  label: string
  opts: LibraryColumnOpts
}) {
  const pending = opts.pendingId === pack.id
  if (pack.refused)
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <span className="inline-flex" tabIndex={0}>
            <Button size="sm" variant="outline" className="h-7" disabled>
              {label}
            </Button>
          </span>
        </TooltipTrigger>
        <TooltipContent>{pack.refused}</TooltipContent>
      </Tooltip>
    )
  return (
    <Button
      size="sm"
      variant="outline"
      className="h-7"
      disabled={!!opts.pendingId}
      onClick={() => opts.onInstall(pack)}
    >
      {pending ? "Starting…" : label}
    </Button>
  )
}

export function buildLibraryPackColumns(
  opts: LibraryColumnOpts
): ColumnDef<LibraryPack, unknown>[] {
  const cols: ColumnDef<LibraryPack, unknown>[] = [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-2 font-medium whitespace-nowrap">
          {row.original.name}
          {row.original.kind === "bundle" && (
            <Badge variant="secondary">Bundle</Badge>
          )}
        </span>
      ),
      meta: { label: "Name" },
    },
    {
      id: "description",
      accessorKey: "description",
      header: "Description",
      enableSorting: false,
      cell: ({ row }) => (
        <span className="line-clamp-2 text-muted-foreground">
          {row.original.description || dash}
        </span>
      ),
      meta: { label: "Description" },
    },
    {
      id: "version",
      accessorKey: "version",
      header: "Version",
      enableSorting: false,
      cell: ({ row }) => (
        <span className="font-mono text-xs whitespace-nowrap">
          {row.original.version || dash}
        </span>
      ),
      meta: { label: "Version" },
    },
    {
      id: "types",
      accessorKey: "types",
      header: ({ column }) => <SortHeader column={column} label="Types" />,
      cell: ({ row }) => (
        <span className="tabular-nums">{row.original.types}</span>
      ),
      meta: { label: "Types" },
    },
    {
      id: "size",
      accessorFn: (p) => p.size ?? 0,
      header: ({ column }) => <SortHeader column={column} label="Size" />,
      cell: ({ row }) => (
        <span className="whitespace-nowrap tabular-nums">
          {row.original.size != null ? formatBytes(row.original.size) : dash}
        </span>
      ),
      meta: { label: "Size" },
    },
    {
      id: "status",
      accessorKey: "status",
      header: "Status",
      enableSorting: false,
      cell: ({ row }) => (
        <span className="inline-flex items-center gap-2 whitespace-nowrap">
          <LibraryStatusBadge status={row.original.status} />
          {row.original.status === "update_available" &&
            row.original.installed_version && (
              <span className="font-mono text-xs text-muted-foreground">
                {row.original.installed_version}
              </span>
            )}
        </span>
      ),
      meta: {
        label: "Status",
        facet: {
          kind: "enum",
          label: "Status",
          get: (p: LibraryPack) => p.status,
          formatValue: (v: string) => ({
            label:
              v === "installed"
                ? "Installed"
                : v === "update_available"
                  ? "Update available"
                  : "Not installed",
          }),
        },
      },
    },
  ]
  if (opts.canInstall)
    cols.push({
      id: "actions",
      header: "",
      enableSorting: false,
      enableHiding: false,
      cell: ({ row }) => {
        const label = libraryActionLabel(row.original.status)
        return label ? (
          <InstallButton pack={row.original} label={label} opts={opts} />
        ) : null
      },
    })
  return cols
}

const KIND_LABEL: Record<LibraryType["kind"], string> = {
  device: "Device",
  module: "Module",
  pluggable: "Pluggable",
  "rack-kit": "Rack kit",
  "rack-type": "Rack",
}

export interface LibraryTypeColumnOpts extends LibraryColumnOpts {
  packs: ReadonlyMap<string, LibraryPack>
  /** The kinds of community type the user may add here. */
  canAdd: ReadonlySet<string>
  onAdd: (type: LibraryType) => void
}

/** Whether a row can be ticked: a community type that isn't here yet. */
export const canTick = (t: LibraryType, canAdd: ReadonlySet<string>) =>
  t.community && !t.added && canAdd.has(t.kind)

const number = (n: number | null) =>
  n ? <span className="num">{n}</span> : dash

/** The library's one list of types: the packs' (3D) and the community ones.
 * Searched, sorted and paged on the server (api/community_library.py). */
export function buildLibraryTypeColumns(
  opts: LibraryTypeColumnOpts
): ColumnDef<LibraryType, unknown>[] {
  const packName = (id: string) => opts.packs.get(id)?.name ?? id
  const cols: ColumnDef<LibraryType, unknown>[] = []
  if (opts.canAdd.size > 0)
    cols.push({
      id: "select",
      enableSorting: false,
      enableHiding: false,
      header: ({ table }) => {
        const rows = table
          .getRowModel()
          .rows.filter((r) => canTick(r.original, opts.canAdd))
        const on = rows.filter((r) => r.getIsSelected()).length
        return (
          <Checkbox
            disabled={rows.length === 0}
            checked={
              on > 0 && on === rows.length ? true : on > 0 && "indeterminate"
            }
            onCheckedChange={(v) => rows.forEach((r) => r.toggleSelected(!!v))}
            aria-label="Select all that can be added"
          />
        )
      },
      cell: ({ row }) =>
        canTick(row.original, opts.canAdd) ? (
          <Checkbox
            checked={row.getIsSelected()}
            onCheckedChange={(v) => row.toggleSelected(!!v)}
            aria-label={`Select ${row.original.model}`}
          />
        ) : null,
    })
  cols.push(
    {
      // The rail's first filter; the badge beside the model says the same.
      id: "has_3d",
      accessorKey: "has_3d",
      header: "3D model",
      cell: ({ row }) => (row.original.has_3d ? "Yes" : "No"),
      meta: {
        label: "3D model",
        defaultHidden: true,
        facet: {
          kind: "enum",
          label: "3D model",
          get: () => null,
          hideWhenSingle: true,
        },
      },
    },
    {
      id: "model",
      accessorKey: "model",
      header: ({ column }) => <SortHeader column={column} label="Model" />,
      cell: ({ row }) => {
        const t = row.original
        return (
          <span className="inline-flex max-w-full items-center gap-2 font-medium">
            {t.added ? (
              <Link
                to={
                  t.kind === "module"
                    ? "/module-types/$id"
                    : "/device-types/$id"
                }
                params={{ id: t.added.id }}
                className="link truncate"
              >
                {t.model}
              </Link>
            ) : (
              <span className="truncate">{t.model || dash}</span>
            )}
            {t.has_3d && <Badge variant="secondary">3D</Badge>}
          </span>
        )
      },
      meta: { label: "Model" },
    },
    {
      id: "part_number",
      accessorKey: "part_number",
      header: ({ column }) => (
        <SortHeader column={column} label="Part number" />
      ),
      cell: ({ row }) => (
        <span className="font-mono text-xs whitespace-nowrap">
          {row.original.part_number || dash}
        </span>
      ),
      meta: { label: "Part number" },
    },
    {
      id: "vendor",
      accessorKey: "vendor",
      header: ({ column }) => <SortHeader column={column} label="Vendor" />,
      cell: ({ row }) => row.original.vendor || dash,
      meta: {
        label: "Vendor",
        facetClickable: false,
        facet: { kind: "enum", label: "Vendor", get: (t) => t.vendor || null },
      },
    },
    {
      id: "source",
      accessorFn: (t) =>
        t.community ? "Community" : t.packs.map(packName).join(", "),
      header: () => (
        <span className="inline-flex items-center gap-1">
          Source
          <InfoTip>
            Made by users who own the hardware. They have no 3D model, and
            details can be missing.
          </InfoTip>
        </span>
      ),
      enableSorting: false,
      cell: ({ row }) =>
        row.original.community ? (
          <span className="text-muted-foreground">Community</span>
        ) : (
          <span className="inline-flex flex-wrap items-center gap-1.5">
            {row.original.packs.map((id) => {
              const p = opts.packs.get(id)
              return (
                <span key={id} className="inline-flex items-center gap-1.5">
                  <span className="whitespace-nowrap">{packName(id)}</span>
                  {p && p.status !== "not_installed" && (
                    <LibraryStatusBadge status={p.status} />
                  )}
                </span>
              )
            })}
          </span>
        ),
      meta: { label: "Source" },
    },
    {
      id: "kind",
      accessorKey: "kind",
      header: "Type",
      enableSorting: false,
      cell: ({ row }) => KIND_LABEL[row.original.kind],
      meta: {
        label: "Type",
        defaultHidden: true,
        facet: { kind: "enum", label: "Type", get: (t) => t.kind },
      },
    },
    {
      id: "category",
      accessorKey: "category",
      header: ({ column }) => <SortHeader column={column} label="Category" />,
      cell: ({ row }) => row.original.category || dash,
      meta: {
        label: "Category",
        facetClickable: false,
        facet: {
          kind: "enum",
          label: "Category",
          get: (t) => t.category || null,
        },
      },
    },
    {
      id: "family",
      accessorKey: "family",
      header: ({ column }) => <SortHeader column={column} label="Family" />,
      cell: ({ row }) => row.original.family || dash,
      meta: { label: "Family", defaultHidden: true },
    },
    {
      id: "u_height",
      accessorKey: "u_height",
      header: ({ column }) => <SortHeader column={column} label="Height" />,
      cell: ({ row }) =>
        row.original.u_height ? (
          <span className="num">{row.original.u_height}U</span>
        ) : (
          dash
        ),
      meta: { label: "Height" },
    },
    {
      id: "ports",
      accessorKey: "ports",
      header: ({ column }) => <SortHeader column={column} label="Ports" />,
      cell: ({ row }) => number(row.original.ports),
      meta: { label: "Ports" },
    },
    {
      id: "bays",
      accessorKey: "bays",
      header: ({ column }) => <SortHeader column={column} label="Bays" />,
      cell: ({ row }) => number(row.original.bays),
      meta: { label: "Bays" },
    }
  )
  if (opts.canInstall || opts.canAdd.size > 0)
    cols.push({
      id: "actions",
      header: "",
      enableSorting: false,
      enableHiding: false,
      cell: ({ row }) => {
        const t = row.original
        if (t.added) return <Badge variant="success">Added</Badge>
        if (t.community)
          return opts.canAdd.has(t.kind) ? (
            <Button
              size="sm"
              variant="outline"
              className="h-7"
              onClick={() => opts.onAdd(t)}
            >
              Add
            </Button>
          ) : null
        const target = opts.canInstall ? devicePackTarget(t, opts.packs) : null
        return target ? (
          <InstallButton pack={target} label="Get pack" opts={opts} />
        ) : null
      },
    })
  return cols
}
