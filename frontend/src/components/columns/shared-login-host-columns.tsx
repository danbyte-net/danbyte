import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { SharedLoginHost } from "@/lib/api"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { TimeCell } from "@/components/cells/time-ago"
import { whyHere } from "@/components/logins/why-here"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"

const KIND = { device: "Device", virtualmachine: "Virtual machine" } as const

/** The hosts a shared login is used on: the Hosts tab of its page. */
export function sharedLoginHostColumns({
  ssh,
  onStop,
}: {
  /** The login is for SSH, so a host key matters. */
  ssh: boolean
  onStop?: (h: SharedLoginHost) => void
}): ColumnDef<SharedLoginHost, unknown>[] {
  const place = (
    id: "site" | "platform",
    label: string,
    to: "/sites/$id" | "/platforms/$id"
  ): ColumnDef<SharedLoginHost, unknown> => ({
    id,
    accessorFn: (h) => h[id]?.name ?? "",
    header: label,
    enableSorting: false,
    cell: ({ row }) => {
      const o = row.original[id]
      return o ? (
        <Link to={to} params={{ id: o.id }} className="link">
          {o.name}
        </Link>
      ) : (
        dash
      )
    },
  })
  return [
    {
      id: "name",
      accessorKey: "name",
      header: "Name",
      enableSorting: false,
      cell: ({ row: { original: h } }) => (
        <Link
          to={h.kind === "device" ? "/devices/$id" : "/virtual-machines/$id"}
          params={{ id: h.id }}
          search={{ tab: "access" } as never}
          className="link font-medium"
        >
          {h.name}
        </Link>
      ),
    },
    {
      id: "kind",
      accessorFn: (h) => KIND[h.kind],
      header: "Kind",
      enableSorting: false,
    },
    {
      id: "why",
      accessorFn: (h) => whyHere(h.why, KIND[h.kind].toLowerCase()),
      header: "Why",
      enableSorting: false,
      cell: ({ getValue }) => (
        <span className="text-[13px] whitespace-normal">
          {getValue<string>()}
        </span>
      ),
    },
    {
      id: "role",
      accessorFn: (h) => h.role?.name ?? "",
      header: "Role",
      enableSorting: false,
      cell: ({ row: { original: h } }) =>
        h.role ? (
          <ColorBadge name={h.role.name} color={h.role.color || undefined} />
        ) : (
          dash
        ),
    },
    place("site", "Site", "/sites/$id"),
    place("platform", "Platform", "/platforms/$id"),
    {
      id: "address",
      accessorKey: "address",
      header: "Address",
      enableSorting: false,
      cell: ({ row: { original: h } }) =>
        h.address ? (
          <span className="font-mono text-xs">{h.address}</span>
        ) : (
          dash
        ),
    },
    ...(ssh
      ? [
          {
            id: "key",
            accessorFn: (h) =>
              h.key ? (h.key === "accepted" ? "Accepted" : "Not accepted") : "",
            header: "SSH host key",
            enableSorting: false,
            cell: ({ row: { original: h } }) =>
              h.key ? (
                <Badge variant={h.key === "accepted" ? "success" : "warning"}>
                  {h.key === "accepted" ? "Accepted" : "Not accepted"}
                </Badge>
              ) : (
                dash
              ),
          } satisfies ColumnDef<SharedLoginHost, unknown>,
        ]
      : []),
    {
      id: "last_used_at",
      accessorKey: "last_used_at",
      header: "Last used",
      enableSorting: false,
      cell: ({ row: { original: h } }) =>
        h.last_used_at ? <TimeCell iso={h.last_used_at} /> : dash,
    },
    ...(onStop
      ? [
          {
            id: "actions",
            header: "",
            enableHiding: false,
            enableSorting: false,
            cell: ({ row: { original: h } }) =>
              h.by_hand && h.may_change ? (
                <Button
                  writes="POST /api/monitoring/shared-credentials/{}/hosts/"
                  size="sm"
                  variant="ghost"
                  className="h-7 text-muted-foreground"
                  onClick={() => onStop(h)}
                >
                  Stop using here
                </Button>
              ) : null,
          } satisfies ColumnDef<SharedLoginHost, unknown>,
        ]
      : []),
  ]
}
