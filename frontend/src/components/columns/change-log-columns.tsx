import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"

import type { ChangeLogEntry } from "@/lib/api"
import { VIA_LABEL } from "@/lib/audit-source"
import { ACTION_VARIANT, ChangesCell } from "@/components/audit/entry-changes"
import { changeLogRoute, objectListRoute } from "@/lib/object-routes"
import { Badge } from "@/components/ui/badge"
import { TimeCell } from "@/components/cells/time-ago"
import { SortHeader } from "@/components/data-table"
import { UserName } from "@/components/user-avatar"

// The one source of truth for "a table of change log entries": the Change log
// and a person's Activity tab.

export const ACTION_TABS = [
  { value: "all", label: "All" },
  { value: "create", label: "Created" },
  { value: "update", label: "Updated" },
  { value: "delete", label: "Deleted" },
  { value: "reveal", label: "Secrets shown" },
  { value: "connect", label: "Connected" },
] as const

export const TYPE_OPTIONS: { value: string; label: string }[] = [
  { value: "all", label: "All types" },
  { value: "api.prefix", label: "Prefix" },
  { value: "api.ipaddress", label: "IP address" },
  { value: "api.device", label: "Device" },
  { value: "monitoring.sshhostkey", label: "SSH host key" },
  { value: "api.vlan", label: "VLAN" },
  { value: "api.vrf", label: "VRF" },
  { value: "api.site", label: "Site" },
  { value: "api.cable", label: "Cable" },
  { value: "api.interface", label: "Interface" },
  { value: "api.portreservation", label: "Port reservation" },
  { value: "monitoring.devicecredential", label: "Credential" },
  { value: "monitoring.sharedcredential", label: "Shared login" },
  { value: "api.wirelesslan", label: "Wireless LAN" },
  { value: "api.ipsecprofile", label: "IPsec profile" },
  { value: "api.fhrpgroup", label: "FHRP group" },
  { value: "routing.routingkeychain", label: "Routing keychain" },
  { value: "routing.rpkicache", label: "RPKI cache" },
  { value: "monitoring.certificaterequest", label: "Certificate request" },
  { value: "api.status", label: "Status" },
  { value: "api.iprole", label: "IP role" },
  { value: "api.prefixrole", label: "Prefix role" },
]

/** Read by administrators only. "Access" is all of them, with the separation,
 * directory and approval settings. */
export const ACCESS_OPTIONS: { value: string; label: string }[] = [
  { value: "access", label: "Access" },
  { value: "auth.user", label: "User" },
  { value: "auth.group", label: "Group" },
  { value: "auth_api.objectpermission", label: "Permission" },
  { value: "auth_api.apitoken", label: "API token" },
]

export function buildChangeLogColumns(
  /** Where an entry's page goes back to. */
  href: string,
  /** On a person's page, where every row is theirs. */
  withUser = true
): ColumnDef<ChangeLogEntry>[] {
  const columns: ColumnDef<ChangeLogEntry>[] = [
    {
      id: "when",
      accessorFn: (r) => r.timestamp,
      header: ({ column }) => <SortHeader column={column} label="When" />,
      // The timestamp deep-links to the entry's detail page (full pre/post
      // snapshot + diff).
      cell: ({ row }) => (
        <Link
          to="/audit-log/$id"
          params={{ id: row.original.id }}
          search={{ from: href }}
          className="link"
        >
          <TimeCell iso={row.original.timestamp} />
        </Link>
      ),
    },
    {
      id: "user",
      accessorFn: (r) => r.user_name || "",
      header: ({ column }) => <SortHeader column={column} label="User" />,
      cell: ({ row }) =>
        row.original.user_name ? (
          <UserName
            name={row.original.user_name}
            avatar={row.original.user_avatar}
          />
        ) : (
          "-"
        ),
    },
    {
      id: "via",
      accessorFn: (r) => r.via,
      header: ({ column }) => <SortHeader column={column} label="Via" />,
      cell: ({ row }) =>
        row.original.via ? (
          <Badge variant="outline">{VIA_LABEL[row.original.via]}</Badge>
        ) : (
          <span className="text-muted-foreground">-</span>
        ),
    },
    {
      id: "action",
      accessorKey: "action",
      header: ({ column }) => <SortHeader column={column} label="Action" />,
      cell: ({ row }) => (
        <Badge
          variant={ACTION_VARIANT[row.original.action]}
          className="capitalize"
        >
          {row.original.action_display}
        </Badge>
      ),
    },
    {
      id: "object",
      accessorFn: (r) => r.object_repr,
      header: ({ column }) => <SortHeader column={column} label="Object" />,
      cell: ({ row }) => {
        const e = row.original
        const alive = e.action !== "delete" && e.object_exists
        const route = alive ? changeLogRoute(e.object_type) : undefined
        // Types without a detail page (e.g. port reservations) link to the
        // list page that shows them instead of rendering plain text.
        const listRoute =
          alive && !route ? objectListRoute(e.object_type) : undefined
        return (
          <span className="block max-w-[32rem] truncate">
            <span className="text-[11px] text-muted-foreground">
              {e.object_label}
            </span>{" "}
            {route ? (
              <Link
                to={route}
                params={{ id: e.object_id }}
                className="link font-medium"
              >
                {e.object_repr}
              </Link>
            ) : listRoute ? (
              <Link to={listRoute} className="link font-medium">
                {e.object_repr}
              </Link>
            ) : (
              <span className="font-medium">{e.object_repr}</span>
            )}
          </span>
        )
      },
    },
    {
      id: "changes",
      enableSorting: false,
      header: "Changes",
      cell: ({ row }) => <ChangesCell e={row.original} />,
    },
  ]
  return withUser ? columns : columns.filter((c) => c.id !== "user")
}
