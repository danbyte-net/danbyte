import type { ColumnDef } from "@tanstack/react-table"

import { formatBytes } from "@/lib/api"
import type { LibraryDevice, LibraryPack, LibraryPackStatus } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { dash } from "@/components/cells/dash"
import { SortHeader } from "@/components/data-table"

// The public device library (Settings → Device library → Browse library): the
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
  device: LibraryDevice,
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

export function buildLibraryDeviceColumns(
  opts: LibraryColumnOpts & { packs: ReadonlyMap<string, LibraryPack> }
): ColumnDef<LibraryDevice, unknown>[] {
  const packName = (id: string) => opts.packs.get(id)?.name ?? id
  const cols: ColumnDef<LibraryDevice, unknown>[] = [
    {
      id: "vendor",
      accessorKey: "vendor",
      header: ({ column }) => <SortHeader column={column} label="Vendor" />,
      cell: ({ row }) => row.original.vendor || dash,
      meta: {
        label: "Vendor",
        facet: {
          kind: "enum",
          label: "Vendor",
          get: (d: LibraryDevice) => d.vendor || null,
        },
      },
    },
    {
      id: "model",
      accessorKey: "model",
      header: ({ column }) => <SortHeader column={column} label="Model" />,
      cell: ({ row }) => (
        <span className="font-medium">{row.original.model || dash}</span>
      ),
      meta: { label: "Model" },
    },
    {
      id: "part_number",
      accessorKey: "part_number",
      header: ({ column }) => (
        <SortHeader column={column} label="Part number" />
      ),
      cell: ({ row }) => (
        <span className="font-mono text-xs">
          {row.original.part_number || dash}
        </span>
      ),
      meta: { label: "Part number" },
    },
    {
      id: "category",
      accessorKey: "category",
      header: ({ column }) => <SortHeader column={column} label="Category" />,
      cell: ({ row }) => row.original.category || dash,
      meta: {
        label: "Category",
        facet: {
          kind: "enum",
          label: "Category",
          get: (d: LibraryDevice) => d.category || null,
        },
      },
    },
    {
      id: "family",
      accessorKey: "family",
      header: ({ column }) => <SortHeader column={column} label="Family" />,
      cell: ({ row }) => row.original.family || dash,
      meta: { label: "Family" },
    },
    {
      id: "pack",
      accessorFn: (d) => d.packs.map(packName).join(", "),
      header: ({ column }) => <SortHeader column={column} label="Pack" />,
      cell: ({ row }) => (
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
      meta: { label: "Pack" },
    },
  ]
  if (opts.canInstall)
    cols.push({
      id: "actions",
      header: "",
      enableSorting: false,
      enableHiding: false,
      cell: ({ row }) => {
        const target = devicePackTarget(row.original, opts.packs)
        return target ? (
          <InstallButton pack={target} label="Get pack" opts={opts} />
        ) : null
      },
    })
  return cols
}
