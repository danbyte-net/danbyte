import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"

import type { SharedCredential, SharedCredentialKind } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { SortHeader } from "@/components/data-table"
import { RowActions } from "@/components/row-actions"

// Shared credentials (#451): the one column factory for their table.

export const SHARED_CREDENTIAL_KINDS: {
  value: SharedCredentialKind
  label: string
}[] = [
  { value: "ssh_key", label: "SSH key" },
  { value: "ssh_password", label: "SSH password" },
  { value: "https_login", label: "HTTPS login" },
  { value: "windows_login", label: "Windows login" },
  { value: "proxmox", label: "Proxmox API token" },
  { value: "vmware", label: "VMware login" },
  { value: "winrm_cert", label: "WinRM certificate" },
]

export const kindLabel = (k: string) =>
  SHARED_CREDENTIAL_KINDS.find((x) => x.value === k)?.label ?? k

export function scopeSummary(
  c: SharedCredential,
  onAdd?: () => void
): React.ReactNode {
  const parts: React.ReactNode[] = c.all_hosts
    ? []
    : [
        ...c.scope.roles.map((r) => (
          <ColorBadge key={r.id} name={r.name} color={r.color || undefined} />
        )),
        ...c.scope.tags.map((t) => (
          <ColorBadge key={t.id} name={t.name} color={t.color || undefined} />
        )),
        ...[
          ...c.scope.sites,
          ...c.scope.platforms,
          ...c.scope.device_types,
        ].map((x) => (
          <Badge key={x.id} variant="secondary">
            {x.name}
          </Badge>
        )),
      ]
  if (c.named_hosts)
    parts.push(
      <Badge key="named" variant="outline">
        {c.named_hosts} set by hand
      </Badge>
    )
  if (!parts.length && !c.all_hosts)
    return (
      <span className="flex items-center gap-2 text-sm text-muted-foreground">
        No hosts
        {onAdd && (
          <Button
            writes="PATCH /api/monitoring/shared-credentials/{}/"
            size="sm"
            variant="outline"
            className="h-7"
            onClick={onAdd}
          >
            Add hosts
          </Button>
        )}
      </span>
    )
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      {c.hosts && (
        <Link
          to="/device-access/$id"
          params={{ id: c.id }}
          search={{ tab: "hosts" } as never}
          className="link text-sm font-medium"
        >
          {c.hosts.count.toLocaleString()} host{c.hosts.count === 1 ? "" : "s"}
        </Link>
      )}
      {c.all_hosts && (
        <span className="text-sm text-muted-foreground">All hosts</span>
      )}
      {parts.length > 0 && (
        <span className="flex flex-wrap gap-1">{parts}</span>
      )}
    </span>
  )
}

export function buildSharedCredentialColumns({
  onEdit,
  onDelete,
  reveal,
}: {
  onEdit?: (c: SharedCredential) => void
  onDelete?: (c: SharedCredential) => void
  /** The button that shows its secret, for who may. */
  reveal?: (c: SharedCredential) => React.ReactNode
}): ColumnDef<SharedCredential, unknown>[] {
  return [
    {
      id: "name",
      accessorKey: "name",
      header: ({ column }) => <SortHeader column={column} label="Name" />,
      cell: ({ row }) => (
        <Link
          to="/device-access/$id"
          params={{ id: row.original.id }}
          className="link font-medium"
        >
          {row.original.name}
        </Link>
      ),
      meta: { label: "Name" },
    },
    {
      id: "kind",
      accessorKey: "kind",
      header: "Kind",
      enableSorting: false,
      cell: ({ row }) => (
        <span className="text-sm whitespace-nowrap">
          {kindLabel(row.original.kind)}
        </span>
      ),
      meta: { label: "Kind" },
    },
    {
      id: "username",
      accessorKey: "username",
      header: "Username",
      enableSorting: false,
      cell: ({ row }) =>
        row.original.username ? (
          <span className="font-mono text-xs">{row.original.username}</span>
        ) : (
          dash
        ),
      meta: { label: "User" },
    },
    {
      id: "scope",
      accessorFn: (c) => c.hosts?.count ?? 0,
      header: ({ column }) => <SortHeader column={column} label="Hosts" />,
      cell: ({ row }) =>
        scopeSummary(
          row.original,
          onEdit ? () => onEdit(row.original) : undefined
        ),
      meta: { label: "Scope" },
    },
    {
      id: "weight",
      accessorKey: "weight",
      header: ({ column }) => <SortHeader column={column} label="Weight" />,
      cell: ({ row }) => <span className="num">{row.original.weight}</span>,
      meta: { label: "Weight" },
    },
    {
      id: "enabled",
      accessorKey: "enabled",
      header: "State",
      enableSorting: false,
      cell: ({ row }) => (
        <Badge variant={row.original.enabled ? "success" : "secondary"}>
          {row.original.enabled ? "Enabled" : "Disabled"}
        </Badge>
      ),
      meta: { label: "State" },
    },
    {
      id: "actions",
      enableHiding: false,
      cell: ({ row }) => (
        <div className="flex items-center justify-end">
          {row.original.secret_set && reveal?.(row.original)}
          <RowActions
            onEdit={onEdit ? () => onEdit(row.original) : undefined}
            onDelete={onDelete ? () => onDelete(row.original) : undefined}
          />
        </div>
      ),
    },
  ]
}
