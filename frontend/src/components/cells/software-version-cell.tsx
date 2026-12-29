import { Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"

import type {
  SoftwareTarget,
  SoftwareTargetState,
  SoftwareVersionSource,
} from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { SortHeader } from "@/components/data-table"
import { dash } from "@/components/cells/dash"
import { Badge } from "@/components/ui/badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// The version a device or VM runs, and the one it should run (#395).
//
//   <SoftwareVersionText version="17.9.4a" />
//   <SoftwareTargetText target={d.software_target} />      → 17.9.5 [Off target] Set for this role
//   softwareVersionColumn<Row>({ get: r => r.software_version })
//   softwareTargetColumn<Row>({ get: r => r.software_target })
//   <SoftwareVersionSourceText source="snmp" seenAt={…} />  → SNMP

export function SoftwareVersionText({ version }: { version?: string | null }) {
  if (!version) return null
  return (
    <span className="font-mono text-xs whitespace-nowrap text-muted-foreground">
      {version}
    </span>
  )
}

export type KnownVersionSource = Exclude<SoftwareVersionSource, "">

/** Where the version came from (#451), as a word. */
export const SOFTWARE_VERSION_SOURCE_LABELS: Record<
  KnownVersionSource,
  string
> = {
  manual: "Manual",
  snmp: "SNMP",
  virtualization: "Virtualization",
  oxidized: "Oxidized",
  import: "Import",
  discovery: "Discovery",
  catalyst: "Catalyst Center",
}

const SOURCE_HINTS: Record<KnownVersionSource, string> = {
  manual: "Typed by hand",
  snmp: "Read from SNMP sysDescr",
  virtualization: "Reported by the virtualization sync",
  oxidized: "Read from the stored configuration",
  import: "Set by a file import",
  discovery: "Read from the host by discovery",
  catalyst: "Reported by Catalyst Center",
}

/** The source next to a version: muted, with where it came from (and when
 * an integration last set it) on hover. Nothing without a source. */
export function SoftwareVersionSourceText({
  source,
  seenAt,
}: {
  source?: SoftwareVersionSource | null
  seenAt?: string | null
}) {
  const { formatDateTime } = useDateFormat()
  if (!source) return null
  const hint = SOURCE_HINTS[source]
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className="cursor-default text-[11px] whitespace-nowrap text-muted-foreground">
          {SOFTWARE_VERSION_SOURCE_LABELS[source]}
        </span>
      </TooltipTrigger>
      <TooltipContent variant="panel">
        {seenAt ? `${hint} · ${formatDateTime(seenAt)}` : hint}
      </TooltipContent>
    </Tooltip>
  )
}

export const SOFTWARE_TARGET_LABELS: Record<SoftwareTargetState, string> = {
  on: "On target",
  off: "Off target",
  unknown: "Not known",
}

const TARGET_VARIANTS = {
  on: "success",
  off: "warning",
  unknown: "secondary",
} as const

export function SoftwareTargetBadge({
  state,
  count,
}: {
  state: SoftwareTargetState
  /** How many, where a row stands for several. */
  count?: number
}) {
  return (
    <Badge variant={TARGET_VARIANTS[state]}>
      {SOFTWARE_TARGET_LABELS[state]}
      {count != null && <span className="num">{count}</span>}
    </Badge>
  )
}

const MATCH_WORDS = { device_type: "device type", role: "role", site: "site" }

/** "Set for this role and site" - which target counts. */
export function targetOrigin(target: SoftwareTarget): string {
  const words = target.matches.map((m) => MATCH_WORDS[m])
  if (!words.length) return "Set for the platform"
  const last = words.pop()
  return `Set for this ${words.length ? `${words.join(", ")} and ` : ""}${last}`
}

/** The version an object should run, whether it does, and where that is set. */
export function SoftwareTargetText({ target }: { target: SoftwareTarget }) {
  return (
    <span className="inline-flex items-center gap-2">
      <span className="font-mono text-xs whitespace-nowrap">
        {target.version}
      </span>
      <SoftwareTargetBadge state={target.state} />
      <Link
        to="/platforms/$id"
        params={{ id: target.platform.id }}
        search={{ tab: "software" } as never}
        className="link text-xs whitespace-nowrap"
      >
        {targetOrigin(target)}
      </Link>
    </span>
  )
}

function versionCell(v: string | null | undefined) {
  return v ? <span className="font-mono text-xs">{v}</span> : dash
}

/** The running version, hidden until picked from Columns. */
export function softwareVersionColumn<T>(opts: {
  get: (row: T) => string | null | undefined
}): ColumnDef<T, unknown> {
  return {
    id: "software_version",
    accessorFn: (r) => opts.get(r) ?? "",
    header: ({ column }) => (
      <SortHeader column={column} label="Software version" />
    ),
    cell: ({ row }) => versionCell(opts.get(row.original)),
    meta: {
      label: "Software version",
      defaultHidden: true,
      // `?software_version=<v>` - the Lifecycle Versions view links here.
      facet: {
        kind: "enum",
        label: "Software version",
        get: (r: T) => opts.get(r) || "__none__",
        formatValue: (v: string) => ({
          label: v === "__none__" ? "No version" : v,
        }),
      },
    },
  }
}

/** The version it should run, hidden until picked from Columns; its facet
 * is the API's ?software_target=. */
export function softwareTargetColumn<T>(opts: {
  get: (row: T) => SoftwareTarget | null | undefined
}): ColumnDef<T, unknown> {
  return {
    id: "software_target",
    accessorFn: (r) => opts.get(r)?.version ?? "",
    header: ({ column }) => <SortHeader column={column} label="Target" />,
    cell: ({ row }) => {
      const target = opts.get(row.original)
      if (!target) return dash
      return (
        <span className="inline-flex items-center gap-2">
          {versionCell(target.version)}
          {target.state !== "on" && (
            <SoftwareTargetBadge state={target.state} />
          )}
        </span>
      )
    },
    meta: {
      label: "Target",
      defaultHidden: true,
      facet: {
        kind: "enum",
        label: "Software target",
        get: (r: T) => opts.get(r)?.state ?? "unknown",
        formatValue: (v: string) => ({
          label:
            (SOFTWARE_TARGET_LABELS as Record<string, string | undefined>)[v] ??
            v,
        }),
      },
    },
  }
}
