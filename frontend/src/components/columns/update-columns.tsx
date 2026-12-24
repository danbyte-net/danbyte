import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"
import { ExternalLink } from "lucide-react"

import type {
  HostUpdate,
  UpdateVerdict,
  WindowsPart,
  WindowsUpdateHost,
  WindowsUpdateRow,
} from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { siteColumn } from "@/components/cells/site-cell"
import { timeAgoColumn } from "@/components/cells/time-ago"
import { SortHeader } from "@/components/data-table"
import { dash } from "@/components/cells/dash"
import { DayCell } from "@/components/cells/day-ago"

// Installed updates (discovery/updates_api.py): the one column factory for the
// updates of a host, the updates across all hosts and the hosts of one update.

/** "Security Update" as Windows has it, "Security update" as we write it. */
export const updateKind = (kind: string) =>
  kind.charAt(0).toUpperCase() + kind.slice(1).toLowerCase()

/** "KB5044281", or "Cumulative update" for one only known by its build. */
export const updateName = (u: { kb: string }) => u.kb || "Cumulative update"

/** What names an update nobody may have: a KB, or a build. */
export function updateKey(text: string): string | null {
  const t = text.trim()
  const kb = /^(?:KB)?(\d{6,8})$/i.exec(t)
  if (kb) return `KB${kb[1]}`
  return /^\d{4,6}\.\d{1,7}$/.test(t) ? t : null
}

export const UPDATE_SOURCE_LABELS: Partial<
  Record<WindowsPart["source"], string>
> = {
  cim: "WMI",
  registry: "Registry",
  "": "",
}

export function MicrosoftLink({ kb, url }: { kb: string; url: string }) {
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      className="link inline-flex items-center gap-1 font-mono"
    >
      {kb}
      <ExternalLink className="h-3 w-3 text-muted-foreground" />
    </a>
  )
}

function updateKindColumn<T extends { kind: string }>(): ColumnDef<T, unknown> {
  return {
    id: "kind",
    accessorFn: (r) => updateKind(r.kind),
    header: ({ column }) => <SortHeader column={column} label="Kind" />,
    cell: ({ row }) =>
      row.original.kind ? updateKind(row.original.kind) : dash,
    meta: {
      label: "Kind",
      facet: {
        kind: "enum",
        label: "Kind",
        get: (r: T) => updateKind(r.kind) || "__none__",
        formatValue: (v) => ({ label: v === "__none__" ? "Not known" : v }),
      },
    },
  }
}

function dayColumn<T>(
  id: string,
  label: string,
  get: (row: T) => string | null
): ColumnDef<T, unknown> {
  return {
    id,
    accessorFn: (r) => get(r) ?? "",
    header: ({ column }) => <SortHeader column={column} label={label} />,
    cell: ({ row }) => <DayCell value={get(row.original)} />,
    meta: { label, export: { value: (r: T) => get(r) ?? "" } },
  }
}

export function buildHostUpdateColumns(opts: {
  source: WindowsPart["source"]
  /** Some update says what kind it is. */
  kinds: boolean
}): ColumnDef<HostUpdate, unknown>[] {
  const source = UPDATE_SOURCE_LABELS[opts.source]
  return [
    {
      id: "update",
      accessorFn: updateName,
      header: ({ column }) => <SortHeader column={column} label="Update" />,
      cell: ({ row }) => {
        const { kb, url } = row.original
        return kb ? (
          <MicrosoftLink kb={kb} url={url} />
        ) : (
          updateName(row.original)
        )
      },
      meta: { label: "Update" },
    },
    {
      id: "build",
      accessorFn: (r) => r.build,
      header: ({ column }) => <SortHeader column={column} label="Build" />,
      cell: ({ row }) =>
        row.original.build ? (
          <span className="font-mono text-xs">{row.original.build}</span>
        ) : (
          dash
        ),
      meta: { label: "Build" },
    },
    ...(opts.kinds ? [updateKindColumn<HostUpdate>()] : []),
    dayColumn<HostUpdate>(
      "installed_on",
      "Installed on",
      (r) => r.installed_on
    ),
    {
      id: "source",
      accessorFn: () => source,
      header: "Source",
      cell: () => source || dash,
      meta: { label: "Source" },
    },
  ]
}

export const OS_UPDATED_LABELS: Record<string, string> = {
  "30": "Last 30 days",
  "60": "31 to 60 days ago",
  "90": "61 to 90 days ago",
  older: "More than 90 days ago",
  __none__: "Not known",
}

/** The day of the newest update on a host, for the Devices and VMs lists and
 * the hosts of one update. The server counts and sorts it (`os_updated`). */
export function osUpdatedColumn<T>(opts: {
  get: (row: T) => string | null | undefined
  hidden?: boolean
}): ColumnDef<T, unknown> {
  return {
    id: "os_updated",
    accessorFn: (r) => opts.get(r) ?? "",
    header: ({ column }) => (
      <SortHeader column={column} label="OS last updated" />
    ),
    cell: ({ row }) => <DayCell value={opts.get(row.original)} />,
    meta: {
      label: "OS last updated",
      defaultHidden: opts.hidden,
      facet: {
        kind: "enum",
        label: "OS last updated",
        // The buckets are the server's; a row only says whether it has a day.
        get: (r: T) => (opts.get(r) ? "" : "__none__"),
        formatValue: (v) => ({ label: OS_UPDATED_LABELS[v] ?? v }),
      },
      export: { value: (r: T) => opts.get(r) ?? "" },
    },
  }
}

/** An update by the name of its page: every host, and whether it has it. */
export function UpdateLink({ update }: { update: { id: string; kb: string } }) {
  return (
    <Link
      to="/windows-updates/$update"
      params={{ update: update.id }}
      className={update.kb ? "link font-mono" : "link"}
    >
      {updateName(update)}
    </Link>
  )
}

/** The updates across all hosts (/api/windows-updates/). */
export function buildWindowsUpdateColumns(): ColumnDef<
  WindowsUpdateRow,
  unknown
>[] {
  return [
    {
      id: "update",
      accessorFn: updateName,
      header: ({ column }) => <SortHeader column={column} label="Update" />,
      cell: ({ row }) => <UpdateLink update={row.original} />,
      meta: { label: "Update" },
    },
    {
      id: "build",
      accessorFn: (r) => r.build,
      header: ({ column }) => <SortHeader column={column} label="Build" />,
      cell: ({ row }) =>
        row.original.build ? (
          <span className="font-mono text-xs">{row.original.build}</span>
        ) : (
          dash
        ),
      meta: { label: "Build" },
    },
    updateKindColumn<WindowsUpdateRow>(),
    {
      id: "hosts",
      accessorFn: (r) => r.hosts,
      header: ({ column }) => (
        <SortHeader column={column} label="Installed on hosts" />
      ),
      cell: ({ row }) => (
        <Link
          to="/windows-updates/$update"
          params={{ update: row.original.id }}
          search={{ verdict: "installed" } as never}
          className="num link"
        >
          {row.original.hosts}
        </Link>
      ),
      meta: { label: "Installed on hosts" },
    },
    dayColumn<WindowsUpdateRow>(
      "first_installed_on",
      "First installed",
      (r) => r.first_installed_on
    ),
    dayColumn<WindowsUpdateRow>(
      "last_installed_on",
      "Last installed",
      (r) => r.last_installed_on
    ),
  ]
}

export const VERDICT_LABELS: Record<UpdateVerdict, string> = {
  installed: "Installed",
  newer: "In a newer update",
  missing: "Not installed",
  not_listed: "Not in the host's list",
  unknown: "Not known",
  other_release: "Other Windows release",
}

const VERDICT_VARIANTS = {
  installed: "success",
  newer: "success",
  missing: "warning",
  not_listed: "secondary",
  unknown: "outline",
  other_release: "secondary",
} as const

/** Every Windows host and whether it has one update. */
export function buildWindowsUpdateHostColumns(): ColumnDef<
  WindowsUpdateHost,
  unknown
>[] {
  return [
    {
      id: "name",
      accessorFn: (r) => r.host.name,
      header: ({ column }) => <SortHeader column={column} label="Host" />,
      cell: ({ row }) => {
        const { host } = row.original
        return (
          <Link
            to={
              host.kind === "device" ? "/devices/$id" : "/virtual-machines/$id"
            }
            params={{ id: host.id }}
            search={{ tab: "updates" } as never}
            className="link font-mono font-medium"
          >
            {host.name}
          </Link>
        )
      },
      meta: { label: "Host" },
    },
    {
      id: "verdict",
      accessorFn: (r) => VERDICT_LABELS[r.verdict],
      header: ({ column }) => <SortHeader column={column} label="Update" />,
      cell: ({ row }) => (
        <Badge variant={VERDICT_VARIANTS[row.original.verdict]}>
          {VERDICT_LABELS[row.original.verdict]}
        </Badge>
      ),
      meta: {
        label: "Update",
        facet: {
          kind: "enum",
          label: "Update",
          get: (r: WindowsUpdateHost) => r.verdict,
          formatValue: (v) => ({
            label: VERDICT_LABELS[v as UpdateVerdict],
          }),
        },
      },
    },
    dayColumn<WindowsUpdateHost>(
      "installed_on",
      "Installed on",
      (r) => r.installed_on
    ),
    {
      id: "os",
      accessorFn: (r) => r.os,
      header: ({ column }) => <SortHeader column={column} label="Windows" />,
      cell: ({ row }) => row.original.os || dash,
      meta: {
        label: "Windows",
        facet: {
          kind: "enum",
          label: "Windows",
          get: (r: WindowsUpdateHost) => r.os || "__none__",
          formatValue: (v) => ({ label: v === "__none__" ? "Not known" : v }),
        },
      },
    },
    {
      id: "build",
      accessorFn: (r) => r.build,
      header: ({ column }) => <SortHeader column={column} label="Build" />,
      cell: ({ row }) => (
        <span className="font-mono text-xs">{row.original.build}</span>
      ),
      meta: { label: "Build" },
    },
    siteColumn<WindowsUpdateHost>({ get: (r) => r.site }),
    osUpdatedColumn<WindowsUpdateHost>({ get: (r) => r.last_updated_on }),
    timeAgoColumn<WindowsUpdateHost>({
      id: "read",
      header: "Updates read",
      get: (r) => r.updates_read_at,
    }),
  ]
}
