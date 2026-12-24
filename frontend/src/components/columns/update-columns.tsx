import type { ColumnDef } from "@tanstack/react-table"
import { ExternalLink } from "lucide-react"

import type { HostUpdate, WindowsPart } from "@/lib/api"
import { SortHeader } from "@/components/data-table"
import { dash } from "@/components/cells/dash"
import { DayCell } from "@/components/cells/day-ago"

// Installed updates (discovery/updates_api.py): the one column factory for the
// updates of a host.

/** "Security Update" as Windows has it, "Security update" as we write it. */
export const updateKind = (kind: string) =>
  kind.charAt(0).toUpperCase() + kind.slice(1).toLowerCase()

/** "KB5044281", or "Cumulative update" for one only known by its build. */
export const updateName = (u: { kb: string }) => u.kb || "Cumulative update"

export const UPDATE_SOURCE_LABELS: Record<WindowsPart["source"], string> = {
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

export function buildHostUpdateColumns(opts: {
  source: WindowsPart["source"]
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
    {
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
          get: (r: HostUpdate) => updateKind(r.kind) || "__none__",
          formatValue: (v) => ({ label: v === "__none__" ? "Not known" : v }),
        },
      },
    },
    {
      id: "installed_on",
      accessorFn: (r) => r.installed_on ?? "",
      header: ({ column }) => (
        <SortHeader column={column} label="Installed on" />
      ),
      cell: ({ row }) => <DayCell value={row.original.installed_on} />,
      meta: {
        label: "Installed on",
        export: { value: (r: HostUpdate) => r.installed_on ?? "" },
      },
    },
    {
      id: "source",
      accessorFn: () => source,
      header: "Source",
      cell: () => source || dash,
      meta: { label: "Source" },
    },
  ]
}
