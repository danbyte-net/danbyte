import { useState } from "react"
import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"
import { ChevronRight } from "lucide-react"

import type { ChangeAction, ChangeLogEntry } from "@/lib/api"
import { VIA_LABEL } from "@/lib/audit-source"
import { changeLogRoute, objectListRoute } from "@/lib/object-routes"
import { DIFF_NEW, DIFF_OLD } from "@/components/diff-value"
import { Badge } from "@/components/ui/badge"
import { TimeCell } from "@/components/cells/time-ago"
import { SortHeader } from "@/components/data-table"
import { UserName } from "@/components/user-avatar"

// The one source of truth for "a table of change log entries": the Change log
// and a person's Activity tab.

const ACTION_VARIANT: Record<
  ChangeAction,
  "success" | "warning" | "destructive"
> = { create: "success", update: "warning", delete: "destructive" }

export const ACTION_TABS = [
  { value: "all", label: "All" },
  { value: "create", label: "Created" },
  { value: "update", label: "Updated" },
  { value: "delete", label: "Deleted" },
] as const

export const TYPE_OPTIONS: { value: string; label: string }[] = [
  { value: "all", label: "All types" },
  { value: "api.prefix", label: "Prefix" },
  { value: "api.ipaddress", label: "IP address" },
  { value: "api.device", label: "Device" },
  { value: "api.vlan", label: "VLAN" },
  { value: "api.vrf", label: "VRF" },
  { value: "api.site", label: "Site" },
  { value: "api.cable", label: "Cable" },
  { value: "api.interface", label: "Interface" },
  { value: "api.portreservation", label: "Port reservation" },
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
          <span className="block truncate">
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

/** Field-level diff, revealed in place from the "Changes" cell. Keeps the
 * full before/after detail the hand-rolled expandable row used to show. */
function ChangesCell({ e }: { e: ChangeLogEntry }) {
  const [open, setOpen] = useState(false)
  const fields = Object.entries(e.changes)
  const cause = e.cause ? (
    <div className="text-xs text-muted-foreground">{e.cause}</div>
  ) : null
  if (fields.length === 0)
    return cause ?? <span className="text-muted-foreground">-</span>
  return (
    <div className="space-y-1.5">
      {cause}
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground"
      >
        <ChevronRight
          className={`h-3.5 w-3.5 transition-transform ${open ? "rotate-90" : ""}`}
        />
        {fields.length} field{fields.length === 1 ? "" : "s"}
      </button>
      {open && (
        // Values can be whole JSON blobs; wrap them and cap the columns so a
        // long one can't push the diff past the container (#83). Anything
        // still too wide scrolls inside its own box, never the page.
        <div className="max-w-full min-w-80 overflow-x-auto">
          <table className="w-full text-[12px]">
            <tbody>
              {fields.map(([f, c]) => (
                <tr key={f}>
                  <td className="py-0.5 pr-4 align-top font-mono break-all text-muted-foreground">
                    {f}
                  </td>
                  <td
                    className={`max-w-[22rem] py-0.5 pr-2 align-top font-mono break-all whitespace-pre-wrap ${DIFF_OLD}`}
                  >
                    <FieldVal
                      value={c.old}
                      label={c.old_label}
                      hidden={c.old_hidden}
                    />
                  </td>
                  <td className="py-0.5 pr-2 align-top text-muted-foreground">
                    →
                  </td>
                  <td
                    className={`max-w-[22rem] py-0.5 align-top font-mono break-all whitespace-pre-wrap ${DIFF_NEW}`}
                  >
                    <FieldVal
                      value={c.new}
                      label={c.new_label}
                      hidden={c.new_hidden}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

/** FK fields carry a server-resolved label (e.g. the VLAN name); show it with
 * the raw UUID kept muted beside it. */
function FieldVal({
  value,
  label,
  hidden,
}: {
  value: unknown
  label?: string
  hidden?: boolean
}) {
  // A related row the caller may not view: the server sends neither its
  // name nor its id.
  if (hidden) return <span className="text-muted-foreground">hidden</span>
  if (label) {
    return (
      <span>
        {label} <span className="text-muted-foreground/60">({fmt(value)})</span>
      </span>
    )
  }
  // A list of lines - a cabinet's rails before and after, one per rail -
  // reads one per line rather than as a JSON array.
  if (isLines(value))
    return (
      <>
        {value.map((line, i) => (
          <span key={i} className="block">
            {line}
          </span>
        ))}
      </>
    )
  return <>{fmt(value)}</>
}

const isLines = (v: unknown): v is string[] =>
  Array.isArray(v) && v.length > 0 && v.every((x) => typeof x === "string")

function fmt(v: unknown): string {
  if (v === null || v === undefined || v === "") return "∅"
  if (typeof v === "object") return JSON.stringify(v)
  return String(v)
}
